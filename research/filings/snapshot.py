"""Only eligible filings are carried into a historical research run."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field

from ..margins import FORMULA_VERSION
from .archive import FilingArchive
from .models import CIK, POLICY, SET_ID, Amendment, AnnualFiling, Filing, Model, Text


EVIDENCE_VERSION = "annual-filings/v1"


def available_at(filing: Filing) -> datetime:
    boundary = datetime.combine(filing.filed + timedelta(days=1), time(5), tzinfo=UTC)
    return max(boundary, filing.accepted.astimezone(UTC))


class FilingSnapshot(Model):
    evidence_version: Literal[EVIDENCE_VERSION] = EVIDENCE_VERSION
    formula_version: Literal[FORMULA_VERSION] = FORMULA_VERSION
    policy: Literal[POLICY]
    decision_at: AwareDatetime
    set_id: str = Field(pattern=SET_ID)
    issuer: Text
    cik: CIK
    periods: tuple[date, date]
    filings: tuple[Annotated[AnnualFiling | Amendment, Field(discriminator="form")], ...]


def select_snapshot(archive: FilingArchive, set_id: str, decision_at: datetime) -> FilingSnapshot:
    if decision_at.utcoffset() is None:
        raise ValueError("Decision time requires an offset")
    cutoff = decision_at.astimezone(UTC)
    source = archive.load(set_id)
    eligible = (f for f in source.filings if available_at(f) <= cutoff)
    return FilingSnapshot(
        policy=source.policy, decision_at=cutoff, set_id=set_id, issuer=source.issuer,
        cik=source.cik, periods=source.periods,
        filings=tuple(sorted(eligible, key=lambda f: (f.period_end, f.filed, f.accession))),
    )
