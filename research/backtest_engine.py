"""One-position, cash-only historical simulation. No order routing."""

from datetime import date, datetime, time
from decimal import Decimal as D, ROUND_HALF_UP, localcontext
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator, model_validator

from . import market
from .journal import utc
from .market_calendar import close, day, sessions
from .market_review import Strict, instant
from .studies import fingerprint

Text = Annotated[str, Field(pattern=r"\S", max_length=160)]
Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9.-]{0,47}$")]
Money = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,11})(\.[0-9]{1,2})?$")]
Points = Annotated[str, Field(pattern=r"^-?(0|[1-9][0-9]{0,5})(\.[0-9]{1,6})?$")]


def opening(session):
    return datetime.combine(day(session), time(9, 30), ZoneInfo("America/New_York"))


class Exit(Strict):
    kind: Literal["leave", "delist"]
    session: str
    recovery: Money | None
    known_at: str
    source: Text

    _known = field_validator("known_at")(lambda value: utc(instant(value)))


class Member(Strict):
    symbol: Symbol
    entered: str
    known_at: str
    source: Text
    exit: Exit | None

    _known = field_validator("known_at")(lambda value: utc(instant(value)))


class Signal(Strict):
    symbol: Symbol
    period: str
    available_at: str
    change_pp: Points
    source: Text

    _time = field_validator("available_at")(lambda value: utc(instant(value)))


class Dataset(Strict):
    feed_id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=100)
    start: str
    holdout: str
    end: str
    universe: Literal["dated", "fixed"]
    benchmark: Symbol
    members: list[Member] = Field(min_length=1, max_length=12)
    signals: list[Signal] = Field(max_length=500)

    @model_validator(mode="after")
    def unambiguous(self):
        dates = sessions(day(self.start), day(self.end))
        if (not self.start < self.holdout < self.end or len(dates) > 756
                or not {self.start, self.holdout, self.end} <= dates.keys()):
            raise ValueError("Choose three ordered sessions within 756 trading days.")
        symbols = {m.symbol for m in self.members}
        if len(symbols) != len(self.members) or self.benchmark in symbols:
            raise ValueError("Supply distinct members and a separate benchmark.")
        for member in self.members:
            if not close(day(member.entered)) or member.entered > self.end:
                raise ValueError("Entry must be a session by the end of the experiment.")
            departure = member.exit
            if self.universe == "fixed" and (member.entered != self.start or departure):
                raise ValueError("A fixed illustration starts together and has no exits.")
            if departure and (departure.session not in dates or departure.session <= member.entered
                              or instant(departure.known_at) >= opening(departure.session)
                              or (departure.kind == "delist") != (departure.recovery is not None)):
                raise ValueError("Specify an exit before its open and a recovery only for delistings.")
        observed = set()
        for signal in self.signals:
            identity = signal.symbol, signal.period, signal.available_at
            if (signal.symbol not in symbols or identity in observed
                    or date.fromisoformat(signal.period).isoformat() != signal.period
                    or signal.period > signal.available_at[:10]):
                raise ValueError("Check member, period and publication time for each observation.")
            observed.add(identity)
        return self


class Rule(Strict):
    name: Text
    version: int = Field(ge=1, le=9999)
    comparison: Literal["gte", "lte"]
    threshold_pp: Points
    ranking: Literal["highest", "lowest"]
    tie: Literal["symbol_asc"]
    allocation: Literal["one_winner"]
    funding: Literal["cash"]
    calendar: Literal["month_end", "week_end"]
    cutoff: Literal["close", "22_utc"]
    fill: Literal["next_open"]
    basis: Literal["as_traded"]
    cash: Money
    fee: Money
    slippage_bps: Money
    rounding: Literal["whole_down"]
    dividends: Literal["cash_effective"]
    splits: Literal["before_open"]
    delisting: Literal["cash_recovery"]
    exit: Literal["rotate_or_exit"]
    missing: Literal["exclude_signal_block_price"]
    final: Literal["mark_close"]

    @model_validator(mode="after")
    def funded(self):
        if D(self.cash) <= 0 or D(self.slippage_bps) >= 10000:
            raise ValueError("Use positive starting cash and slippage below 10,000 bp.")
        return self


def schedule(dataset, rule, interval):
    window = sessions(day(dataset.start), day(dataset.end))
    dates = [s for s in window if (s < dataset.holdout) == (interval == "training")]
    orders = []
    for session, fill in zip(dates, dates[1:]):
        a, b = day(session), day(fill)
        boundary = a.month != b.month if rule.calendar == "month_end" else a.isocalendar()[:2] != b.isocalendar()[:2]
        if boundary:
            cutoff = window[session]
            if rule.cutoff == "22_utc":
                cutoff = cutoff.replace(hour=22)
            orders.append(dict(session=session, cutoff=utc(cutoff), fill=fill))
    if not orders:
        raise ValueError("Include a rebalance and its next open in each interval.")
    return dates, orders


def disclosed_members(dataset, cutoff):
    training = cutoff.date().isoformat() < dataset.holdout
    return [m for m in dataset.members if instant(m.known_at) <= cutoff
            and (not training or m.entered < dataset.holdout)]


def select(dataset, rule, order):
    cutoff = instant(order["cutoff"])
    eligible = []
    excluded = []
    for member in disclosed_members(dataset, cutoff):
        symbol = member.symbol
        if member.exit and member.exit.session <= order["fill"] and instant(member.exit.known_at) <= cutoff:
            excluded.append(dict(symbol=symbol, reason="Known exit before fill"))
            continue
        if member.entered > order["session"]:
            excluded.append(dict(symbol=symbol, reason="Not yet a known constituent"))
            continue
        signal = max((s for s in dataset.signals if s.symbol == symbol and instant(s.available_at) <= cutoff),
                     key=lambda s: (s.period, instant(s.available_at)), default=None)
        if signal is None:
            excluded.append(dict(symbol=symbol, reason="No eligible observation"))
            continue
        change, threshold = D(signal.change_pp), D(rule.threshold_pp)
        if (change < threshold if rule.comparison == "gte" else change > threshold):
            excluded.append(dict(**signal.model_dump(), reason="Outside threshold"))
        else:
            eligible.append(signal.model_dump())
    direction = -1 if rule.ranking == "highest" else 1
    eligible.sort(key=lambda s: (direction * D(s["change_pp"]), s["symbol"]))
    return {**order, "eligible": eligible, "excluded": excluded,
            "winner": eligible[0]["symbol"] if eligible else None}


@market.read_operation()
def prices(root, dataset, dates, manifest, members):
    snapshots = {}
    for symbol in [dataset.benchmark, *(m.symbol for m in members)]:
        snap = market.pin(root, dataset.feed_id, symbol, dates[-1] + "T23:59:59.999999Z",
                          start=dates[0], end=dates[-1])
        if snap["manifest_sha256"] != manifest or snap["sessions"] != dates:
            raise ValueError("Market evidence changed.")
        # A window pin may carry revisions published after the session.
        # Recover the original opens and closes from that exact export.
        if any(b["revision"] != 1 for b in snap["bars"]):
            history = market.inspect(root, dataset.feed_id, symbol)
            if history["manifest_sha256"] != manifest:
                raise ValueError("Market evidence changed.")
            first = [b for b in history["bars"] if b["session"] in dates and b["revision"] == 1]
        else:
            first = snap["bars"]
        if (len(first) != len(dates) or any(b["available_at"][:10] != b["session"] for b in first)):
            raise ValueError("Missing same-session price publication.")
        if any(instant(a["available_at"]) >= opening(a["session"]) for a in snap["actions"]):
            raise ValueError("Corporate action not known before the effective open.")
        for value in [v for b in first for v in (b["open"], b["close"])] + [a["value"] for a in snap["actions"]]:
            if len(value) > 20 or len(value.partition(".")[2]) > 8:
                raise ValueError("Market amounts exceed supported precision.")
        snapshots[symbol] = {"pin": snap, "original": first}
    return snapshots


def usd(value):
    return format(value, ".2f")


def settle(value):
    return value.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def account(rule, dates, targets, snapshots, exits):
    cash = D(rule.cash)
    fee = D(rule.fee)
    ledger = []
    symbol = None
    shares = 0
    slip = D(rule.slippage_bps) / 10000
    bars = {s: {b["session"]: b for b in p["original"]} for s, p in snapshots.items()}
    actions = {(s, a["session"], a["type"]): a for s, p in snapshots.items() for a in p["pin"]["actions"]}

    def record(event, ticker, quantity, price, flow, cost=D(0), impact=D(0), source=None):
        nonlocal cash
        cash += flow
        if cash < 0 or cash > D("1e20") or shares > 2**53 - 1:
            raise ValueError("Insufficient cash or position exceeds simulation limits.")
        if event in ("buy", "sell") and quantity > source["volume"]:
            raise ValueError("Simulated fill exceeds the session's entire volume.")
        ledger.append(dict(session=session, event=event, symbol=ticker, price=str(price),
                           shares=quantity, position=shares, fee=usd(cost), slippage=str(impact),
                           net=usd(flow), cash=usd(cash), source=source))

    for session in dates:
        for kind in ("split", "dividend"):
            action = actions.get((symbol, session, kind))
            if not action:
                continue
            rate = D(action["value"])
            if kind == "split":
                adjusted = shares * rate
                if adjusted != int(adjusted):
                    raise ValueError("Fractional split entitlement is unsupported.")
                shares = int(adjusted)
                record(kind, symbol, shares, rate, D(0), source=action)
            else:
                record(kind, symbol, shares, rate, settle(rate * shares), source=action)
        target = targets.get(session, symbol)
        if target in exits and exits[target].session <= session:
            target = None
        if symbol == target:
            continue
        if symbol:
            quantity, shares = shares, 0
            departure = exits.get(symbol)
            if departure and departure.session == session and departure.kind == "delist":
                recovery = D(departure.recovery)
                record("delist", symbol, quantity, recovery, quantity * recovery, source=departure.model_dump())
            else:
                bar = bars[symbol][session]
                price = D(bar["open"])
                impact = price * slip * quantity
                record("sell", symbol, quantity, price, settle(price * quantity - impact) - fee,
                       fee, impact, bar)
            symbol = None
        if target:
            bar = bars[target][session]
            price = D(bar["open"])
            shares = int(max(D(0), cash - fee) // (price * (1 + slip)))
            if shares:
                symbol = target
                impact = price * slip * shares
                record("buy", symbol, shares, price, -settle(price * shares + impact) - fee,
                       fee, impact, bar)
            else:
                record("unfunded", target, 0, price, D(0), source=bar)
    final = bars[symbol][dates[-1]] if symbol else None
    mark = D(final["close"]) if final else D(0)
    return dict(ledger=ledger, cash=usd(cash), symbol=symbol, shares=shares, mark=str(mark),
                final_bar=final, value=usd(settle(cash + shares * mark)))


def simulate(root, dataset, rule, interval, manifest):
    dates, orders = schedule(dataset, rule, interval)
    # A member never disclosed to a decision must not affect price checks or pins.
    members = disclosed_members(dataset, instant(orders[-1]["cutoff"]))
    snapshots = prices(root, dataset, dates, manifest, members)
    with localcontext() as ctx:
        ctx.prec = 64
        decisions = [select(dataset, rule, order) for order in orders]
        exits = {m.symbol: m.exit for m in members if m.exit}
        strategy = account(rule, dates, {d["fill"]: d["winner"] for d in decisions}, snapshots, exits)
        benchmark = account(rule, dates, {orders[0]["fill"]: dataset.benchmark}, snapshots, {})
    return dict(decisions=decisions, strategy=strategy, benchmark=benchmark,
                market_digest=fingerprint(snapshots)), snapshots
