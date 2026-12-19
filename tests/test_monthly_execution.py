import json

import pytest

from research.monthly import execution


FIRST, SECOND, LAST, END = DAYS = ["2025-01-02", "2025-01-03", "2025-01-31", "2025-02-03"]


def snapshot():
    return dict(first=FIRST, end=END, days=DAYS, complete=True, members=[
        dict(id="A", price=10, sector="Tools", liquidity=2_000_000),
        dict(id="B", price=20, sector="Food", liquidity=2_000_000),
    ])


def quotes():
    return {d: {k: dict(open=p, close=p, volume=5000, auction_volume=500)
                for k, p in [("A", 10), ("B", 20)]} for d in DAYS}


def test_decision_trades_only_drift_and_does_not_bind_future_prices():
    state = execution.initial(200)
    state.update(shares={"A": 60, "B": 10}, prices={"A": 10, "B": 20})
    snap = snapshot()
    plan = execution.intent(state, snap, ["A", "B"])
    assert plan["equity"] == 1000
    assert [(o["id"], o["side"], o["quantity"], o["limit"]) for o in plan["orders"]] == [
        ("A", "sell", 10, None), ("B", "buy", 15, 20.2)]
    snap["bars"] = {FIRST: {"B": {"open": 999}}}
    assert execution.intent(state, snap, ["A", "B"]) == plan
    assert execution.initial()["cash"] == 100_000
    assert state["shares"] == {"A": 60, "B": 10}
    json.dumps(plan, allow_nan=False)


def test_control_reconciles_fills_to_ideal_auction_and_stops_before_exit():
    bars = quotes()
    bars[LAST]["A"]["close"] = 11
    bars[LAST]["B"]["close"] = 18
    del bars[END]
    account = execution.execute(execution.initial(1030), snapshot(), ["A", "B"], bars)
    assert account["complete"] and not account["issues"]
    assert account["state"]["shares"] == {"A": 51, "B": 25}
    assert account["state"]["cash"] == pytest.approx(17.495)
    assert account["state"]["prices"] == {"A": 11, "B": 18}
    assert account["daily"] == [
        dict(session=d, equity=pytest.approx(e))
        for d, e in [(FIRST, 1027.495), (SECOND, 1027.495), (LAST, 1028.495)]]
    assert account["equity"] == pytest.approx(1028.495)
    assert account["gross_return"] == pytest.approx(1 / 1030)
    assert account["net_return"] == pytest.approx(-1.505 / 1030)
    assert account["costs"] == pytest.approx(2.505)
    assert account["cost_drag_bps"] == pytest.approx(24.32038835)
    assert account["traded"] == pytest.approx(1010.505)
    assert account["turnover"] == pytest.approx(1010.505 / 1030)
    assert account["cash_weight"] == pytest.approx(17.495 / 1028.495)
    assert account["sectors"] == pytest.approx({"Tools": 561 / 1028.495, "Food": 450 / 1028.495})
    assert account["contributions"] == pytest.approx({"A": 49.745, "B": -51.25})
    assert account["unfilled"] == account["unresolved_weight"] == 0
    first = account["orders"][0]
    assert (first["session"], first["id"], first["side"], first["status"]) == (FIRST, "A", "buy", "filled")
    assert first["quantity"] == 51 and first["fee"] == 1
    assert first["price"] == pytest.approx(10.005)
    assert first["shortfall"] == pytest.approx(1.255)
    json.dumps(account, allow_nan=False)


def test_momentum_rotation_waits_for_partial_sale_and_retries_only_cash_once():
    state = execution.initial(42)
    state.update(shares={"A": 100}, prices={"A": 10})
    bars = quotes()
    bars[FIRST]["A"]["auction_volume"] = 50
    account = execution.execute(state, snapshot(), ["B"], bars, slippage_bps=0)
    assert account["state"]["cash"] >= 0
    assert [(o["session"], o["id"], o["quantity"], o["status"]) for o in account["orders"]] == [
        (FIRST, "A", 50, "partial"), (FIRST, "B", 2, "partial"), (SECOND, "B", 24, "partial")]
    assert account["state"]["shares"] == {"A": 50, "B": 26}
    assert account["state"]["cash"] == 19
    assert account["unfilled"] == 1020  # 50 A and 26 B, no double-counting deferral
    assert account["equity"] == 1039
    assert account["contributions"] == {"A": -1, "B": -2}
    assert state["shares"] == {"A": 100}


@pytest.mark.parametrize("bar,status", [
    (dict(auction_volume=0), "volume"),
    (dict(halted=True), "halted"),
    (dict(open=21), "limit"),
    (dict(open=None), "missing"),
    (dict(terminal="delist", recovery=0), "terminal"),
])
def test_failed_submission_cancels_two_but_only_terminal_cancels_deferred_fifty(bar, status):
    state = execution.initial(42)
    state.update(shares={"A": 100}, prices={"A": 10})
    bars = quotes()
    bars[FIRST]["A"]["auction_volume"] = 50
    bars[FIRST]["B"].update(bar)
    account = execution.execute(state, snapshot(), ["B"], bars, slippage_bps=0)
    sale, buy, *retries = account["orders"]
    assert (sale["id"], sale["quantity"]) == ("A", 50)
    assert (buy["status"], buy["requested"], buy["quantity"], buy["fee"]) == (status, 52, 0, 0)
    assert account["complete"] is (status != "missing")
    if status == "terminal":
        assert not retries and buy["deferred"] == 0
        assert account["unfilled"] == 1540
    else:
        assert buy["deferred"] == 50
        retry, = retries
        assert (retry["session"], retry["id"], retry["requested"], retry["quantity"]) == (SECOND, "B", 50, 26)
        assert account["unfilled"] == 1020
        assert account["state"]["cash"] == 20


@pytest.mark.parametrize("bar,quantity,status", [
    (dict(open=11), 0, "limit"),
    (dict(open=10.1), 0, "limit"),  # adverse execution would exceed the limit
    (dict(halted=True), 0, "halted"),
    (dict(auction_volume=0), 0, "volume"),
    (dict(auction_volume=2), 2, "partial"),
    (dict(auction_volume=None, volume=3), 3, "partial"),
    (dict(auction_volume=None), 5, "partial"),
])
def test_auction_restrictions_cancel_without_retry(bar, quantity, status):
    snap, bars = snapshot(), quotes()
    snap["members"][0]["liquidity"] = 55_000
    bars[FIRST]["A"].update(bar)
    account = execution.execute(execution.initial(500), snap, ["A"], bars)
    order, = account["orders"]
    assert order["quantity"] == quantity and order["status"] == status
    assert order["estimated"] is (bar.get("auction_volume", 500) is None)
    assert order["fee"] == (1 if quantity else 0)
    assert account["costs"] == pytest.approx(1 + quantity * .005 if quantity else 0)
    assert account["unfilled"] == 500 - quantity * 10
    assert account["complete"]


@pytest.mark.parametrize("delay", [0, 1])
def test_entry_split_can_make_a_whole_share_before_rounding_even_with_delay(delay):
    snap, bars = snapshot(), quotes()
    snap["members"][0]["price"] = 300
    bars[FIRST]["A"].update(split=2, open=150, close=80)
    bars[SECOND]["A"].update(open=70, close=70)
    state = execution.initial(200)
    assert execution.intent(state, snap, ["A"]) == dict(equity=200, orders=[])
    account = execution.execute(state, snap, ["A"], bars, delay=delay, slippage_bps=0)
    order, = account["orders"]
    assert (order["session"], order["requested"], order["quantity"]) == (DAYS[delay], 1, 1)
    assert (order["reference"], order["limit"], order["ideal"]) == (150, 151.5, 150)
    assert account["state"]["cash"] == (129 if delay else 49)


def test_dividend_adjusts_target_and_cap_before_rounding_but_not_from_the_open():
    snap, bars = snapshot(), quotes()
    snap["liquidity_by_id"] = {"A": 99_000}
    bars[FIRST]["A"].update(dividend=1, open=8, close=9)
    state = execution.initial(109)
    account = execution.execute(state, snap, ["A"], bars, slippage_bps=0)
    order, = account["orders"]
    assert (order["reference"], order["requested"], order["quantity"]) == (9, 12, 11)
    assert account["unfilled"] == 9 and account["state"]["cash"] == 20


def test_overnight_actions_create_drift_against_adjusted_holdings():
    state = execution.initial(5)
    state.update(shares={"A": 10}, prices={"A": 10})
    bars = quotes()
    bars[FIRST]["A"].update(split=2, dividend=.5, open=4.5, close=4.5)
    account = execution.execute(state, snapshot(), ["A"], bars, slippage_bps=0)
    order, = account["orders"]
    assert (order["side"], order["requested"], order["quantity"]) == ("buy", 3, 3)
    assert account["state"]["shares"] == {"A": 23}
    assert account["state"]["cash"] == .5


def test_delayed_buy_adjusts_frozen_units_and_ideal_open_not_funding_from_dividend():
    bars = quotes()
    bars[FIRST]["A"].update(open=9, close=16)
    bars[SECOND]["A"].update(split=2, dividend=.25, open=4.5, close=4.5)
    bars[LAST]["A"]["close"] = 5
    snap = snapshot()
    snap["members"][0]["liquidity"] = 100_000
    account = execution.execute(execution.initial(200), snap, ["A"], bars, delay=1, slippage_bps=0)
    order, = account["orders"]
    assert (order["session"], order["quantity"], order["price"]) == (SECOND, 20, 4.5)
    assert order["limit"] == pytest.approx(4.75 * 1.01)
    assert order["ideal"] == 4.25
    assert order["shortfall"] == 6  # 20 x .25 delay and $1 fee
    assert account["costs"] == 1
    assert account["daily"][0]["equity"] == 200
    assert account["state"]["cash"] == 109
    assert account["equity"] == 209


def test_missing_roster_holds_drifted_shares_and_books_split_and_dividend_once():
    snap, bars = snapshot(), quotes()
    state = execution.initial(5)
    state.update(shares={"A": 10}, prices={"A": 10}, liquidity={"A": 100_000}, sectors={"A": "Tools"})
    snap.update(complete=False, members=[])
    bars[FIRST]["A"].update(split=2, dividend=.5)
    for d in DAYS:
        bars[d]["A"]["close"] = 4.5
    bars[END]["A"]["dividend"] = 99
    account = execution.execute(state, snap, None, bars)
    assert not account["complete"] and account["issues"]
    assert not account["orders"] and not account["costs"]
    assert account["state"]["shares"] == {"A": 20}
    assert account["state"]["cash"] == 15
    assert account["contributions"] == {"A": 0}
    assert [x["equity"] for x in account["daily"]] == [105, 105, 105]
    assert account["state"]["liquidity"] == {"A": 100_000}
    assert account["state"]["sectors"] == {"A": "Tools"}


@pytest.mark.parametrize("payout,bound,cash,held", [
    (6, None, 125, {}), (0, None, 5, {}),
    (None, None, 5, {"A": 20}), (None, 0, 5, {}), (None, .5, 55, {}),
])
def test_exit_pays_once_or_keeps_a_frozen_claim_distinct_from_bounds(payout, bound, cash, held):
    state = execution.initial(5)
    state.update(shares={"A": 10}, prices={"A": 10})
    bars = quotes()
    bars[SECOND]["A"] = dict(split=2, terminal="merger", recovery=payout)
    del bars[LAST]["A"]
    account = execution.execute(state, snapshot(), ["A"], bars, recovery=bound)
    assert account["state"]["cash"] == cash
    assert account["state"]["shares"] == held
    assert account["complete"] is (payout is not None)
    assert account["unknown_recovery"] is (payout is None)
    assert account["unresolved_weight"] == pytest.approx(100 / 105 if payout is None else 0)
    assert account["equity"] == (105 if held else cash)
    assert account["contributions"]["A"] == account["equity"] - 105
    assert not account["orders"] and account["costs"] == 0
    if held:
        assert "A" in account["state"]["unresolved"]
        assert not execution.intent(account["state"], snapshot(), [])["orders"]
        carried = execution.execute(account["state"], snapshot(), [], quotes())
        assert carried["unknown_recovery"] is True


@pytest.mark.parametrize("volume,remaining", [(100, 0), (7, 3), (0, 10)])
def test_exit_uses_only_next_open_and_discloses_unsold_exposure(volume, remaining):
    state = execution.initial(5)
    state.update(shares={"A": 10}, prices={"A": 10})
    bars = quotes()
    bars[END]["A"] = dict(open=12, auction_volume=volume, dividend=.5)
    account = execution.execute(state, snapshot(), ["A"], bars, liquidate=True)
    sold = 10 - remaining
    order, = account["orders"]
    assert (order["session"], order["quantity"], order["side"]) == (END, sold, "sell")
    assert account["daily"][-1]["session"] == END
    assert account["complete"] is (remaining == 0)
    assert account["state"]["shares"].get("A", 0) == remaining
    assert account["unresolved_weight"] == pytest.approx(remaining * 12 / 105)
    assert account["equity"] == pytest.approx(130 - (1 + sold * .006 if sold else 0))
    assert account["gross_return"] == pytest.approx(25 / 105)


def test_exit_split_converts_fractional_holdings_and_cap_before_rounding():
    state = execution.initial(5)
    state.update(shares={"A": 5}, prices={"A": 10})
    snap, bars = snapshot(), quotes()
    bars[LAST]["A"].update(split=.5, close=20)
    snap["exit_liquidity"] = {"A": 50_000}
    bars[END]["A"] = dict(split=2, open=11, auction_volume=100)
    account = execution.execute(state, snap, ["A"], bars, liquidate=True, slippage_bps=0)
    sale, = account["orders"]
    assert (sale["session"], sale["reference"], sale["quantity"]) == (END, 10, 5)
    assert account["complete"] and account["state"]["shares"] == {}
    assert account["state"]["cash"] == 59


@pytest.mark.parametrize("event,status", [
    ({}, "missing"), ({"halted": True}, "halted"),
    ({"terminal": "delist", "recovery": 3}, "terminal"),
])
def test_unavailable_auction_never_becomes_a_fill(event, status):
    bars = quotes()
    bars[FIRST] = {"A": event} if event else {}
    account = execution.execute(execution.initial(105), snapshot(), ["A"], bars)
    order, = account["orders"]
    assert order["status"] == status
    assert order["quantity"] == order["fee"] == 0 and order["price"] is None
    assert account["complete"] is (status != "missing")
    assert account["equity"] == 105


def test_missing_mark_does_not_erase_a_position_or_use_a_later_price():
    bars = quotes()
    del bars[SECOND]
    bars[LAST]["A"]["close"] = 13
    account = execution.execute(execution.initial(105), snapshot(), ["A"], bars, fee=0, slippage_bps=0)
    assert not account["complete"]
    assert any("A" in issue and SECOND in issue for issue in account["issues"])
    assert [d["equity"] for d in account["daily"]] == [105, 105, 135]
    assert account["state"]["shares"] == {"A": 10}
    assert account["unresolved_weight"] == pytest.approx(100 / 105)


def test_terminal_payout_replaces_exit_order_without_requiring_quotes():
    bars = quotes()
    bars[END] = {"A": dict(terminal="bankruptcy", recovery=0)}
    account = execution.execute(execution.initial(105), snapshot(), ["A"], bars, liquidate=True,
                                fee=0, slippage_bps=0)
    assert account["complete"] and account["equity"] == 5
    assert account["state"]["shares"] == {}
    assert account["costs"] == account["unfilled"] == 0


def test_delayed_sell_cannot_resurrect_a_paid_out_position_or_go_short():
    state = execution.initial(0)
    state.update(shares={"A": 10}, prices={"A": 10})
    bars = quotes()
    bars[FIRST]["A"] = dict(terminal="merger", recovery=12)
    account = execution.execute(state, snapshot(), [], bars, delay=1)
    assert account["state"]["shares"] == {}
    assert account["state"]["cash"] == 120
    assert not account["orders"]


def test_zero_cash_deferral_does_not_require_an_unsubmitted_auction_quote():
    state = execution.initial(0)
    state.update(shares={"A": 10}, prices={"A": 10})
    bars = quotes()
    del bars[FIRST]["B"]
    account = execution.execute(state, snapshot(), ["B"], bars, slippage_bps=0)
    assert account["complete"]
    assert [(o["session"], o["quantity"], o["status"]) for o in account["orders"]] == [
        (FIRST, 10, "filled"), (FIRST, 0, "deferred"), (SECOND, 4, "partial")]
    assert account["state"]["cash"] == 18
    assert account["orders"][-1]["shortfall"] is None


def test_sale_smaller_than_its_fee_cannot_overdraw_cash():
    state = execution.initial(0)
    state.update(shares={"A": 1}, prices={"A": 10})
    bars = quotes()
    bars[FIRST]["A"]["open"] = .5
    account = execution.execute(state, snapshot(), [], bars)
    assert account["orders"][0]["status"] == "rejected"
    assert account["state"]["cash"] == account["costs"] == 0
    assert account["state"]["shares"] == {"A": 1}


def test_buy_cash_is_shared_pro_rata_after_reserving_all_fill_fees():
    # $402.50 after reserving two fees cannot cover both orders at their $404 maximum.
    # Split between equal budgets: 19 A, 9 B. The second auction can fund one of each.
    account = execution.execute(execution.initial(404.5), snapshot(), ["A", "B"], quotes(), slippage_bps=0)
    assert [(o["id"], o["quantity"], o["deferred"]) for o in account["orders"]] == [
        ("A", 19, 1), ("B", 9, 1), ("A", 1, 0), ("B", 1, 0)]
    assert account["fees"] == 4 and account["slippage"] == 0
    assert account["state"]["cash"] == .5 and account["equity"] == 400.5
    assert account["shortfall"] == 4
    assert account["gross_return"] == 0


def test_zero_payout_can_wipe_out_the_account_without_inventing_weights():
    state = execution.initial(0)
    state.update(shares={"A": 10}, prices={"A": 10})
    bars = quotes()
    bars[FIRST]["A"] = dict(terminal="bankruptcy", recovery=0)
    account = execution.execute(state, snapshot(), ["A"], bars)
    assert account["equity"] == 0 and account["net_return"] == -1
    assert account["cash_weight"] is None
    after = execution.execute(account["state"], snapshot(), ["B"], quotes())
    assert not after["complete"] and after["net_return"] is None
    assert after["cost_drag_bps"] is None
    json.dumps([account, after], allow_nan=False)


@pytest.mark.parametrize("terms", [
    dict(fee=-1), dict(fee=float("nan")), dict(slippage_bps=10_000),
    dict(delay=-1), dict(delay=3), dict(recovery=1.1),
])
def test_invalid_execution_terms_cannot_create_cash_or_skip_a_month(terms):
    with pytest.raises(ValueError):
        execution.execute(execution.initial(), snapshot(), ["A"], quotes(), **terms)


def test_reject_duplicated_targets_and_negative_cash():
    with pytest.raises(ValueError):
        execution.initial(-1)
    with pytest.raises(ValueError):
        execution.intent(execution.initial(), snapshot(), ["A", "A"])


def test_json_carry_crosses_the_shared_auction_once_and_preserves_a_departing_name():
    bars = quotes()
    bars[LAST]["A"]["close"] = 12
    bars[END]["A"].update(open=5, close=5, split=2, dividend=1)
    first = execution.execute(execution.initial(105), snapshot(), ["A"], bars, fee=0, slippage_bps=0)
    state = json.loads(json.dumps(first["state"]))
    assert state["shares"] == {"A": 10} and first["equity"] == 125
    next_snap = dict(snapshot(), first=END, days=[END, "2025-03-03"], end="2025-03-03",
                     members=snapshot()["members"][1:])
    plan = execution.intent(state, next_snap, [])
    assert plan["orders"][0]["reference"] == 12
    second = execution.execute(state, next_snap, [], bars, slippage_bps=0)
    assert second["orders"][0]["quantity"] == 20
    assert second["state"]["cash"] == 124 and second["net_return"] == pytest.approx(-1 / 125)
    assert second["actions"] == [dict(session=END, id="A", split=2, dividend=20,
                                      terminal=None, proceeds=None)]


def test_departure_uses_current_liquidity_for_registration_sale_and_carry():
    state = execution.initial(5)
    state.update(shares={"A": 10}, prices={"A": 10}, liquidity={"A": 2_000_000}, sectors={"A": "Tools"})
    snap = dict(snapshot(), members=snapshot()["members"][1:], liquidity_by_id={"A": 25_000})
    assert execution.intent(state, snap, [])["orders"][0]["quantity"] == 2
    account = execution.execute(state, snap, [], quotes())
    assert account["complete"] and account["orders"][0]["quantity"] == 2
    assert account["state"]["shares"] == {"A": 8}
    assert account["state"]["liquidity"] == {"A": 25_000}
    assert state["liquidity"] == {"A": 2_000_000}


def test_final_sale_uses_fallen_exit_liquidity_without_changing_entry_intent():
    state = execution.initial(105)
    snap = dict(snapshot(), liquidity_by_id={"A": 2_000_000})
    plan = execution.intent(state, snap, ["A"])
    snap["exit_liquidity"] = {"A": 35_000}
    assert execution.intent(state, snap, ["A"]) == plan
    account = execution.execute(state, snap, ["A"], quotes(), liquidate=True)
    assert [(o["session"], o["quantity"]) for o in account["orders"]] == [(FIRST, 10), (END, 3)]
    assert not account["complete"] and account["state"]["shares"] == {"A": 7}
    assert account["state"]["liquidity"] == {"A": 35_000}
    assert account["unresolved_weight"] == pytest.approx(70 / 105)


@pytest.mark.parametrize("liquidate", [False, True])
def test_missing_current_liquidity_blocks_sale_but_not_known_delisting(liquidate):
    state = execution.initial(5)
    state.update(shares={"A": 10}, prices={"A": 10}, liquidity={"A": 2_000_000}, sectors={"A": "Tools"})
    snap, bars = snapshot(), quotes()
    if liquidate:
        snap["exit_liquidity"] = {}
    else:
        snap.update(members=snap["members"][1:], liquidity_by_id={})
    targets = ["A"] if liquidate else []
    blocked = execution.execute(state, snap, targets, bars, liquidate=liquidate)
    assert not blocked["complete"] and any("liquidity" in issue for issue in blocked["issues"])
    assert blocked["unknown_recovery"] is False
    assert blocked["state"]["shares"] == {"A": 10}
    assert not blocked["state"]["liquidity"].get("A")
    assert blocked["traded"] == blocked["costs"] == 0
    assert blocked["unfilled"] == 100

    bars[END if liquidate else FIRST]["A"] = dict(terminal="delist", recovery=7)
    paid = execution.execute(state, snap, targets, bars, liquidate=liquidate)
    assert paid["complete"] and paid["state"]["cash"] == 75
    assert not paid["orders"] and not paid["state"]["shares"]
