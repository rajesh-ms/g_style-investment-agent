"""Local, point-in-time portfolio fit studies."""

from collections import defaultdict
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, ValidationError, model_validator

from . import market
from .journal import IntegrityError, utc
from .market_calendar import close, day, latest
from .studies import StudyBook, fingerprint

METHOD = "portfolio-fit-v1"
Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9.-]{1,64}$")]
Label = Annotated[str, Field(min_length=1, max_length=100, pattern=r"\S")]
Amount = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,17})(\.[0-9]{1,6})?$")]
Session = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]


def _utc(value: str) -> str:
    try:
        return utc(datetime.fromisoformat(value))
    except OverflowError:
        raise ValueError("Invalid time.") from None


Instant = Annotated[str, AfterValidator(_utc)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Weight(Model):
    issuer: Symbol
    pct: Amount


class Position(Model):
    symbol: Symbol
    unit: Literal["shares", "usd"]
    amount: Amount


class Holding(Position):
    kind: Literal["direct"]


class FundDetails(Model):
    kind: Literal["fund"]
    weights_session: Session
    weights_available_at: Instant
    weights: list[Weight] = Field(min_length=1, max_length=500)


class Fund(Position, FundDetails):
    pass


class Policy(Model):
    name: Label
    version: Label
    objective: Label
    horizon: Label
    benchmark: Label
    cap_pct: Amount
    cash_floor: Amount
    loss_limit_pct: Amount
    comparison: Literal["inclusive", "strict"]
    ranking: Literal["highest_score", "lowest_loss"]
    tie: Literal["share", "prefer_no_change"]
    missing: Literal["block"]
    exit: Literal["manual"]
    max_weight_age_days: str = Field(pattern=r"^(0|[1-9][0-9]{0,2})$")
    confirmed: StrictBool


class Alternative(Model):
    name: Label
    symbol: Symbol
    funding: Symbol | None
    amount: Amount
    cost: Amount
    score: Amount


class DirectPurchase(Alternative):
    kind: Literal["direct"]


class FundPurchase(Alternative, FundDetails):
    pass


class Downside(Model):
    issuer: Symbol
    loss_pct: Amount
    other_loss_pct: Amount


class Request(Model):
    parent_id: UUID | None = None
    workspace: Literal["fictional", "personal"]
    name: Label
    decision_at: Instant
    session: Session
    holdings_session: Session
    available_at: Instant
    feed_id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=128)
    cash: Amount
    holdings: list[Annotated[Holding | Fund, Field(discriminator="kind")]] = Field(max_length=50)
    policy: Policy
    downside: Downside
    no_change_score: Amount
    alternatives: list[Alternative | DirectPurchase | FundPurchase] = Field(min_length=1, max_length=12)

    def funds(self) -> list[Fund | FundPurchase]:
        return [item for item in [*self.holdings, *self.alternatives] if isinstance(item, (Fund, FundPurchase))]

    @model_validator(mode="after")
    def reviewed(self) -> Self:
        if not self.policy.confirmed or (self.feed_id == "example-eod") != (self.workspace == "fictional"):
            raise ValueError("Check workspace and policy confirmation.")
        if any(Fraction(p) > 100 for p in (self.policy.cap_pct, self.policy.loss_limit_pct,
                                           self.downside.loss_pct, self.downside.other_loss_pct)):
            raise ValueError("Invalid percentage.")
        symbols = {h.symbol for h in self.holdings}
        if (not symbols and not Fraction(self.cash)) or len(symbols) != len(self.holdings):
            raise ValueError("Use unique holdings or a cash balance.")
        if any(not Fraction(h.amount) for h in self.holdings):
            raise ValueError("Nonpositive position.")
        funds = self.funds()
        fund_symbols = {f.symbol for f in funds}
        if self.downside.issuer in fund_symbols:
            raise ValueError("Stress an underlying issuer, not a fund.")
        disclosures = {}
        for fund in funds:
            weights = {w.issuer: Fraction(w.pct) for w in fund.weights}
            if (len(weights) != len(fund.weights) or fund_symbols & weights.keys()
                    or not all(weights.values()) or sum(weights.values()) != 100):
                raise ValueError("Incomplete or ambiguous fund coverage.")
            disclosure = (fund.weights_session, fund.weights_available_at, weights)
            if disclosures.setdefault(fund.symbol, disclosure) != disclosure:
                raise ValueError("Conflicting fund disclosures.")
        names = {"no change"}
        for a in self.alternatives:
            classified = isinstance(a, (DirectPurchase, FundPurchase))
            if classified == (a.symbol in symbols):
                raise ValueError("Classify only new purchases. Held symbols inherit their holding.")
            if isinstance(a, DirectPurchase) and a.symbol in fund_symbols:
                raise ValueError("Conflicting purchase types.")
            name = a.name.strip().casefold()
            if (name in names or not Fraction(a.amount) or a.symbol == a.funding
                    or (a.funding and a.funding not in symbols)):
                raise ValueError("Invalid change or funding.")
            names.add(name)
        return self


class Submission(Request):
    submission_id: UUID
    preview_digest: str


def _validated[T: Request](schema: type[T], payload: object) -> T:
    # FastAPI's default 422 body can echo the entire portfolio on a missing field.
    try:
        return schema.model_validate(payload)
    except ValidationError:
        raise HTTPException(422, "Check portfolio fields, percentages, workspace and policy confirmation.") from None


def _display(value: Fraction) -> str:
    return f"{value:z.6f}".rstrip("0").rstrip(".")


def _limit(vetoes: list, label: str, value: Fraction, bound: str, strict: bool, floor=False):
    threshold = Fraction(bound)
    unit = " USD" if floor else "%"
    if strict and value == threshold:
        reason = "equals the excluded boundary of"
    elif (value < threshold if floor else value > threshold):
        reason = "is below" if floor else "exceeds"
        if _display(value) == _display(threshold):
            reason = "before rounding " + reason
    else:
        return
    vetoes.append(f"{label} {_display(value)}{unit} {reason} {bound}{unit}.")


def _compare(body: Request, prices: dict) -> list[dict]:
    holdings = {h.symbol: Fraction(h.amount) * (
        Fraction(prices[h.symbol]["close"]) if h.unit == "shares" else 1
    ) for h in body.holdings}
    funds = {f.symbol: f.weights for f in body.funds()}
    policy = body.policy
    strict = policy.comparison == "strict"
    rows = []
    ranks = {}
    for change in [None, *body.alternatives]:
        positions = holdings.copy()
        cash = Fraction(body.cash)
        vetoes = []
        if change:
            amount = Fraction(change.amount)
            required = amount + Fraction(change.cost)
            available = positions[change.funding] if change.funding else cash
            if available < required:
                vetoes.append(f"Insufficient {change.funding or 'cash'}: {_display(available)} USD "
                              f"available, {_display(required)} USD needed including costs.")
                rows.append({"name": change.name, "score": change.score, "rank": None,
                             "vetoes": vetoes, "cash": None, "total": None, "exposures": None,
                             "loss": None, "loss_pct": None, "concentration_pct": None})
                continue
            if change.funding:
                positions[change.funding] -= required
            else:
                cash -= required
            positions[change.symbol] = positions.get(change.symbol, 0) + amount
        total = cash + sum(positions.values())
        indirect = defaultdict(Fraction)
        for fund in funds.keys() & positions.keys():
            value = positions.pop(fund)
            for weight in funds[fund]:
                indirect[weight.issuer] += value * Fraction(weight.pct) / 100
        exposures = {}
        loss = concentration = Fraction()
        shock = body.downside
        for issuer in sorted(positions.keys() | indirect.keys()):
            direct = positions.get(issuer, Fraction())
            pct = (direct + indirect[issuer]) * 100 / total
            concentration = max(concentration, pct)
            rate = shock.loss_pct if issuer == shock.issuer else shock.other_loss_pct
            loss += (direct + indirect[issuer]) * Fraction(rate) / 100
            exposures[issuer] = {"direct": _display(direct), "indirect": _display(indirect[issuer]),
                                 "pct": _display(pct)}
            _limit(vetoes, f"{issuer} exposure", pct, policy.cap_pct, strict)
        _limit(vetoes, "Cash", cash, policy.cash_floor, strict, floor=True)
        _limit(vetoes, "Downside loss", loss * 100 / total, policy.loss_limit_pct, strict)
        score = change.score if change else body.no_change_score
        if not vetoes:
            key = -Fraction(score) if policy.ranking == "highest_score" else loss / total
            ranks[len(rows)] = (key, policy.tie == "prefer_no_change" and change is not None)
        rows.append({"name": change.name if change else "No change", "exposures": exposures,
                     "total": _display(total), "cash": _display(cash), "loss": _display(loss),
                     "loss_pct": _display(loss * 100 / total), "concentration_pct": _display(concentration),
                     "score": score, "vetoes": vetoes, "rank": None})
    for index, key in ranks.items():
        rows[index]["rank"] = 1 + sum(other < key for other in ranks.values())
    return rows


def _check_dates(body: Request):
    cutoff = datetime.fromisoformat(body.decision_at)
    session = latest(cutoff)
    if not (body.session == body.holdings_session == session.isoformat()
            and close(session) <= datetime.fromisoformat(body.available_at) <= cutoff):
        raise ValueError("Stale holdings.")
    for fund in body.funds():
        dated = day(fund.weights_session)
        end = close(dated)
        if not (end and 0 <= (session - dated).days <= int(body.policy.max_weight_age_days)
                and end <= datetime.fromisoformat(fund.weights_available_at) <= cutoff):
            raise ValueError("Stale weights.")


def _evidence(saved: dict):
    source = next(iter(saved["snapshots"].values()))
    return {"inputs": saved["inputs"], "market_digest": fingerprint(saved["snapshots"]),
            "policy_digest": fingerprint(saved["inputs"]["policy"]),
            "provider": source["provider"], "source_sha256": source["source_sha256"],
            "prices": {symbol: s["bars"][-1] for symbol, s in saved["snapshots"].items()}}


def install(router: APIRouter, book: StudyBook, market_root: Path) -> None:
    @market.read_operation()
    def freeze(body: Request):
        _check_dates(body)
        parent_digest = None
        if body.parent_id:
            parent = book.read(str(body.parent_id))
            if parent["kind"] != "portfolio" or parent["result"]["inputs"]["workspace"] != body.workspace:
                raise ValueError("Invalid parent portfolio.")
            parent_digest = parent["snapshot_digest"]
        symbols = {h.symbol for h in body.holdings} | {a.symbol for a in body.alternatives}
        snapshots = {s: market.pin(market_root, body.feed_id, s, body.decision_at, start=body.session)
                     for s in sorted(symbols)}
        if any(s["sessions"] != [body.session] or s["currency"] != "USD" or s["basis"] != "as_traded"
               for s in snapshots.values()):
            raise ValueError("Incompatible prices.")
        return {"method": METHOD, "inputs": body.model_dump(mode="json", include=set(Request.model_fields)),
                "parent_digest": parent_digest, "snapshots": snapshots}

    def prepare(body: Request):
        try:
            return freeze(body)
        except (ValueError, LookupError, OSError):
            raise HTTPException(409, "Check the latest session, availability, fund dates and price feed.") from None

    def evaluate(saved: dict):
        body = Request.model_validate(saved["inputs"])
        # Reselect the same archived session and revision, never a replacement feed.
        try:
            if freeze(body) != saved:
                raise IntegrityError
        except (LookupError, ValueError, OSError) as exc:
            raise IntegrityError from exc
        evidence = _evidence(saved)
        return {"status": "verified", "method": METHOD, **evidence,
                "alternatives": _compare(body, evidence["prices"])}

    book.register("portfolio", evaluate)

    @router.post("/portfolios/preview")
    def preview(payload: Annotated[object, Body()]):
        body = _validated(Request, payload)
        saved = prepare(body)
        return {"preview_digest": fingerprint(saved), **_evidence(saved)}

    @router.post("/portfolios", status_code=201)
    def submit(payload: Annotated[object, Body()]):
        body = _validated(Submission, payload)
        identity = str(body.submission_id)
        request = body.model_dump(mode="json")
        with book.guard(identity), market.read_operation():
            if prior := book.previous(identity, request):
                return prior
            saved = prepare(body)
            if fingerprint(saved) != body.preview_digest:
                raise HTTPException(409, "Review the changed portfolio again.")
            return book.record("portfolio", saved, decision_at=body.decision_at,
                               parent_id=saved["inputs"]["parent_id"], submission_id=identity, request=request)
