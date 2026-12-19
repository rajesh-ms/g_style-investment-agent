"""Match consolidated annual XBRL facts to individually reviewed statement cells."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from typing import TYPE_CHECKING

from lxml import etree

from .documents import InvalidEvidence, html_tree, text
from .models import AnnualFiling, Cell

if TYPE_CHECKING:
    from .archive import FilingArchive


X = "{http://www.xbrl.org/2003/instance}"
USD = "http://www.xbrl.org/2003/iso4217"
CONCEPTS = {
    "revenue": {"Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"},
    "operating_income": {"OperatingIncomeLoss"},
}


@dataclass(frozen=True)
class FilingFact:
    filing: AnnualFiling
    field: str
    concept: str
    context: str
    unit: str
    amount_usd: Decimal
    locator: str

    @property
    def period_end(self) -> date:
        return self.filing.period_end

    @property
    def accession(self) -> str:
        return self.filing.accession


@dataclass(frozen=True)
class AnnualFacts:
    revenue: FilingFact
    operating_income: FilingFact


def _instance(data: bytes):
    parser = etree.XMLParser(load_dtd=False, resolve_entities=False, no_network=True)
    try:
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError as exc:
        raise InvalidEvidence("Unreadable instance") from exc
    if root.tag != X + "xbrl" or root.getroottree().docinfo.doctype:
        raise InvalidEvidence("Unexpected instance format")
    return root


def _annual_contexts(root, filing: AnnualFiling) -> set[str]:
    seen = set()
    valid = set()
    for context in root.findall(X + "context"):
        identifier = context.get("id")
        if not identifier or re.search(r"\s", identifier) or identifier in seen:
            raise InvalidEvidence("Ambiguous context")
        seen.add(identifier)
        if (len(context.findall(X + "entity")) != 1
                or len(context.findall(f"{X}entity/{X}identifier")) != 1
                or len(context.findall(X + "period")) != 1):
            raise InvalidEvidence("Ambiguous entity or period")
        period = context.find(X + "period")
        if [child.tag for child in period if isinstance(child.tag, str)] != [X + "startDate", X + "endDate"]:
            continue
        entity = context.find(f"{X}entity/{X}identifier")
        if (
            entity is not None
            and entity.get("scheme") in {"http://www.sec.gov/CIK", "https://www.sec.gov/CIK"}
            and text_value(entity) == filing.cik
            and context.find(f"{X}entity/{X}segment") is None
            and context.find(X + "scenario") is None
            and text_value(period.find(X + "startDate")) == filing.period_start.isoformat()
            and text_value(period.find(X + "endDate")) == filing.period_end.isoformat()
        ):
            valid.add(identifier)
    return valid


def text_value(node) -> str:
    if len(node):
        raise InvalidEvidence("Expected a single scalar value")
    return (node.text or "").strip()


def _check_unit(root, ref: str | None):
    units = [u for u in root.findall(X + "unit") if u.get("id") == ref]
    if not ref or len(units) != 1 or len(units[0]) != 1 or units[0][0].tag != X + "measure":
        raise InvalidEvidence("Not a simple unit")
    measure = units[0][0]
    prefix, _, name = text_value(measure).rpartition(":")
    if name != "USD" or measure.nsmap.get(prefix or None) != USD:
        raise InvalidEvidence("Not USD")


def _cell_amount(primary, filing: AnnualFiling, cell: Cell) -> Decimal:
    statement = filing.statement
    try:
        table = primary.xpath("//table")[statement.table - 1]
        rows = table.xpath("./tr|./thead/tr|./tbody/tr")
        heading = rows[statement.header_row - 1].xpath("./th|./td")[statement.column - 1]
        cells = rows[cell.row - 1].xpath("./th|./td")
        value = text(cells[statement.column - 1])
    except IndexError as exc:
        raise InvalidEvidence("Statement cell missing") from exc
    if text(cells[0]) != cell.label or text(heading) != str(filing.period_end.year):
        raise InvalidEvidence("Wrong statement row or year")
    if value.count("$") > 1:
        raise InvalidEvidence("Invalid statement amount")
    value = value.removeprefix("$").strip()
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1].strip().removeprefix("$").strip()
    if not re.fullmatch(r"-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", value):
        raise InvalidEvidence("Invalid statement amount")
    with localcontext() as ctx:
        ctx.prec = 40
        return Decimal(value.replace(",", "")) * statement.scale


def _resolve(root, primary, filing: AnnualFiling, contexts: set[str], field: str) -> FilingFact:
    cell = getattr(filing.statement, field)
    try:
        concept = etree.QName(cell.concept)
    except ValueError as exc:
        raise InvalidEvidence("Invalid concept") from exc
    if (concept.localname not in CONCEPTS[field]
            or not re.fullmatch(r"https?://fasb\.org/us-gaap/[0-9]{4}(?:-\d\d-\d\d)?", concept.namespace or "")):
        raise InvalidEvidence("Wrong accounting concept")
    candidates = [n for n in root if n.tag == cell.concept and n.get("contextRef", "").strip() in contexts]
    if len(candidates) != 1:
        raise InvalidEvidence("Missing or ambiguous consolidated value")
    node = candidates[0]
    _check_unit(root, node.get("unitRef"))
    value = text_value(node)
    if (node.get("{http://www.w3.org/2001/XMLSchema-instance}nil") in {"true", "1"}
            or not re.fullmatch(r"-?\d{1,24}(?:\.\d{1,6})?", value)):
        raise InvalidEvidence("Invalid numeric value")
    amount = Decimal(value)
    if amount != Decimal(cell.usd) or amount != _cell_amount(primary, filing, cell):
        raise InvalidEvidence("Statement, instance and review disagree")
    context = node.get("contextRef").strip()
    locator = f"{filing.accession}#{concept.localname}@{context}"
    return FilingFact(filing, field, cell.concept, context, "USD", amount, locator)


def resolve_annual(filing: AnnualFiling, instance_bytes: bytes, primary_bytes: bytes,
                   *, new_import: bool = False) -> AnnualFacts:
    root = _instance(instance_bytes)
    primary = html_tree(primary_bytes)
    contexts = _annual_contexts(root, filing)
    # A comparative can have the right context and amount in the wrong document.
    # Legacy snapshots predate the required document-level reporting date.
    dates = [n for n in root.findall("{*}DocumentPeriodEndDate")
             if re.fullmatch(r"https?://xbrl\.sec\.gov/dei/\d{4}(?:-\d\d-\d\d)?",
                             etree.QName(n).namespace or "")]
    if new_import or dates:
        if (len(dates) != 1 or dates[0].get("contextRef", "").strip() not in contexts
                or text_value(dates[0]) != filing.period_end.isoformat()):
            raise InvalidEvidence("Instance does not identify the original reporting period")
    return AnnualFacts(
        _resolve(root, primary, filing, contexts, "revenue"),
        _resolve(root, primary, filing, contexts, "operating_income"),
    )


def read_annual(archive: "FilingArchive", filing: AnnualFiling) -> AnnualFacts:
    return resolve_annual(
        filing, archive.read_blob(filing.documents["instance"].sha256),
        archive.read_blob(filing.primary_hash),
    )


def verify_fact(archive: "FilingArchive", fact: FilingFact, *related: FilingFact) -> None:
    """Re-read one original and check every supplied citation against that report."""
    resolved = read_annual(archive, fact.filing)
    for item in (fact, *related):
        if item.field not in CONCEPTS or item != getattr(resolved, item.field):
            raise InvalidEvidence("Citation does not resolve to this fact")
