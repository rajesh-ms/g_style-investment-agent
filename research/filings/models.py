"""The reviewed manifest describes one pair of annual statements and one event."""

import json
import re
from datetime import date
from pathlib import PureWindowsPath
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator


SET_ID = r"^[a-z0-9][a-z0-9-]{0,63}$"
POLICY = "filing-day-plus-one-0500z/v1"
EASTERN = ZoneInfo("America/New_York")
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
CIK = Annotated[str, Field(pattern=r"^[0-9]{10}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class InvalidSet(ValueError):
    """An offline import or catalog record is invalid."""


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Review(Model):
    approved: bool
    permitted_use: Text
    retention: Text
    coverage: Text
    date_precision: Text
    acquisition: Text
    cost: Text


class Document(Model):
    url: str
    path: str
    sha256: Digest
    retrieved: AwareDatetime

    @model_validator(mode="after")
    def local_name(self) -> Self:
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*\.(?:html?|xml)", self.path):
            raise InvalidSet("Use a plain document filename in the manifest folder")
        if PureWindowsPath(self.path).is_reserved():
            raise InvalidSet("Reserved document name")
        return self


class Cell(Model):
    concept: Text
    row: int = Field(gt=0)
    label: Text
    usd: str = Field(pattern=r"^-?[0-9]{1,24}(\.[0-9]{1,6})?$")


class Statement(Model):
    table: int = Field(gt=0)
    header_row: int = Field(gt=0)
    column: int = Field(gt=0)
    scale: Literal[1, 1000, 1000000]
    revenue: Cell
    operating_income: Cell


class Filing(Model):
    cik: CIK
    accession: str = Field(pattern=r"^[0-9]{10}-[0-9]{2}-[0-9]{6}$")
    period_start: date
    period_end: date
    filed: date
    accepted: AwareDatetime
    documents: dict[str, Document]
    primary_hash: Digest

    @model_validator(mode="after")
    def verify_identity(self) -> Self:
        if (self.period_start != date(self.period_end.year, 1, 1)
                or self.period_end != date(self.period_end.year, 12, 31)):
            raise InvalidSet("Expected a January–December annual statement")
        local = self.accepted.astimezone(EASTERN)
        if (local.isoformat() != self.accepted.isoformat()
                or local.replace(fold=0).utcoffset() != local.replace(fold=1).utcoffset()
                or not self.period_end < local.date() <= self.filed):
            raise InvalidSet("Invalid acceptance time or filing date")
        roles = {"index", "primary"}
        if self.form == "10-K":
            roles.add("instance")
        if set(self.documents) != roles or self.documents["primary"].sha256 != self.primary_hash:
            raise InvalidSet("Missing documents or stale primary review")
        base = f"https://www.sec.gov/Archives/edgar/data/{int(self.cik)}/{self.accession.replace('-', '')}/"
        for role, doc in self.documents.items():
            name = f"{self.accession}-index.htm" if role == "index" else doc.path
            if doc.url != base + name or doc.retrieved < self.accepted:
                raise InvalidSet("Wrong source URL or retrieval time")
        return self


class AnnualFiling(Filing):
    form: Literal["10-K"]
    statement: Statement


class Amendment(Filing):
    form: Literal["10-K/A"]
    original: str
    scope: Literal["non_financial", "restatement", "withdrawal", "uncertain"]
    note: Text


class ReviewedSet(Model):
    set_id: str = Field(pattern=SET_ID)
    issuer: Text
    cik: CIK
    periods: tuple[date, date]
    policy: Literal[POLICY]
    review: Review
    filings: tuple[AnnualFiling, AnnualFiling, Amendment]

    @model_validator(mode="after")
    def check_set(self) -> Self:
        first, second, event = self.filings
        if not self.review.approved or any(f.cik != self.cik for f in self.filings):
            raise InvalidSet("Unapproved set or inconsistent issuer")
        if (self.periods != (first.period_end, second.period_end)
                or second.period_end.year != first.period_end.year + 1
                or event.period_end != second.period_end or event.original != second.accession
                or len({f.accession for f in self.filings}) != 3
                or event.accepted < second.accepted or event.filed < second.filed):
            raise InvalidSet("Invalid filing sequence or amendment target")
        names = [doc.path.casefold() for f in self.filings for doc in f.documents.values()]
        if len(set(names)) != len(names):
            raise InvalidSet("Document paths must be unique")
        return self


def parse_manifest(raw: bytes) -> ReviewedSet:
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise InvalidSet("Repeated manifest field")
        return dict(pairs)

    try:
        json.loads(raw, object_pairs_hook=unique)
        return ReviewedSet.model_validate_json(raw)
    except (ValueError, OverflowError, RecursionError) as exc:
        raise InvalidSet("Invalid filing manifest") from exc
