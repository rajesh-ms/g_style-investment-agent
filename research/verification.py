"""Resolve citations against preserved documents before publishing any numbers."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from .margins import Comparison, Source, metrics


@dataclass(frozen=True)
class Answer:
    status: Literal["verified", "abstained", "blocked"]
    reason: str | None
    summary: str
    citations: tuple[str, ...] = ()
    metrics: dict[str, str] | None = None


BLOCKED = Answer("blocked", "invalid_evidence", "The source evidence could not be verified.")
ABSTENTIONS = {
    "missing_period": "Both annual reports are not yet available at this decision time.",
    "conflicting_facts": "The eligible reports disagree on a financial fact.",
    "zero_revenue": "Operating margin is undefined when revenue is zero.",
}


def verified_margin(citations: tuple[str, ...], values: tuple[Decimal, Decimal, Decimal]) -> Answer:
    before, after, change = values
    return Answer(
        "verified", None, "No cause established from these figures.", citations,
        {"fy1_pct": str(before), "fy2_pct": str(after), "delta_pp": str(change)},
    )


def verify(comparison: Comparison, sources: tuple[Source, ...]) -> Answer:
    if comparison.reason is not None:
        return Answer("abstained", comparison.reason, ABSTENTIONS[comparison.reason])

    documents = {doc.source_id: doc for doc in sources}
    if len(documents) != len(sources) or len(comparison.inputs) != 4:
        return BLOCKED

    periods: dict[str, Source] = {}
    required = {(p, f) for p in ("FY1", "FY2") for f in ("revenue", "operating_income")}
    for item in comparison.inputs:
        doc = documents.get(item.source_id)
        key = item.period, item.field
        if doc is None or key not in required:
            return BLOCKED
        required.remove(key)
        if (
            not doc.source_id or "#" in doc.source_id
            or doc.issuer != "EXAMPLE-01" or item.issuer != doc.issuer
            or doc.unit != "USD_millions" or item.unit != doc.unit
            or item.period != doc.period or item.available_at != doc.available_at
            or item.value != getattr(doc, item.field)
            or periods.setdefault(doc.period, doc) != doc
            or doc.revenue == 0
        ):
            return BLOCKED

    if any(not doc.agrees_with(periods[doc.period]) for doc in sources if doc.period in periods):
        return BLOCKED
    values = metrics(periods["FY1"], periods["FY2"])
    if values != (comparison.fy1_pct, comparison.fy2_pct, comparison.delta_pp):
        return BLOCKED
    return verified_margin(tuple(item.locator for item in comparison.inputs), values)
