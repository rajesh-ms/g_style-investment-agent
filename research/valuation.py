"""Year-end FCFF valuation. Only the displayed figures are rounded."""

from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import market
from .journal import IntegrityError, utc
from .studies import StudyBook, fingerprint

Amount = Annotated[str, Field(pattern=r"^-?(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,6})?$")]


class Year(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fcff: Amount
    sensitivity: Amount


class Assumptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    years: list[Year] = Field(min_length=1, max_length=30)
    discount_pct: Amount
    growth_pct: Amount
    net_debt: Amount
    shares: Amount
    rate_shock_pp: Amount
    pass_through_pct: Amount
    demand_pct: Amount

    @property
    def stressed_rate_pct(self) -> Fraction:
        return Fraction(self.discount_pct) + Fraction(self.rate_shock_pp) * Fraction(self.pass_through_pct) / 100

    @model_validator(mode="after")
    def valid(self) -> Self:
        if Fraction(self.shares) <= 0:
            raise ValueError("Diluted shares must be positive.")
        if not -100 < Fraction(self.growth_pct) < min(Fraction(self.discount_pct), self.stressed_rate_pct):
            raise ValueError("Growth must exceed -100% and be below both discount rates.")
        return self


def _case(flows: list[Fraction], rate: Fraction, growth: Fraction,
          debt: Fraction, shares: Fraction, price: Fraction) -> tuple[Fraction, dict]:
    years = []
    enterprise = Fraction(0)
    for i, flow in enumerate(flows, 1):
        factor = (1 + rate) ** -i
        pv = flow * factor
        enterprise += pv
        years.append({"year": i, "fcff": f"{flow:z.2f}", "factor": f"{factor:.6f}",
                      "pv": f"{pv:z.2f}"})
    terminal = flows[-1] * (1 + growth) / (rate - growth)
    terminal_pv = terminal * factor
    enterprise += terminal_pv
    equity = enterprise - debt
    value = equity / shares
    return value, {
        "discount_pct": f"{100 * rate:z.14f}".rstrip("0").rstrip("."),
        "years": years, "terminal_value": f"{terminal:z.2f}",
        "terminal_pv": f"{terminal_pv:z.2f}", "enterprise": f"{enterprise:z.2f}",
        "equity": f"{equity:z.2f}", "value_per_share": f"{value:z.2f}",
        "gap_per_share": f"{value - price:z.2f}",
    }


def calculate(assumptions: dict, close: str) -> dict:
    model = Assumptions.model_validate(assumptions)
    flows = [Fraction(row.fcff) for row in model.years]
    rate = Fraction(model.discount_pct) / 100
    stressed_rate = model.stressed_rate_pct / 100
    growth = Fraction(model.growth_pct) / 100
    debt = Fraction(model.net_debt)
    shares = Fraction(model.shares)
    price = Fraction(close)
    demand = Fraction(model.demand_pct)
    changes = [Fraction(row.sensitivity) for row in model.years]
    stressed = [flow + demand * change for flow, change in zip(flows, changes)]
    _, base = _case(flows, rate, growth, debt, shares, price)
    value, downside = _case(stressed, stressed_rate, growth, debt, shares, price)
    # FCFF and the terminal perpetuity are linear in demand. Debt is fixed.
    slope, _ = _case(changes, stressed_rate, growth, Fraction(0), shares, price)
    threshold = demand + (price - value) / slope if slope else None
    return {"base": base, "downside": downside, "sensitivity_per_pct": f"{slope:z.2f}",
            "break_even_demand_pct": f"{threshold:z.2f}" if threshold is not None else None,
            "break_even_reason": None if slope else "all_demand_levels" if price == value else "unreachable"}


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feed_id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=128)
    symbol: str = Field(pattern=r"^[A-Z0-9.-]+$", max_length=64)
    session: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    decision_at: str
    share_basis: Literal["as_traded"]
    assumptions: Assumptions
    parent_id: UUID | None = None

    @field_validator("decision_at")
    @classmethod
    def cutoff(cls, value: str) -> str:
        try:
            return utc(datetime.fromisoformat(value))
        except OverflowError:
            raise ValueError("Invalid decision time.") from None


class Submission(Request):
    submission_id: UUID
    preview_digest: str


METHOD = "fcff-year-end-v1"


def _check_price(inputs: dict, snapshot: dict) -> None:
    if (not snapshot["bars"] or not snapshot["sessions"]
            or snapshot["sessions"][-1] != inputs["session"]
            or snapshot["bars"][-1]["session"] != inputs["session"]
            or snapshot["currency"] != "USD" or snapshot["basis"] != inputs["share_basis"]
            or any(snapshot[k] != inputs[k] for k in ("symbol", "feed_id", "decision_at"))):
        raise ValueError("Incompatible reference price.")


def _parent_digest(book: StudyBook, inputs: dict, snapshot: dict) -> str | None:
    if inputs["parent_id"] is None:
        return None
    parent = book.read(inputs["parent_id"])
    if parent["kind"] != "valuation" or parent["result"]["market_digest"] != fingerprint(snapshot):
        raise ValueError("Parent price changed.")
    original = parent["result"]["inputs"]["assumptions"]
    updated = inputs["assumptions"]
    shocks = {"rate_shock_pp", "demand_pct"}
    if (any(original[k] != updated[k] for k in original.keys() - shocks)
            or all(Fraction(original[k]) == Fraction(updated[k]) for k in shocks)):
        raise ValueError("Change only the rate or demand shock.")
    return parent["snapshot_digest"]


def install(router: APIRouter, book: StudyBook, market_root: Path) -> None:
    @market.read_operation()
    def evaluate(saved: dict) -> dict:
        snapshot = saved["snapshot"]
        inputs = saved["inputs"]
        if saved["method"] != METHOD or Request.model_validate(inputs).model_dump(mode="json") != inputs:
            raise IntegrityError
        try:
            market.verify(market_root, snapshot)
            _check_price(inputs, snapshot)
            if _parent_digest(book, inputs, snapshot) != saved["parent_digest"]:
                raise IntegrityError
        except (ValueError, LookupError, OSError) as exc:
            raise IntegrityError from exc
        price = snapshot["bars"][-1]
        return {"status": "verified", "method": METHOD, "inputs": inputs, "price": price,
                "market_digest": fingerprint(snapshot), "provider": snapshot["provider"],
                "source_sha256": snapshot["source_sha256"], "actions": snapshot["actions"],
                **calculate(inputs["assumptions"], price["close"])}

    book.register("valuation", evaluate)

    @market.read_operation()
    def prepare(body: Request):
        inputs = body.model_dump(mode="json", include=set(Request.model_fields))
        try:
            snapshot = market.pin(market_root, body.feed_id, body.symbol, body.decision_at)
            _check_price(inputs, snapshot)
            parent_digest = _parent_digest(book, inputs, snapshot)
        except (ValueError, LookupError, OSError):
            raise HTTPException(409, "Check the price session, cutoff and parent scenario.") from None
        return {"method": METHOD, "inputs": inputs, "snapshot": snapshot, "parent_digest": parent_digest}

    @router.post("/valuations/preview")
    def preview(body: Request):
        saved = prepare(body)
        return {"preview_digest": fingerprint(saved), "inputs": saved["inputs"],
                "market_digest": fingerprint(saved["snapshot"]),
                "price": saved["snapshot"]["bars"][-1]}

    @router.post("/valuations", status_code=201)
    def submit(body: Submission):
        identity = str(body.submission_id)
        request = body.model_dump(mode="json")
        with book.guard(identity), market.read_operation():
            if prior := book.previous(identity, request):
                return prior
            saved = prepare(body)
            if fingerprint(saved) != body.preview_digest:
                raise HTTPException(409, "Review the changed valuation again.")
            return book.record("valuation", saved, decision_at=body.decision_at,
                               parent_id=saved["inputs"]["parent_id"], submission_id=identity, request=request)
