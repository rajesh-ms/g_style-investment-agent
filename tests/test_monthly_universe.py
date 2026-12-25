from datetime import date

import pytest

from research.market_calendar import sessions
from research.monthly.universe import Market, window
from research.studies import fingerprint


CUT = "2024-12-31"
FIRST = "2025-01-02"
END = "2025-02-03"


def dataset(**overrides):
    return dict(version=1, mode="fictional", name="Practice", reviewed=True, use=True,
                retain=True, inactive_covered=True, source="Synthetic", locator="fixture",
                release="v1", listings=[], bars=[]) | overrides


def signed(**row):
    row.pop("digest", None)
    return row | {"digest": fingerprint(row)}


def bar(session, security="A", **changes):
    stamp = session + "T21:00:00Z"
    return signed(**(dict(id=security, session=session, available_at=stamp, retrieved_at=stamp,
                          revision=1, open=10, close=10, volume=100) | changes))


def revised(row, stamp, **changes):
    return signed(**(row | dict(revision=row["revision"] + 1, supersedes=row["digest"],
                                available_at=stamp, retrieved_at=stamp) | changes))


def listing(security="A", session="2023-12-29", **changes):
    stamp = session + "T21:00:00Z"
    return signed(**(dict(id=security, issuer=security, symbol=security, sector="Gadgets",
                          session=session, available_at=stamp, retrieved_at=stamp,
                          revision=1, listed=True, common=True, us_exchange=True) | changes))


def test_window_uses_last_session_and_includes_both_opens():
    period = window(CUT)
    assert period["cut"] == CUT
    assert period["cutoff"] == "2024-12-31T23:00:00Z"
    assert period["first"] == period["days"][0] == "2025-01-02"
    assert period["end"] == period["days"][-1] == "2025-02-03"
    assert "2025-01-09" not in period["days"]
    assert len(period["days"]) == 21
    assert window("2024-11-29")["cutoff"] == "2024-11-29T23:00:00Z"
    assert window("2024-06-28")["cutoff"] == "2024-06-28T22:00:00Z"
    assert window("2027-12-31")["first"] == "2028-01-03"
    for invalid in ("2024-12-30", "2024-11-30", "2028-12-29"):
        with pytest.raises(ValueError):
            window(invalid)


def test_bars_bound_both_dates_and_apply_corrections_only_after_receipt():
    original = bar(FIRST)
    amended = revised(original, "2025-01-03T22:00:00Z", close=12,
                      retrieved_at="2025-01-09T16:15:00+00:00")
    market = Market(dataset(bars=[amended, bar(END), original, bar(CUT)]))
    assert market.bars(FIRST, END, "2025-01-09T16:14:59Z")[FIRST]["A"] == original
    assert market.bars(FIRST, END, "2025-01-09T16:15:00Z")[FIRST]["A"] == amended
    marks = market.bars(FIRST, END)
    assert CUT not in marks and marks[END]["A"] == bar(END)
    marks[FIRST]["A"]["close"] = 0
    assert market.bars(FIRST, FIRST)[FIRST]["A"]["close"] == 12


@pytest.mark.parametrize("mode", ["as_of", "fictional", "reconstruction"])
def test_execution_bars_freeze_each_session_at_1800_new_york(mode):
    snap = window("2025-02-28")
    original = bar("2025-03-03")
    known = revised(original, "2025-03-03T23:00:00+00:00", close=12)
    late = revised(known, "2025-03-04T21:00:00Z", close=99)
    summer = bar("2025-03-10")
    correction = revised(summer, "2025-03-10T22:00:01Z", split=4)
    delayed = bar("2025-03-10", "B", retrieved_at="2025-03-10T22:00:01Z")
    unpublished = bar("2025-03-10", "C", available_at="2025-03-10T22:00:01Z",
                      retrieved_at="2025-03-11T01:00:00Z")
    exit_bar = bar("2025-04-01", retrieved_at="2025-04-01T22:00:00Z")
    market = Market(dataset(mode=mode, bars=[original, known, late, summer, correction, delayed,
                                             unpublished, exit_bar, bar("2025-04-02")]))
    marks = market.execution_bars(snap)
    assert list(marks) == snap["days"]
    assert marks["2025-03-03"] == {"A": known}
    assert marks["2025-03-04"] == {}
    assert marks["2025-03-10"] == ({"A": summer, "B": delayed} if mode == "reconstruction"
                                   else {"A": summer})
    assert marks["2025-04-01"] == {"A": exit_bar}
    marks["2025-03-03"]["A"]["close"] = 0
    assert market.execution_bars(snap)["2025-03-03"]["A"]["close"] == 12


@pytest.mark.parametrize("invalid", [
    dict(version=True), dict(mode="live"), dict(reviewed=1), dict(use=False),
    dict(retain=False), dict(inactive_covered=1), dict(locator=" "), dict(source=None),
    dict(bars=[bar("2025-01-09")]), dict(bars=[bar("2029-01-03")]),
    dict(bars=[bar("2024-11-29", available_at="2024-11-29T17:59:59Z")]),
    dict(bars=[bar(CUT, retrieved_at="2024-12-31T20:59:59Z")]),
    dict(bars=[bar(CUT, retrieved_at="2024-12-31T23:00:00")]),
    dict(bars=[bar(CUT) | {"volume": 1}]), dict(bars=[bar(CUT), bar(CUT)]),
    dict(bars=[bar(CUT, revision=2)]), dict(bars=[bar(CUT, supersedes="invented")]),
    dict(bars=[bar(CUT), bar(CUT, revision=2, supersedes="invented")]),
    dict(bars=[bar(CUT), revised(bar(CUT), "2025-01-02T22:00:00Z", revision=3)]),
    dict(bars=[bar(CUT, split=0)]), dict(bars=[bar(CUT, open=False)]),
    dict(bars=[bar(CUT, auction_volume=-1)]), dict(bars=[bar(CUT, dividend=-1)]),
    dict(bars=[bar(CUT, volume=1, auction_volume=500)]),
    dict(bars=[bar(CUT, terminal="spinoff")]), dict(bars=[bar(CUT, recovery=5)]),
    dict(bars=[bar(CUT, adjusted_close=12)]), dict(bars=[bar(CUT, halted=1)]),
    dict(bars=[bar(CUT, "INDEX", dividend=1)]), dict(bars=[bar(CUT, "INDEX", split=2)]),
    dict(bars=[bar(CUT, "INDEX", terminal="merger")]),
    dict(bars=[bar(CUT, halted=True, available_at="2024-12-31T16:00:00Z")]),
    dict(listings=[listing(issuer="")]), dict(listings=[listing(market_cap=-1)]),
    dict(listings=[listing(listed="no")]), dict(listings=[listing("INDEX")]),
])
def test_reject_unsupported_or_unverified_evidence(invalid):
    with pytest.raises(ValueError):
        Market(dataset(**invalid))


HISTORY = list(sessions(date(2023, 12, 29), date(2024, 12, 31)))


def history(security="A", **values):
    return [bar(s, security, **values) for s in HISTORY]


def test_exit_liquidity_uses_last_60_sessions_and_only_visible_evidence():
    late = "2024-12-31T23:00:01Z"
    links = [listing("A", common=False), listing("B"), listing("C", FIRST),
             listing("D", retrieved_at=late), listing("E"), listing("F")]
    rows = [bar(s, close=4, volume=i) for i, s in enumerate(HISTORY[-61:])]
    known = revised(rows[30], "2024-12-31T23:00:00+00:00", volume=90)
    rows.extend([known, revised(known, late, volume=1), bar(FIRST)])
    rows.extend(bar(s, k) for s in HISTORY[-60:] for k in ("C", "D", "INDEX", "NO_LINK"))
    rows.extend(bar(s, k) for s in HISTORY[-59:] for k in ("B", "E", "F"))
    rows.extend([bar(HISTORY[-60], "E", retrieved_at=late), bar(HISTORY[-60], "F", halted=True)])
    market = Market(dataset(mode="as_of", listings=links, bars=rows))
    # Volumes 1..60, with 30 replaced by 90: the middle pair is 31 and 32.
    assert market.liquidity(CUT) == {"A": 126.0}
    with pytest.raises(ValueError):
        market.liquidity("2024-12-30")


def test_liquidity_needs_only_60_supported_sessions():
    # The calendar starts in 2000, so looking back any further than needed would fail.
    dates = sessions(date(2000, 1, 3), date(2000, 3, 31))
    market = Market(dataset(listings=[listing(session="2000-01-03")], bars=[bar(s) for s in dates]))
    assert market.liquidity("2000-03-31") == {"A": 1000.}


def test_exit_liquidity_rejects_nonfinite_dollar_volume():
    rows = [bar(s, close=1e308) for s in HISTORY[-60:]]
    with pytest.raises(ValueError):
        Market(dataset(listings=[listing()], bars=rows)).liquidity(CUT)


def test_snapshot_binds_current_liquidity_even_for_departing_holdings():
    links = [listing(k) for k in "ABCDE"] + [listing("C", CUT, listed=False)]
    rows = (history() + history("B", volume=80) + history("C", volume=0) +
            history("D", close=4) + [bar(s, "E") for s in HISTORY[-60:]])
    market = Market(dataset(listings=links, bars=rows))
    snap = market.snapshot(CUT, 1)
    assert [m["id"] for m in snap["members"]] == ["A"]
    assert snap["liquidity_by_id"] == market.liquidity(CUT) == {
        "A": 1000., "B": 800., "C": 0., "D": 400., "E": 1000.}
    late = "2025-01-01T00:00:00Z"
    links.extend([listing("F", FIRST), listing("G", available_at=late, retrieved_at=late)])
    rows.extend(bar(s, k) for s in HISTORY[-60:] for k in "FG")
    rows.append(revised(bar(CUT, "C", volume=0), late, halted=True))
    assert Market(dataset(listings=links, bars=rows)).snapshot(CUT, 1) == snap


def test_snapshot_compounds_through_november_then_measures_december_separately():
    rows = history()
    rows[0] = bar(HISTORY[0], close=20)
    rows[1] = bar(HISTORY[1], split=2, dividend=1)
    rows[-1] = bar(CUT, close=11, dividend=1, retrieved_at="2024-12-31T23:00:00+00:00")
    data = dataset(listings=[listing(market_cap=12345)], bars=rows)
    snap = Market(data).snapshot(CUT, 1)
    member, = snap["members"]
    assert member["id"] == member["issuer"] == member["symbol"] == "A"
    assert member["sector"] == "Gadgets"
    assert member["price"] == 11 and member["market_cap"] == 12345
    assert member["available_at"] == snap["cutoff"]
    assert member["momentum"] == pytest.approx(.10)
    assert member["recent"] == pytest.approx(.20)
    assert member["volatility"] == pytest.approx(.2 / 60**.5)
    assert member["liquidity"] == 1000
    assert snap["complete"] and snap["regime"] is None
    assert snap.pop("digest") == fingerprint(snap)


def test_screen_before_class_and_size_limits_with_id_ties_and_missing_history():
    links = [listing("Z", issuer="A"), listing("A"), listing("B"), listing("C"), listing("D"),
             listing("E"), listing("F", us_exchange=False), listing("G", common=False),
             listing("H"), listing("H", CUT, listed=False), listing("I"),
             listing("I", "2024-06-03", issuer="Changed"), listing("J"), listing("K")]
    rows = (history("Z", volume=200) + history() + history("C") + history("B") +
            history("D", close=5, volume=300) + history("E", close=4.99, volume=1000) +
            history("I", volume=500) + history("J")[1:] + history("K", volume=600))
    rows.remove(bar("2024-02-01", "K", volume=600))
    market = Market(dataset(listings=links, bars=rows))
    snap = market.snapshot(CUT, 3)
    assert [r["id"] for r in snap["members"]] == ["Z", "D", "B"]
    assert {r["id"]: r["reason"] for r in snap["excluded"]} == {
        "A": "other_class", "C": "outside_limit", "E": "below_price",
        "F": "not_us_exchange", "G": "not_common", "H": "not_listed",
        "I": "issuer_change", "J": "incomplete_history", "K": "incomplete_history"}
    assert snap["complete"]
    assert not market.snapshot(CUT)["complete"]
    assert not Market(dataset(listings=links, bars=rows, inactive_covered=False)).snapshot(CUT, 3)["complete"]


def test_snapshot_pins_visible_versions_only_and_ignores_future_listings_and_departures():
    rows = history() + [bar(HISTORY[0], "INDEX"), bar(CUT, "INDEX", close=11)]
    data = dataset(listings=[listing()], bars=rows)
    before = Market(data).snapshot(CUT, 1)
    future = "2025-01-01T01:00:00Z"
    rows.extend([revised(rows[10], future, close=4), revised(rows[-1], future, close=9),
                 bar(FIRST), bar(END)])
    data["listings"].extend([listing("A", FIRST, listed=False), listing("B", FIRST),
                             listing("C", retrieved_at=future), revised(listing(), future, common=False)])
    assert Market(data).snapshot(CUT, 1) == before
    rows.append(revised(rows[15], "2024-04-01T21:00:00Z", volume=50))
    assert Market(data).snapshot(CUT, 1)["digest"] != before["digest"]
    assert before["regime"] == "positive"
    assert before["counts"] == {"members": 1, "excluded": 0}


def test_only_reconstruction_can_read_late_originals_never_future_publications():
    late = "2025-03-01T00:00:00Z"
    rows = history(retrieved_at=late)
    rows.append(revised(rows[-1], late, close=2))
    data = dataset(listings=[listing(retrieved_at=late)], bars=rows)
    for mode in ("fictional", "as_of"):
        assert not Market(data | dict(mode=mode)).snapshot(CUT, 1)["members"]
    data["mode"] = "reconstruction"
    snap = Market(data).snapshot(CUT, 1)
    assert snap["mode"] == "reconstruction" and snap["complete"]
    assert snap["members"][0]["price"] == 10
    assert snap["members"][0]["available_at"] == late
    rows[0] = bar(HISTORY[0], available_at=late, retrieved_at=late)
    assert not Market(data).snapshot(CUT, 1)["complete"]


def test_original_units_hold_cash_and_count_exit_but_not_entry_actions():
    days = window(CUT)["days"]
    rows = [bar(s) for s in days]
    rows[0] = bar(FIRST, split=3, dividend=42)
    rows[1] = bar(days[1], split=2, dividend=1)
    rows[-1] = bar(END, open=8, close=99, split=.5, dividend=2)
    late = "2025-02-06T12:00:00Z"
    rows.extend([revised(rows[1], late, dividend=2), bar(FIRST, "INDEX"),
                 bar(END, "INDEX", open=11), bar(END, "OTHER", retrieved_at="2025-03-01T12:00:00Z")])
    market = Market(dataset(listings=[listing(), listing("A", days[3], listed=False)],
                            bars=history() + rows))
    snap = market.snapshot(CUT, 1)
    result = market.outcome(snap, "2025-02-03T21:00:00+00:00")
    assert result["complete"] and not result["missing"]
    assert result["returns"] == pytest.approx({"A": .2})
    assert result["index_return"] == pytest.approx(.1)
    assert result["available_at"] == "2025-02-03T21:00:00Z"
    assert market.outcome(snap)["returns"] == pytest.approx({"A": .4})
    assert market.outcome(snap)["available_at"] == late
    pending = market.outcome(snap, "2025-02-03T14:29:59Z")
    assert not pending["complete"] and pending["missing"] == ["A"]
    assert pending["index_return"] is None and pending["returns"] == {}


def event(session, security, **action):
    return signed(**({k: v for k, v in bar(session, security).items()
                      if k not in ("open", "close", "volume")} | action))


def test_terminal_payout_stops_valuation_but_unknown_recovery_never_shrinks_cohort():
    ids = ["A", "B", "C", "D", "E"]
    second = "2025-01-03"
    rows = [r for key in ids for r in history(key)] + [bar(FIRST, key) for key in ids]
    unresolved = event(second, "B", terminal="delist", recovery=None)
    rows.extend([event(second, "A", terminal="merger", split=2, dividend=1, recovery=6),
                 unresolved, event(second, "C", terminal="bankruptcy", recovery=0),
                 revised(unresolved, "2025-02-07T00:00:00Z", recovery=1),
                 bar(END, "A", open=999), bar(END, "D"), event(END, "E", halted=True)])
    rows.extend(bar(s, "E") for s in window(CUT)["days"][1:-1])
    market = Market(dataset(listings=[listing(key) for key in ids], bars=rows))
    snap = market.snapshot(CUT, 5)
    outcome = market.outcome(snap, "2025-02-04T00:00:00Z")
    assert outcome["returns"] == pytest.approx({"A": .4, "C": -1})
    assert not outcome["complete"] and outcome["missing"] == ["B", "D", "E"]
    assert market.outcome(snap)["returns"]["B"] == pytest.approx(-.9)
    assert [r["id"] for r in snap["members"]] == ids


def test_full_scale_roster_with_tie_at_500_and_no_oversize_override():
    ids = [f"S{i:03}" for i in range(500, -1, -1)]
    market = Market(dataset(listings=[listing(k) for k in ids],
                            bars=[r for k in ids for r in history(k)]))
    snap = market.snapshot(CUT)
    assert snap["complete"] and len(snap["members"]) == 500
    assert snap["members"][-1]["id"] == "S499"
    assert snap["excluded"][0]["id"] == "S500"
    for size in (501, True, 0, -1, 12.5):
        with pytest.raises(ValueError):
            market.snapshot(CUT, size)


def test_incomplete_outcome_records_later_marks_only_until_termination():
    market = Market(dataset(listings=[listing(), listing("B")], bars=history() + history("B") + [
        bar(FIRST), event("2025-01-06", "A", terminal="delist", recovery=0),
        bar(END, retrieved_at="2025-03-01T21:00:00Z"), bar(END, "B")]))
    snap = market.snapshot(CUT, 2)
    assert market.outcome(snap, snap["cutoff"])["available_at"] is None
    result = market.outcome(snap)
    assert result["missing"] == ["A", "B"]
    assert result["available_at"] == "2025-02-03T21:00:00Z"


@pytest.mark.parametrize("key", ["A", "INDEX"])
def test_extreme_prices_cannot_emit_nonfinite_returns(key):
    rows = [bar(s, key, open=1e-308 if s == FIRST else 10) for s in window(CUT)["days"]]
    market = Market(dataset(listings=[listing()], bars=history() + rows))
    with pytest.raises(ValueError):
        market.outcome(market.snapshot(CUT, 1))
