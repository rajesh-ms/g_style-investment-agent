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
INLINE_SCALE = {1: "0", 1000: "3", 1000000: "6"}
DOT_DECIMAL = "http://www.xbrl.org/inlineXBRL/transformation/2015-02-26"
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


def _width(cell) -> int:
    span = cell.get("colspan", "1")
    if not re.fullmatch(r"[1-9][0-9]{0,2}|1000", span):
        raise InvalidEvidence("Unsupported statement column span")
    return int(span)


def _statement_cell(primary, filing: AnnualFiling, cell: Cell):
    statement = filing.statement
    try:
        table = primary.xpath("//table")[statement.table - 1]
        rows = table.xpath("./tr|./thead/tr|./tbody/tr")
        headings = rows[statement.header_row - 1].xpath("./th|./td")
        cells = rows[cell.row - 1].xpath("./th|./td")
        amount_cell = cells[statement.column - 1]
    except IndexError as exc:
        raise InvalidEvidence("Statement cell missing") from exc
    if table.xpath(".//*[@rowspan and @rowspan != '1']") or _width(amount_cell) != 1:
        raise InvalidEvidence("Unsupported statement layout")
    # The manifest identifies a physical td. Find the year over its layout column.
    column = sum(_width(td) for td in cells[:statement.column - 1])
    start = 0
    for heading in headings:
        end = start + _width(heading)
        if column < end:
            break
        start = end
    else:
        raise InvalidEvidence("Statement year missing")
    if text(cells[0]) != cell.label or text(heading) != str(filing.period_end.year):
        raise InvalidEvidence("Wrong statement row or year")
    # A merged year may include a currency cell, but never silently discard a sign.
    position = 0
    for td in cells:
        after = position + _width(td)
        if position < end and after > start and td is not amount_cell:
            if position < start or after > end or text(td) not in ("", "$", "USD"):
                raise InvalidEvidence("Ambiguous neighboring statement cell")
        position = after
        if position >= end:
            break
    if position < end:
        raise InvalidEvidence("Incomplete statement year")
    return amount_cell


def _cell_amount(amount_cell, scale: int) -> Decimal:
    value = text(amount_cell)
    if value.count("$") > 1:
        raise InvalidEvidence("Invalid statement amount")
    value = value.removeprefix("$").strip()
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1].strip().removeprefix("$").strip()
    if not re.fullmatch(r"-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", value):
        raise InvalidEvidence("Invalid statement amount")
    with localcontext() as ctx:
        ctx.prec = 40
        return Decimal(value.replace(",", "")) * scale


def _namespace(element, prefix: str) -> str | None:
    # The inert HTML parser exposes namespace declarations as attributes.
    key = "xmlns:" + prefix.lower()
    while element is not None:
        if key in element.attrib:
            return element.get(key)
        element = element.getparent()
    return None


def _instance_amount(node) -> Decimal:
    value = text_value(node)
    if (node.get("{http://www.w3.org/2001/XMLSchema-instance}nil") in {"true", "1"}
            or not re.fullmatch(r"-?\d{1,24}(?:\.\d{1,6})?", value)):
        raise InvalidEvidence("Invalid numeric value")
    return Decimal(value)


def _statement_occurrence(candidates, amount_cell, scale: int):
    """Only an inline statement ID can distinguish a repeated disclosure."""
    inline = [n for n in amount_cell.iterdescendants()
              if isinstance(n.tag, str) and n.tag.endswith(":nonfraction")]
    if not inline and len(candidates) == 1:
        return candidates[0]
    if len(inline) != 1 or not inline[0].get("id") or text(inline[0]) != text(amount_cell):
        raise InvalidEvidence("Missing or ambiguous statement ID")
    entry = inline[0]
    key = entry.get("id")
    by_id = {n.get("id"): n for n in candidates}
    if (len(by_id) != len(candidates) or key not in by_id
            or any(not re.fullmatch(r"[A-Za-z_][\w.-]*", i or "") for i in by_id)
            or len(entry.xpath("//*[@id=$key]", key=key)) != 1
            or len(by_id[key].xpath("//*[@id=$key]", key=key)) != 1):
        raise InvalidEvidence("Statement ID does not resolve uniquely")
    node = by_id[key]
    if ("sign" in entry.attrib or "precision" in entry.attrib or "precision" in node.attrib
            or "xsi:nil" in entry.attrib or "continuedat" in entry.attrib):
        raise InvalidEvidence("Unsupported inline numeric attributes")
    if "format" in entry.attrib:
        transform, _, local = entry.get("format").partition(":")
        if local != "numdotdecimal" or _namespace(entry, transform) != DOT_DECIMAL:
            raise InvalidEvidence("Unsupported inline number format")
    prefix, _, name = entry.get("name", "").partition(":")
    if (_namespace(entry, entry.tag.partition(":")[0]) != "http://www.xbrl.org/2013/inlineXBRL"
            or _namespace(entry, prefix) != etree.QName(node).namespace
            or name != etree.QName(node).localname
            or entry.get("contextref") != node.get("contextRef")
            or entry.get("unitref") != node.get("unitRef")
            or entry.get("decimals") != node.get("decimals")
            or entry.get("scale", "0") != INLINE_SCALE[scale]):
        raise InvalidEvidence("Inline statement and instance disagree")

    def disclosure(n):
        return _instance_amount(n), {k: v for k, v in n.items() if k != "id"}

    expected = disclosure(node)
    if any(disclosure(other) != expected for other in candidates):
        raise InvalidEvidence("Conflicting repeated disclosure")
    return node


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
    if not candidates:
        raise InvalidEvidence("Missing consolidated value")
    amount_cell = _statement_cell(primary, filing, cell)
    node = _statement_occurrence(candidates, amount_cell, filing.statement.scale)
    _check_unit(root, node.get("unitRef"))
    amount = _instance_amount(node)
    if amount != Decimal(cell.usd) or amount != _cell_amount(amount_cell, filing.statement.scale):
        raise InvalidEvidence("Statement, instance and review disagree")
    context = node.get("contextRef").strip()
    locator = f"{filing.accession}#{concept.localname}@{context}"
    if len(candidates) > 1:
        locator += ":" + node.get("id")
    return FilingFact(filing, field, cell.concept, context, "USD", amount, locator)


def resolve_annual(filing: AnnualFiling, instance_bytes: bytes, primary_bytes: bytes,
                   *, new_import: bool = False) -> AnnualFacts:
    root = _instance(instance_bytes)
    primary = html_tree(primary_bytes)
    contexts = _annual_contexts(root, filing)
    # A comparative can have the right context and amount in the wrong document.
    # Legacy snapshots predate the required document-level reporting date.
    dates = [n for n in root.findall("{*}DocumentPeriodEndDate")
             if re.fullmatch(r"https?://xbrl\.sec\.gov/dei/[0-9]{4}(?:-\d\d-\d\d|q[1-4])?",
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
