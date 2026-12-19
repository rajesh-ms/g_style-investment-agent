"""Replay named historical close/volume rules against reviewed daily prices."""

from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import market
from .journal import IntegrityError, utc
from .market_review import instant
from .studies import StudyBook, fingerprint

METHOD = "setup-close-v1"
Price = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,11})(\.[0-9]{1,6})?$")]


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(pattern=r"\S", max_length=80)
    version: int = Field(ge=1, le=9999)
    trigger_close: Price
    min_volume: int = Field(ge=0, le=10**12)
    invalidate_close: Price
    expiry_sessions: int = Field(ge=1, le=30)
    tie_policy: Literal["invalidation_first"]
    missing_policy: Literal["withhold"]
    exit_policy: Literal["first_terminal"]

    @field_validator("trigger_close", "invalidate_close")
    @classmethod
    def positive(cls, value: str) -> str:
        if Decimal(value) <= 0:
            raise ValueError("A price must be positive.")
        return value


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feed_id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=128)
    symbol: str = Field(pattern=r"^[A-Z0-9][A-Z0-9.-]*$", max_length=64)
    start_session: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    decision_at: str
    basis: Literal["as_traded"]
    rule: Rule

    @field_validator("decision_at")
    @classmethod
    def cutoff(cls, value: str) -> str:
        return utc(instant(value))


class Submission(Request):
    submission_id: UUID
    preview_digest: str


def _evidence(saved: dict) -> dict:
    snapshot = saved["snapshot"]
    sources = ("provider", "calendar", "currency", "basis", "manifest_sha256",
               "source_sha256", "bars_sha256")
    return {"market_digest": fingerprint([snapshot, saved["observations"]]),
            "sources": {k: snapshot[k] for k in sources}}


def _observations(root: Path, body: Request, snapshot: dict) -> list[dict]:
    if (snapshot["feed_id"] != body.feed_id or snapshot["symbol"] != body.symbol
            or snapshot["decision_at"] != body.decision_at or snapshot["basis"] != body.basis
            or snapshot["calendar"] != "XNYS" or snapshot["currency"] != "USD"
            or snapshot["start"] != body.start_session or snapshot["end"] is not None
            or not 1 <= len(snapshot["sessions"]) <= 30
            or snapshot["sessions"][0] != body.start_session
            or any(action["type"] == "split" for action in snapshot["actions"])):
        raise ValueError("Incompatible setup evidence")

    # A pin at the review cutoff can contain corrections to earlier sessions.
    # Bind the original prints to the very same reviewed bytes, not a newer feed.
    bars = snapshot["bars"]
    if any(bar["revision"] > 1 for bar in bars):
        history = market.inspect(root, body.feed_id, body.symbol)
        if history["manifest_sha256"] != snapshot["manifest_sha256"]:
            raise ValueError("Changed feed")
        first = {bar["session"]: bar for bar in history["bars"] if bar["revision"] == 1}
        bars = [first[session] for session in snapshot["sessions"]]
    if any(bar["available_at"][:10] != bar["session"] for bar in bars):
        raise ValueError("Missing same-day publication")
    return bars


def _track(rule: Rule, bars: list[dict]) -> dict:
    timeline, chart = [], []
    for number, bar in enumerate(bars, 1):
        state = "watching"
        close = Decimal(bar["close"])
        if close <= Decimal(rule.invalidate_close):
            state = "invalidated"
        elif close >= Decimal(rule.trigger_close) and bar["volume"] >= rule.min_volume:
            state = "triggered"
        elif number == rule.expiry_sessions:
            state = "expired"
        timeline.append({"session": bar["session"], "state": state})
        chart.append({k: bar[k] for k in ("session", "close", "volume", "available_at", "revision")})
        if state != "watching":
            break
    return {"timeline": timeline, "chart": chart, "state": state,
            "triggered_session": bar["session"] if state == "triggered" else None}


def install(router: APIRouter, book: StudyBook, market_root: Path) -> None:
    @market.read_operation()
    def evaluate(saved: dict) -> dict:
        inputs = saved["inputs"]
        body = Request.model_validate(inputs)
        snapshot = saved["snapshot"]
        if saved["method"] != METHOD or body.model_dump() != inputs:
            raise IntegrityError
        try:
            market.verify(market_root, snapshot)
            if _observations(market_root, body, snapshot) != saved["observations"]:
                raise IntegrityError
        except (ValueError, OSError) as exc:
            raise IntegrityError from exc
        return {"status": "verified", "method": METHOD, "inputs": inputs,
                "feed_id": body.feed_id, "symbol": body.symbol, "decision_at": body.decision_at,
                **_evidence(saved), **_track(body.rule, saved["observations"])}

    book.register("setup", evaluate)

    @market.read_operation()
    def prepare(body: Request) -> dict:
        inputs = body.model_dump(include=set(Request.model_fields))
        try:
            snapshot = market.pin(market_root, body.feed_id, body.symbol, body.decision_at,
                                  start=body.start_session)
            observations = _observations(market_root, body, snapshot)
        except (ValueError, OSError):
            raise HTTPException(409, "Check the feed, symbol, session range and publication time.") from None
        return {"method": METHOD, "inputs": inputs, "snapshot": snapshot, "observations": observations}

    @router.post("/setups/preview")
    def preview(body: Request):
        saved = prepare(body)
        return {"inputs": saved["inputs"], "preview_digest": fingerprint(saved),
                "sessions": saved["snapshot"]["sessions"], **_evidence(saved)}

    @router.post("/setups", status_code=201)
    def submit(body: Submission):
        identity = str(body.submission_id)
        request = body.model_dump(mode="json")
        with book.guard(identity), market.read_operation():
            if prior := book.previous(identity, request):
                return prior
            saved = prepare(body)
            if fingerprint(saved) != body.preview_digest:
                raise HTTPException(409, "Review the changed setup again.")
            return book.record("setup", saved, decision_at=body.decision_at,
                               submission_id=identity, request=request)
