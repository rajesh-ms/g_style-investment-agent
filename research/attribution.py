"""Resolve a separate local review against a replayed annual comparison."""

import re
from datetime import datetime
from fractions import Fraction
from typing import Literal

from pydantic import Field, ValidationError

from .filings import FilingArchive, InvalidSet
from .filings.documents import InvalidEvidence, html_tree, text
from .filings.models import CIK, SET_ID, Digest, Model


class _Review(Model):
    approved: bool
    set_id: str = Field(pattern=SET_ID)
    issuer: str = Field(min_length=1)
    cik: CIK
    periods: list[str] = Field(min_length=2, max_length=2)
    accession: str = Field(pattern=r"^[0-9]{10}-[0-9]{2}-[0-9]{6}$")
    primary_hash: Digest
    available_at: str
    metric: Literal["operating_margin"]
    claim: Literal["management_explains_change"]
    locator: str = Field(pattern=r"^[0-9-]{20}#[A-Za-z][A-Za-z0-9_.:-]{0,127}$")
    quote: str = Field(min_length=1, max_length=2000)


def _passage(archive: FilingArchive, review: _Review) -> str:
    try:
        root = html_tree(archive.read_blob(review.primary_hash))
    except (InvalidSet, OSError) as exc:
        raise InvalidEvidence("Cannot verify archived original") from exc
    anchor = review.locator.partition("#")[2]
    matches = root.xpath("//*[@id=$anchor]", anchor=anchor)
    if len(matches) != 1 or matches[0].tag != "p":
        raise InvalidEvidence("Missing or ambiguous paragraph")
    paragraph = matches[0]
    if (len(paragraph) or paragraph.xpath("ancestor-or-self::*[@hidden or @style or @aria-hidden]")):
        raise InvalidEvidence("Expected a plain text paragraph")
    passage = text(paragraph)
    if passage != review.quote or text(root).count(passage) != 1:
        raise InvalidEvidence("Missing or ambiguous reviewed passage")
    return passage


def _check_claim(passage: str, parent: dict) -> None:
    """Admit one explicit management statement, not a free-form causal inference."""
    values = {(row["period"], row["field"]): Fraction(row["value"]) for row in parent["inputs"]}
    before, after = (values[fy, "operating_income"] / values[fy, "revenue"] for fy in ("FY1", "FY2"))
    direction = "increase" if after > before else "decrease"
    first, second = (end[:4] for end in parent["filing"]["periods"])
    # Keep this vocabulary closed: a matching prefix cannot authorize arbitrary prose.
    if before == after or not re.fullmatch(
        rf"We attribute the {direction} in operating margin from {first} to {second} "
        r"(?:primarily )?to (?:higher|lower) (?:selling prices|freight costs(?: per unit)?)\.",
        passage,
    ):
        raise InvalidEvidence("Passage does not support this operating margin change")


def _eligible(parent: dict, checked: _Review) -> bool:
    if parent.get("replay_status") != "matched" or "filing" not in parent:
        raise InvalidEvidence("Expected a replayed filing comparison")
    filing = parent["filing"]
    if (checked.set_id != filing["set_id"] or checked.issuer != filing["issuer"]
            or checked.cik != filing["cik"] or checked.periods != filing["periods"]
            or not checked.locator.startswith(checked.accession + "#")):
        raise InvalidEvidence("Review does not match this comparison")
    if parent["answer"]["status"] in ("abstained", "blocked"):
        return False
    if parent["answer"]["status"] != "verified" or len(parent["inputs"]) != 4:
        raise InvalidEvidence("Expected verified margin inputs")

    cutoff = datetime.fromisoformat(parent["decision_at"])
    for period, end in zip(("FY1", "FY2"), checked.periods):
        originals = [doc for doc in filing["documents"]
                     if doc["form"] == "10-K" and doc["period_end"] == end]
        facts = [row for row in parent["inputs"] if row["period"] == period]
        if len(originals) != 1 or {row["field"] for row in facts} != {"revenue", "operating_income"}:
            raise InvalidEvidence("Missing or ambiguous annual evidence")
        original = originals[0]
        if (datetime.fromisoformat(original["available_at"]) > cutoff
                or any(row["period_end"] != end or row["cik"] != checked.cik
                       or row["accession"] != original["accession"]
                       or row["available_at"] != original["available_at"] for row in facts)):
            raise InvalidEvidence("Inconsistent annual evidence")
        if period == "FY2" and (
            checked.accession != original["accession"] or checked.available_at != original["available_at"]
            or any(row["primary_hash"] != checked.primary_hash for row in facts)
        ):
            raise InvalidEvidence("Review does not match the original filing")
    return True


def resolve_review(archive: FilingArchive | None, parent: dict, review: dict | None) -> dict | None:
    """Return only the archived citation. An absent review or withheld comparison yields None.

    Load the review from trusted local configuration, never from a model or request.
    The caller retains the separate review alongside the citation for replay.
    """
    if review is None:
        return None
    try:
        checked = _Review.model_validate(review)
    except ValidationError as exc:
        raise InvalidEvidence("Invalid attribution review") from exc
    if not checked.approved:
        raise InvalidEvidence("Unapproved attribution")
    try:
        if not _eligible(parent, checked):
            return None
        if archive is None:
            raise InvalidEvidence("Missing filing archive")
        quote = _passage(archive, checked)
        _check_claim(quote, parent)
    except InvalidEvidence:
        raise
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        raise InvalidEvidence("Malformed replay evidence") from exc
    return {
        "quote": quote, "locator": checked.locator,
        "accession": checked.accession, "primary_hash": checked.primary_hash,
    }
