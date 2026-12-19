"""Monthly shared-cash paper account. No external execution or data access."""

from collections import defaultdict
from math import floor, fsum, isclose, isfinite


def initial(cash: float = 100_000) -> dict:
    if not isfinite(cash) or cash < 0:
        raise ValueError("Expected finite nonnegative cash")
    return dict(cash=cash, shares={}, prices={}, liquidity={}, sectors={})


def _liquidity(state, snapshot):
    if "liquidity_by_id" in snapshot:
        return snapshot["liquidity_by_id"]
    return state["liquidity"] | {m["id"]: m["liquidity"] for m in snapshot["members"]}


def _order(k, delta, price, liquidity):
    cap = floor(liquidity.get(k, 0) / 1000 / price)
    return dict(id=k, side="buy" if delta > 0 else "sell", requested=abs(delta),
                reference=price, quantity=min(floor(abs(delta)), cap),
                limit=1.01 * price if delta > 0 else None)


def intent(state: dict, snapshot: dict, targets: list[str] | None) -> dict:
    """Freeze desired differences before auction-specific cash and fill constraints."""
    shares = state["shares"]
    members = {m["id"]: m for m in snapshot["members"]}
    prices = {k: m["price"] for k, m in members.items()} | state["prices"]
    equity = state["cash"] + fsum(q * prices[k] for k, q in shares.items())
    orders = []
    if targets is not None and snapshot.get("complete", True) and not state.get("unresolved"):
        liquidity = _liquidity(state, snapshot)
        selected = set(targets)
        if len(selected) != len(targets) or not selected <= members.keys():
            raise ValueError("Targets must be distinct snapshot members")
        for k in [*sorted(shares.keys() - selected), *targets]:
            price = prices[k]
            goal = floor(equity / len(targets) / price) if k in selected else 0
            delta = goal - shares.get(k, 0)
            if delta:
                orders.append(_order(k, delta, price, liquidity))
    return dict(equity=equity, orders=orders)


def _adjust(order, bar):
    if bar.get("terminal"):
        order["terminal"] = bar["terminal"]
    split, dividend = bar.get("split", 1), bar.get("dividend", 0)
    if split != 1 or dividend:
        order["quantity"] = floor(order["quantity"] * split)
        order["requested"] = floor(order["requested"] * split)
        order["reference"] = max(0, order["reference"] / split - dividend)
        if order["side"] == "buy":
            order["limit"] = order["reference"] * 1.01
        if order.get("ideal") is not None:
            order["ideal"] = order["ideal"] / split - dividend
    order.setdefault("ideal", bar.get("open"))


def _auction(pending, day, tape, cash, fee, slippage, retry):
    buys = [o for o in pending if o["side"] == "buy" and o["quantity"]]
    required = fsum(o["quantity"] * o["limit"] for o in buys)
    available = max(0, cash - fee * len(buys))
    scale = min(1, available / required) if required else 1
    for order in pending:
        k, size = order["id"], order["quantity"]
        buy = order["side"] == "buy"
        submitted = floor(size * scale) if buy else size
        deferred = size - submitted if retry else 0
        bar = tape.get(k, {})
        estimated = bar.get("auction_volume") is None
        volume = bar.get("volume") if estimated else bar["auction_volume"]
        q = min(submitted, floor(volume or 0))
        opening = bar.get("open")
        price = (opening or 0) * (1 + slippage if buy else 1 - slippage)
        if order.get("terminal"):
            q, deferred, status = 0, 0, "terminal"
        elif not submitted:
            status = "deferred" if deferred else "rejected"
        elif bar.get("halted"):
            q, deferred, status = 0, 0, "halted"
        elif not opening or volume is None:
            q, deferred, status = 0, 0, "missing"
        elif buy and price > order["limit"]:
            q, deferred, status = 0, 0, "limit"
        elif not q:
            q, deferred, status = 0, 0, "volume"
        elif not buy and q * price < fee:
            q, status = 0, "rejected"
        else:
            status = "filled" if q == order["requested"] else "partial"
        paid = fee if q else 0
        cost = q * abs(price - opening) + paid if q else 0
        shortfall = None
        if q and order["ideal"] is not None:
            shortfall = cost + (opening - order["ideal"]) * (q if buy else -q)
        yield dict(order, session=day, estimated=estimated, quantity=q, deferred=deferred,
                   price=price if q else None, fee=paid, status=status, opening=opening,
                   cost=cost, shortfall=shortfall)


def execute(state: dict, snapshot: dict, targets: list[str] | None, bars: dict, *,
            fee: float = 1., slippage_bps: float = 5., delay: int = 0,
            liquidate: bool = False, recovery: float | None = None) -> dict:
    days = snapshot["days"]
    if (not isfinite(fee) or fee < 0 or not 0 <= slippage_bps < 10_000
            or type(delay) is not int or not 0 <= delay < len(days) - 1
            or recovery is not None and not 0 <= recovery <= 1):
        raise ValueError("Invalid execution assumptions")
    plan = intent(state, snapshot, targets)
    start = plan["equity"]
    cash = state["cash"]
    shares = state["shares"].copy()
    prices = state["prices"].copy()
    liquidity = _liquidity(state, snapshot)
    sectors = state["sectors"].copy()
    for m in snapshot["members"]:
        k = m["id"]
        prices.setdefault(k, m["price"])
        sectors[k] = m["sector"]
    pnl = defaultdict(float, {k: -q * prices[k] for k, q in shares.items()})
    orders, daily, actions = [], [], []
    issues = [] if snapshot.get("complete", True) and targets is not None else ["Missing roster or targets"]
    if not start:
        issues.append("No starting equity")
    unresolved = set(state.get("unresolved", []))
    unknown_recovery = bool(unresolved)
    exposure = {k: shares[k] * prices[k] for k in unresolved}
    if unresolved:
        issues.append("Unresolved prior payout")
    pending = plan["orders"]
    for i, day in enumerate(days if liquidate else days[:-1]):
        exit_open = day == snapshot["end"]
        tape = bars.get(day, {})
        if exit_open:
            liquidity = snapshot.get("exit_liquidity", liquidity)
            pending = [_order(k, -shares[k], prices[k], liquidity)
                       for k in sorted(shares.keys() - unresolved)]
        for k in list(shares):
            if k in unresolved:
                continue
            bar = tape.get(k, {})
            split, dividend = bar.get("split", 1), bar.get("dividend", 0)
            if split == 1 and not dividend and not bar.get("terminal"):
                continue
            shares[k] *= split
            prices[k] = max(0, prices[k] / split - dividend)
            distribution = shares[k] * dividend
            event = dict(session=day, id=k, split=split, dividend=distribution,
                         terminal=bar.get("terminal"), proceeds=None)
            actions.append(event)
            cash += distribution
            pnl[k] += distribution
            if bar.get("terminal"):
                payout = bar.get("recovery")
                if payout is None:
                    unknown_recovery = True
                    exposure[k] = shares[k] * prices[k]
                    issues.append(f"{day} {k}: unknown recovery")
                    if recovery is None:
                        unresolved.add(k)
                        continue
                    event["assumed_recovery"] = recovery
                    payout = prices[k] * recovery
                proceeds = shares.pop(k) * payout
                event["proceeds"] = proceeds
                cash += proceeds
                pnl[k] += proceeds
        for order in pending:
            _adjust(order, tape.get(order["id"], {}))
        if i >= delay and pending:
            retry = i == delay and i + 2 < len(days)
            attempts = _auction(pending, day, tape, cash, fee, slippage_bps / 10_000, retry)
            pending = []
            for fill in attempts:
                if fill["status"] == "terminal" and fill["side"] == "sell":
                    continue
                orders.append(fill)
                if fill["id"] not in liquidity:
                    issues.append(f"{day} {fill['id']}: missing liquidity")
                if fill["status"] == "missing":
                    issues.append(f"{day} {fill['id']}: missing auction")
                if fill["deferred"]:
                    pending.append(dict(fill, quantity=fill["deferred"], requested=fill["deferred"]))
                k, q = fill["id"], fill["quantity"]
                if not q:
                    continue
                change = q if fill["side"] == "buy" else -q
                cash -= change * fill["price"] + fill["fee"]
                # Rebuild P&L at observed opens, independently of cash at fill prices.
                pnl[k] -= change * fill["opening"] + fill["cost"]
                shares[k] = shares.get(k, 0) + change
                if shares[k] < 0:
                    raise ArithmeticError("Short position")
                if not shares[k]:
                    del shares[k]
            if cash < -1e-8:
                raise ArithmeticError("Unfunded auction")
            cash = max(cash, 0)
        for k in sorted(shares.keys() - unresolved):
            mark = tape.get(k, {}).get("open" if exit_open else "close")
            if mark:
                prices[k] = mark
            else:
                exposure.setdefault(k, shares[k] * prices[k])
                issues.append(f"{day} {k}: missing mark")
            if exit_open:
                exposure[k] = shares[k] * prices[k]
                issues.append(f"{day} {k}: incomplete liquidation")
        equity = cash + fsum(q * prices[k] for k, q in shares.items())
        daily.append(dict(session=day, equity=equity))

    weights = defaultdict(float)
    for k, q in shares.items():
        value = q * prices[k]
        pnl[k] += value
        if equity:
            weights[sectors[k]] += value / equity
    if not isclose(start + fsum(pnl.values()), equity, abs_tol=1e-7):
        raise ArithmeticError("Monthly ledger does not reconcile")
    carried = dict(cash=cash, shares=shares, unresolved=sorted(unresolved),
                   liquidity={k: liquidity[k] for k in shares if k in liquidity})
    for name, data in (("prices", prices), ("sectors", sectors)):
        carried[name] = {k: data[k] for k in shares}
    costs = fsum(o["cost"] for o in orders)
    fees = fsum(o["fee"] for o in orders)
    fills = [o for o in orders if o["quantity"]]
    traded = fsum(o["quantity"] * o["price"] for o in fills)
    shortfall = None if any(o["ideal"] is None for o in fills) else fsum(o["shortfall"] for o in fills)
    unfilled = fsum((o["requested"] - o["quantity"] - o["deferred"]) * o["reference"]
                    for o in orders)
    gross = (equity - start + costs) / start if start else None
    net = (equity - start) / start if start else None
    return dict(state=carried, orders=orders, actions=actions, daily=daily, complete=not issues, issues=issues,
                unknown_recovery=unknown_recovery,
                unresolved_weight=fsum(exposure.values()) / start if start else 0,
                gross_return=gross, net_return=net, costs=costs, traded=traded,
                cost_drag_bps=(gross - net) * 10_000 if start else None,
                fees=fees, slippage=costs - fees, shortfall=shortfall,
                unfilled=unfilled, turnover=traded / start if start else None,
                cash_weight=cash / equity if equity else None,
                sectors=dict(weights), contributions=dict(pnl), equity=equity)
