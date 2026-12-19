"""Operating margin v1: eligible documents in, source-linked calculation out."""

import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path


FORMULA_VERSION = "operating-margin/v1"


@dataclass(frozen=True)
class Source:
    source_id: str
    issuer: str
    period: str
    available_at: datetime
    unit: str
    revenue: Decimal
    operating_income: Decimal

    def agrees_with(self, other: "Source") -> bool:
        return (
            self.issuer == other.issuer
            and self.unit == other.unit
            and self.revenue == other.revenue
            and self.operating_income == other.operating_income
        )

    @classmethod
    def from_record(cls, row: dict[str, str]) -> "Source":
        return cls(
            source_id=row["source_id"],
            issuer=row["issuer"],
            period=row["period"],
            available_at=datetime.fromisoformat(row["available_at"]),
            unit=row["unit"],
            revenue=Decimal(row["revenue"]),
            operating_income=Decimal(row["operating_income"]),
        )


def decode_source_rows(text: str) -> list[dict]:
    """Keep an ambiguous document's field pairs for audit, never for calculation."""
    def preserve_fields(pairs: list[tuple[str, object]]) -> dict:
        fields = dict(pairs)
        if len(fields) == len(pairs) and "_ambiguous_pairs" not in fields:
            return fields
        # Keep only unambiguous metadata available to the cutoff and sort.
        result = {"_ambiguous_pairs": pairs}
        for key in ("source_id", "available_at"):
            matches = [value for name, value in pairs if name == key]
            if len(matches) == 1:
                result[key] = matches[0]
        return result

    return json.loads(text, object_pairs_hook=preserve_fields)


def load_sources(path: Path) -> tuple[Source, ...]:
    return tuple(Source.from_record(row) for row in decode_source_rows(path.read_text("utf-8")))


@dataclass(frozen=True)
class Input:
    source_id: str
    field: str
    issuer: str
    period: str
    available_at: datetime
    unit: str
    value: Decimal

    @property
    def locator(self) -> str:
        return f"{self.source_id}#/{self.field}"


@dataclass(frozen=True)
class Comparison:
    reason: str | None
    fy1_pct: Decimal | None = None
    fy2_pct: Decimal | None = None
    delta_pp: Decimal | None = None
    inputs: tuple[Input, ...] = ()


def eligible(documents: tuple[Source, ...], decision_at: datetime) -> tuple[Source, ...]:
    if decision_at.utcoffset() is None or any(d.available_at.utcoffset() is None for d in documents):
        raise ValueError("Decision time and availability must include a UTC offset")
    return tuple(sorted(
        (d for d in documents if d.available_at <= decision_at),
        key=lambda d: d.source_id,
    ))


def _percent(ratio: Fraction) -> Decimal:
    # Half-up at one decimal, without truncating repeating decimal ratios first.
    tenths, remainder = divmod(abs(ratio.numerator) * 1000, ratio.denominator)
    if remainder * 2 >= ratio.denominator:
        tenths += 1
    return Decimal(f"{-tenths if ratio < 0 else tenths}e-1")


def metrics(first: Source, second: Source) -> tuple[Decimal, Decimal, Decimal]:
    before = Fraction(first.operating_income) / Fraction(first.revenue)
    after = Fraction(second.operating_income) / Fraction(second.revenue)
    return _percent(before), _percent(after), _percent(after - before)


def compare(documents: tuple[Source, ...], decision_at: datetime) -> Comparison:
    by_period: dict[str, Source] = {}
    for doc in eligible(documents, decision_at):
        if doc.period not in ("FY1", "FY2"):
            continue
        previous = by_period.setdefault(doc.period, doc)
        if not doc.agrees_with(previous):
            return Comparison("conflicting_facts")

    if len(by_period) < 2:
        return Comparison("missing_period")
    pair = by_period["FY1"], by_period["FY2"]
    if any(doc.revenue == 0 for doc in pair):
        return Comparison("zero_revenue")
    inputs = tuple(
        Input(doc.source_id, field, doc.issuer, doc.period, doc.available_at, doc.unit, value)
        for doc in pair
        for field, value in (("revenue", doc.revenue), ("operating_income", doc.operating_income))
    )
    return Comparison(None, *metrics(*pair), inputs)
