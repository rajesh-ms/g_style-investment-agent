"""Compare three reviewed annual filing snapshots at one decision time."""

import os
from datetime import datetime
from fractions import Fraction
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import peers
from .filings import InvalidSet
from .filings.evaluation import evaluate_filing
from .filings.snapshot import FilingSnapshot, available_at, select_snapshot
from .journal import IntegrityError, canonical, utc
from .studies import StudyBook, fingerprint


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    set_ids: list[str] = Field(min_length=3, max_length=3)
    decision_at: str
    criterion: Literal["projected_operating_margin"]
    shock_pp: str = Field(pattern=r"^-?(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,6})?$")
    protocol: peers.Protocol
    mode: Literal["local", "copilot"]

    @field_validator("decision_at")
    @classmethod
    def cutoff(cls, value: str) -> str:
        try:
            return utc(datetime.fromisoformat(value))
        except OverflowError:
            raise ValueError("Invalid UTC cutoff.") from None

    @field_validator("shock_pp")
    @classmethod
    def in_range(cls, value: str) -> str:
        if abs(Fraction(value)) > 100:
            raise ValueError("Scenario must be within 100 percentage points.")
        return value


class Submission(Request):
    preview_digest: str
    submission_id: UUID


def _display(value: Fraction) -> str:
    # Keep scenario precision; round repeating percentages only for display.
    whole, rem = divmod(abs(value.numerator) * 1_000_000, value.denominator)
    rounded = whole + (2 * rem >= value.denominator)
    integer, decimal = divmod(rounded, 1_000_000)
    digits = f"{decimal:06d}".rstrip("0") or "0"
    return f"{'-' if value < 0 and rounded else ''}{integer}.{digits}"


def _scenario(issuers: list[str], values: list[Fraction]) -> dict:
    leaders = [name for name, value in zip(issuers, values) if value == max(values)]
    return {"winner": leaders[0] if len(leaders) == 1 else None, "leaders": leaders,
            "margins_pct": [_display(value) for value in values]}


def _compare(archive, saved: dict) -> dict:
    if archive is None:
        raise IntegrityError
    rows, margins = [], []
    shock = saved["shock_pp"]
    selected = [FilingSnapshot.model_validate_json(canonical(raw)) for raw in saved["snapshots"]]
    if (len(selected) != 3 or len({s.cik for s in selected}) != 3
            or len({s.issuer.casefold() for s in selected}) != 3
            or [s.set_id for s in selected] != saved["set_ids"]):
        raise IntegrityError
    for snapshot in selected:
        if utc(snapshot.decision_at) != saved["decision_at"] or any(
            f.cik != snapshot.cik or f.period_end not in snapshot.periods
            or available_at(f) > snapshot.decision_at for f in snapshot.filings
        ):
            raise IntegrityError
        report = evaluate_filing(archive, snapshot)
        row = {"set_id": snapshot.set_id, "issuer": snapshot.issuer,
               "periods": report.filing["periods"], "unit": "USD",
               "status": report.answer.status, "reason": report.answer.reason,
               "fy1_pct": None, "fy2_pct": None, "delta_pp": None,
               "base_pct": None, "disputed_pct": None,
               "citations": list(report.answer.citations), "sources": report.filing["documents"]}
        if report.answer.status == "verified":
            if any(item["unit"] != "USD" for item in report.inputs):
                raise IntegrityError
            cells = {i["field"]: Fraction(i["value"]) for i in report.inputs if i["period"] == "FY2"}
            margin = 100 * cells["operating_income"] / cells["revenue"]
            margins.append(margin)
            row.update(report.answer.metrics, base_pct=_display(margin),
                       disputed_pct=_display(margin if rows else margin + Fraction(shock)))
        rows.append(row)
    mismatched = len({s.periods for s in selected}) != 1
    if len(margins) != 3 or mismatched:
        blocked = mismatched or any(row["status"] == "blocked" for row in rows)
        return {"rows": rows, "base": None, "disputed": None, "winner": None, "material": False,
                "status": "blocked" if blocked else "abstained", "dissent": None, "reversal": None,
                "reason": ("Fiscal periods do not match." if mismatched
                           else "Three verified margins for matching fiscal periods are required.")}
    names = [r["issuer"] for r in rows]
    base = _scenario(names, margins)
    disputed = _scenario(names, [margins[0] + Fraction(shock), *margins[1:]])
    winner = base["winner"] if base["winner"] == disputed["winner"] else None
    threshold = _display(max(margins[1:]) - margins[0])
    return {"rows": rows, "base": base, "disputed": disputed, "winner": winner,
            "material": base["leaders"] != disputed["leaders"],
            "status": "verified" if winner else "abstained",
            "reason": None if winner else "No unique leader across both scenarios.",
            "dissent": f"{names[0]}: unchanged versus {shock} pp. Neither projection is verified.",
            "reversal": f"{names[0]} ties the best peer at {threshold} pp; leads above and loses below."}


def _evidence(saved: dict, result: dict) -> peers.Evidence:
    return peers.Evidence(decision_at=saved["decision_at"],
                          snapshot_digest=fingerprint(saved["snapshots"]),
                          refs=tuple(ref for row in result["rows"] for ref in row["citations"]),
                          margins_pct=tuple(result["base"]["margins_pct"]), shock_pp=saved["shock_pp"])


def _evaluate(archive, saved: dict) -> dict:
    result = _compare(archive, saved)
    result.update(
        criterion=saved["criterion"], shock_pp=saved["shock_pp"], protocol=saved["protocol"],
        mode=saved["mode"], model=saved["model"], run_id=saved["run_id"],
        evidence_digest=fingerprint(saved["snapshots"]), exchange=[],
        usage={"calls": 0, "tokens": 0, "latency_ms": 0, "cost": "0", "repairs": 0},
        business_quality="Historical operating margins measure profitability only.",
        valuation="Unavailable: projected margins are assumptions, not a valuation.",
        portfolio_fit="Unavailable: holdings and investment policy required.",
    )
    if result["base"] is not None:
        trial = peers.replay_protocol(_evidence(saved, result), saved["trial"], run_id=saved["run_id"])
        if trial["protocol"] != saved["protocol"] or trial["model"] != saved["model"]:
            raise IntegrityError
        result.update(usage=trial["usage"], exchange=trial["exchange"])
        if trial["status"] == "failed":
            result.update(status="failed", winner=None, reason=f"Peer review failed: {trial['reason']}.")
    elif saved["trial"] is not None:
        raise IntegrityError
    return result


def install(router: APIRouter, book: StudyBook, set_ids: tuple[str, ...]) -> None:
    """Register the peer comparison workflow on the existing desk."""
    archive = book.journal.archive
    book.register("comparison", lambda saved: _evaluate(archive, saved))

    @router.get("/comparisons/catalog")
    def catalog():
        sets = []
        if archive:
            for name in dict.fromkeys(set_ids):
                try:
                    source = archive.load(name)
                except InvalidSet:
                    continue
                sets.append({"set_id": name, "issuer": source.issuer, "periods": source.periods})
        return {"sets": sets}

    def prepare(body: Request):
        if not archive or not set(body.set_ids) <= set(set_ids):
            raise HTTPException(409, "Choose reviewed sets.")
        cutoff = datetime.fromisoformat(body.decision_at)
        try:
            selected = [select_snapshot(archive, name, cutoff) for name in body.set_ids]
        except InvalidSet:
            raise IntegrityError from None
        if len({s.cik for s in selected}) != 3 or len({s.issuer.casefold() for s in selected}) != 3:
            raise HTTPException(409, "Choose three different issuers.")
        saved = {**body.model_dump(include=set(Request.model_fields)),
                 "snapshots": [s.model_dump(mode="json") for s in selected], "model": None}
        try:
            result = _compare(archive, saved)
        except InvalidSet:
            raise IntegrityError from None
        outbound = None
        if body.mode == "copilot" and result["base"] is not None:
            saved["model"] = os.environ.get("RESEARCH_MODEL", "gpt-6.3-astra")
            outbound = peers.preview_protocol(_evidence(saved, result), protocol=body.protocol,
                                              model=saved["model"])
        preview = {"preview_digest": fingerprint([saved, outbound]), "rows": result["rows"],
                   "decision_at": saved["decision_at"], "model": saved["model"],
                   "outbound": outbound, "reason": result["reason"]}
        return saved, result, preview

    @router.post("/comparisons/preview")
    def preview(body: Request):
        return prepare(body)[2]

    @router.post("/comparisons", status_code=201)
    def submit(body: Submission):
        identity, request = str(body.submission_id), body.model_dump(mode="json")
        with book.guard(identity):
            if prior := book.previous(identity, request):
                return prior
            saved, result, expected = prepare(body)
            if expected["preview_digest"] != body.preview_digest:
                raise HTTPException(409, "Preview changed.")
            saved.update(run_id=identity, trial=None)
            if result["base"] is not None:
                saved["trial"] = peers.run_protocol(_evidence(saved, result), run_id=identity,
                                                    protocol=body.protocol, model=saved["model"])
            return book.record("comparison", saved, decision_at=saved["decision_at"],
                               submission_id=identity, request=request)
