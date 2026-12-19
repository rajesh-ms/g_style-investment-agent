"""Schema and invariants shared by local price import and offline replay."""

import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import PureWindowsPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .market_calendar import MarketError, day, sessions


def instant(text: str) -> datetime:
    if not isinstance(text, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)",
        text,
    ):
        raise MarketError("Expected UTC timestamp")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise MarketError("Invalid UTC timestamp") from None


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


Text = Annotated[str, Field(pattern=r"\S")]
Number = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)(\.[0-9]+)?$")]
Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9.-]*$")]


class License(Strict):
    terms: Text
    use: bool
    retain: bool
    cost: Number
    expires_at: str | None


class File(Strict):
    path: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-][a-zA-Z0-9_.-]*$")]
    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Identity(Strict):
    feed_id: str
    currency: Literal["USD"]
    basis: Literal["as_traded"]


class Action(Strict):
    symbol: Symbol
    session: str
    type: Literal["split", "dividend"]
    value: Number
    available_at: str | None


class Manifest(Identity):
    version: int
    label: Text
    provider: Text
    mode: Literal["as_of", "historical_reconstruction"]
    availability_evidence: Text
    license: License
    calendar: Literal["XNYS"]
    first_session: str
    last_session: str
    symbols: list[Symbol]
    bars: File
    source: File
    actions: list[Action]


class Bar(Identity):
    symbol: Symbol
    session: str
    available_at: str | None
    revision: Annotated[int, Field(ge=1)]
    open: Number
    high: Number
    low: Number
    close: Number
    volume: Annotated[int, Field(ge=0)]


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return result


def manifest_data(raw: bytes) -> dict:
    try:
        review = Manifest.model_validate(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique))
    except (ValueError, RecursionError):
        raise MarketError("Invalid market manifest") from None
    if review.version != 1 or not review.symbols or len(set(review.symbols)) != len(review.symbols):
        raise MarketError("Unsupported version or ambiguous symbols")
    for file in (review.bars, review.source):
        if file.path.endswith(".") or PureWindowsPath(file.path).is_reserved():
            raise MarketError("Invalid source filename")
    rights = review.license
    if not rights.use or not rights.retain:
        raise MarketError("Permission to use and retain is required")
    if rights.expires_at is not None and instant(rights.expires_at) <= datetime.now(UTC):
        raise MarketError("Market license expired")
    return review.model_dump()


def reviewed_rows(review, payload):
    expected = sessions(day(review["first_session"]), day(review["last_session"]))
    if review["first_session"] not in expected or review["last_session"] not in expected:
        raise MarketError("Coverage must begin and end on exchange sessions")
    actions = set()
    for action in review["actions"]:
        key = (action["symbol"], action["session"], action["type"])
        if (key in actions or action["symbol"] not in review["symbols"]
                or action["session"] not in expected or Decimal(action["value"]) <= 0):
            raise MarketError("Invalid corporate action")
        actions.add(key)
        if review["mode"] == "as_of":
            instant(action["available_at"])
        elif action["available_at"] is not None:
            raise MarketError("Historical publication time must be unknown")
    observed = {}
    try:
        rows = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique)
        if not isinstance(rows, list) or not rows:
            raise ValueError
        for row in rows:
            bar = Bar.model_validate(row)
            if bar.feed_id != review["feed_id"] or bar.symbol not in review["symbols"]:
                raise MarketError("Bar does not match feed identity")
            if bar.session not in expected:
                raise MarketError("Bar outside declared exchange sessions")
            observed.setdefault((bar.symbol, bar.session), []).append(bar)
            if review["mode"] == "as_of":
                if instant(bar.available_at) < expected[bar.session]:
                    raise MarketError("Publication before session close")
            elif bar.available_at is not None:
                raise MarketError("Historical publication time must be unknown")
            low, high = Decimal(bar.low), Decimal(bar.high)
            if not (0 < low <= Decimal(bar.open) <= high and low <= Decimal(bar.close) <= high):
                raise MarketError("Inconsistent OHLC range")
    except MarketError:
        raise
    except (ValueError, RecursionError):
        raise MarketError("Invalid daily bars") from None
    if len(observed) != len(expected) * len(review["symbols"]):
        raise MarketError("Missing daily session")
    ordered = []
    for key in sorted(observed):
        previous = None
        for number, bar in enumerate(sorted(observed[key], key=lambda b: b.revision), 1):
            if bar.revision != number or (previous is not None and (
                bar.available_at is None or instant(bar.available_at) <= instant(previous.available_at)
            )):
                raise MarketError("Ambiguous daily revision history")
            ordered.append(bar.model_dump())
            previous = bar
    return ordered
