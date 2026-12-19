"""Reconstruct the answer from eligible archived evidence, not the current catalog."""

from dataclasses import dataclass

from ..margins import Source, metrics
from ..verification import ABSTENTIONS, BLOCKED, Answer
from .archive import FilingArchive, validate_index
from .documents import InvalidEvidence, reviewed_note
from .facts import FilingFact, resolve_annual, verify_fact
from .models import Amendment, AnnualFiling
from .snapshot import FilingSnapshot, available_at


@dataclass(frozen=True)
class FilingResult:
    answer: Answer
    inputs: tuple[dict, ...]
    filing: dict


def _input(fact: FilingFact, period: str) -> dict:
    report = fact.filing
    statement = report.statement
    cell = getattr(statement, fact.field)
    return {
        "field": fact.field, "period": period, "locator": fact.locator,
        "cik": report.cik, "accession": report.accession, "concept": fact.concept,
        "context": fact.context, "unit": fact.unit, "value": str(fact.amount_usd),
        "period_start": report.period_start.isoformat(), "period_end": report.period_end.isoformat(),
        "available_at": available_at(report).isoformat().replace("+00:00", "Z"),
        "primary_hash": report.primary_hash, "instance_hash": report.documents["instance"].sha256,
        "statement": {"table": statement.table, "row": cell.row, "column": statement.column,
                      "label": cell.label, "scale": statement.scale},
    }


def evaluate_filing(archive: FilingArchive, snapshot: FilingSnapshot) -> FilingResult:
    documents = []
    metadata = {
        "set_id": snapshot.set_id, "issuer": snapshot.issuer, "cik": snapshot.cik,
        "policy": snapshot.policy, "evidence_version": snapshot.evidence_version,
        "periods": [period.isoformat() for period in snapshot.periods],
        "documents": documents, "events": [],
    }

    def abstain(reason: str) -> FilingResult:
        return FilingResult(Answer("abstained", reason, ABSTENTIONS[reason]), (), metadata)

    # Check *all* eligible bytes before a withdrawal or other early verdict.
    blobs = {doc.sha256: archive.read_blob(doc.sha256)
             for report in snapshot.filings for doc in report.documents.values()}
    for report in snapshot.filings:
        validate_index(report, blobs[report.documents["index"].sha256])
        documents.append({
            "accession": report.accession, "form": report.form, "period_end": report.period_end.isoformat(),
            "filed": report.filed.isoformat(), "accepted": report.accepted.isoformat(),
            "available_at": available_at(report).isoformat().replace("+00:00", "Z"),
            "url": report.documents["primary"].url,
        })

    for event in snapshot.filings:
        if not isinstance(event, Amendment):
            continue
        targets = [f for f in snapshot.filings if isinstance(f, AnnualFiling)
                   and f.accession == event.original and f.period_end == event.period_end]
        try:
            passage = reviewed_note(event, blobs[event.primary_hash])
        except InvalidEvidence:
            return FilingResult(BLOCKED, (), metadata)
        if len(targets) != 1:
            return FilingResult(BLOCKED, (), metadata)
        metadata["events"].append({
            "accession": event.accession, "original": event.original, "scope": event.scope,
            "locator": f"{event.accession}#explanatory-note", "note": passage,
            "primary_hash": event.primary_hash,
        })
        if event.scope != "non_financial":
            return FilingResult(Answer(
                "blocked", event.scope, "The amendment prevents a verified comparison."
            ), (), metadata)

    annual = {}
    inputs = []
    try:
        for report in snapshot.filings:
            if not isinstance(report, AnnualFiling):
                continue
            facts = resolve_annual(report, blobs[report.documents["instance"].sha256],
                                   blobs[report.primary_hash])
            for fact in (facts.revenue, facts.operating_income):
                verify_fact(archive, fact)
            period = "FY1" if report.period_end == snapshot.periods[0] else "FY2"
            source = Source(report.accession, snapshot.issuer, period, available_at(report), "USD",
                            facts.revenue.amount_usd, facts.operating_income.amount_usd)
            if period in annual:
                if not annual[period].agrees_with(source):
                    return abstain("conflicting_facts")
                continue
            annual[period] = source
            inputs.extend(_input(f, period) for f in (facts.revenue, facts.operating_income))
    except InvalidEvidence:
        return FilingResult(BLOCKED, (), metadata)

    if len(annual) < 2:
        return abstain("missing_period")
    if any(item.revenue == 0 for item in annual.values()):
        return abstain("zero_revenue")
    first, second, delta = metrics(annual["FY1"], annual["FY2"])
    answer = Answer(
        "verified", None, "No cause established from these figures.",
        tuple(item["locator"] for item in inputs),
        {"fy1_pct": str(first), "fy2_pct": str(second), "delta_pp": str(delta)},
    )
    return FilingResult(answer, tuple(inputs), metadata)
