import json

import pytest


def test_quality_scores_in_rank_order_and_weights_original_ids():
    from research.monthly.metrics import quality

    members = [dict(id=name, market_cap=2 if name == "A" else 1) for name in "JIHGFEDCBA"]
    order = [dict(id=name, score=-i) for i, name in enumerate("ABCDEFGHIJ")]
    reverse = dict(zip("ABCDEFGHIJ", [0, .01, .02, .03, .04, .05, .06, .07, .08, .09]))
    score = quality(order, members, reverse, 2)
    assert score["rho"] == -1
    assert score["coverage"] == 1
    assert score["deciles"] == list(reverse.values())
    assert score["top_return"] == .005
    assert score["value_weight_return"] == pytest.approx(.45 / 11)
    json.dumps(score, allow_nan=False)


def test_ties_use_midranks_but_top_follows_frozen_order():
    from research.monthly.metrics import quality

    members = [dict(id=i, market_cap=None) for i in "ABC"]
    order = [dict(id="A", score=2), dict(id="B", score=2), dict(id="C", score=1)]
    score = quality(order, members, dict(A=.1, B=.2, C=.1), 1)
    assert score["rho"] == .5
    assert score["top_return"] == .1
    assert score["value_weight_return"] is None
    flat = quality(order, members, dict(A=.1, B=.1, C=.1), 4)
    assert flat["rho"] is flat["top_return"] is None


@pytest.mark.parametrize("ids, returns, coverage", [
    ("AB", {"A": .2, "C": .1}, .5),
    ("AB", {"A": .2, "B": None}, .5),
    ("AA", {"A": .2, "B": .1}, .5),
    ("", {"A": .2, "B": .1}, 0),
])
def test_incomplete_cohort_never_promotes_the_observed_subset(ids, returns, coverage):
    from research.monthly.metrics import quality

    members = [dict(id=i, market_cap=1) for i in "AB"]
    score = quality([dict(id=i, score=1) for i in ids], members, returns, 1)
    assert score["coverage"] == coverage
    assert score["rho"] is score["top_return"] is score["value_weight_return"] is None
    assert score["deciles"] == [None] * 10
    assert quality([], [], {}, 1)["coverage"] is None


def test_summary_compounds_net_months_and_uses_sample_risk_and_paired_index():
    from research.monthly.metrics import summary

    periods = [
        dict(cut="2024-11-29", complete=True, net_return=.10, index_return=.05),
        dict(cut="2024-12-31", complete=True, net_return=-.05, index_return=-.025),
    ]
    result = summary(periods)
    assert result["total_return"] == pytest.approx(.045)
    assert result["cagr"] == pytest.approx(1.045**6 - 1)
    assert result["volatility"] == pytest.approx(.3674234614)
    assert result["sharpe"] == pytest.approx(.81649658)
    assert result["beta"] == pytest.approx(2)
    assert result["worst_month"] == -.05
    assert summary(periods[:1])["volatility"] is None
    periods[1].update(index_return=None, net_return=.10)
    flat = summary(periods)
    assert flat["volatility"] == 0
    assert flat["beta"] is flat["sharpe"] is None


def test_daily_trough_recovery_and_year_boundary_include_terminal_open():
    from research.monthly.metrics import summary

    december = dict(cut="2024-11-29", complete=True, net_return=.20, daily=[
        dict(session="2024-12-02", equity=95000),
        dict(session="2024-12-24", equity=120000),
        dict(session="2024-12-27", equity=90000),
        dict(session="2024-12-31", equity=108000),
        dict(session="2025-01-02", equity=120000),
    ])
    result = summary([december])
    assert result["max_drawdown"] == .25
    assert result["recovery_days"] == 6
    assert result["annual"] == pytest.approx({"2024": .08, "2025": 1 / 9})
    december.update(daily=december["daily"][:1], net_return=-.05)
    initial_loss = summary([december])
    assert initial_loss["max_drawdown"] == pytest.approx(.05)
    assert initial_loss["recovery_days"] is None


def test_continuing_month_uses_registered_equity_for_first_year_and_peak():
    from research.monthly.metrics import summary

    period = dict(cut="2024-11-29", complete=True, net_return=0, daily=[
        dict(session="2024-12-31", equity=108000),
        dict(session="2025-01-02", equity=120000),
    ])
    result = summary([period], starting_equity=120000)
    assert result["annual"] == pytest.approx({"2024": -.10, "2025": 1 / 9})
    assert result["max_drawdown"] == pytest.approx(.10)
    assert result["recovery_days"] == 2
    assert result["total_return"] == 0
    with pytest.raises(TypeError):
        summary([period], 120000)


def test_wipeout_counts_once_and_does_not_create_a_return_on_zero_capital():
    from research.monthly.metrics import summary

    period = dict(cut="2025-01-31", complete=True, net_return=-1,
                  daily=[dict(session="2025-02-03", equity=0)])
    loss = summary([period], starting_equity=80000)
    assert loss["annual"] == {"2025": -1}
    assert loss["max_drawdown"] == 1
    assert loss["recovery_days"] is None

    period.update(net_return=0, quality=dict(coverage=1))
    for start in (0, -1, None, float("nan"), float("inf"), True):
        result = summary([period], starting_equity=start)
        assert result["annual"] is result["max_drawdown"] is result["recovery_days"] is None
        assert result["total_return"] is result["cagr"] is None
        assert result["coverage"] == 1
        json.dumps(result, allow_nan=False)


def test_summary_averages_monthly_quality_and_concentrates_by_permanent_id():
    from research.monthly.metrics import summary

    periods = [
        dict(cut="2024-12-31", complete=True, net_return=.01,
             sectors={"A": .8, "B": .1}, contributions={"X": 1200, "Y": -200},
             quality=dict(rho=-.5, coverage=1, deciles=[.01] * 10, top_return=.03,
                          value_weight_return=None)),
        dict(cut="2025-01-31", complete=True, net_return=-500 / 101000,
             sectors={"B": .6}, contributions={"X": -450, "Y": -50},
             quality=dict(rho=.5, coverage=1, deciles=[.03] * 10, top_return=.01,
                          value_weight_return=.02)),
    ]
    result = summary(periods)
    assert result["mean_rho"] == 0
    assert result["sd_rho"] == pytest.approx(.70710678)
    assert result["positive_fraction"] == .5
    assert result["deciles"] == [.02] * 10
    assert result["top_return"] == .02
    assert result["value_weight_return"] is None
    assert result["sector_concentration"] == .8
    assert result["contributor_concentration"] == .75
    periods[0]["quality"].update(coverage=.5, rho=None, deciles=[None] * 10)
    partial = summary(periods)
    assert partial["coverage"] == .75
    assert partial["mean_rho"] is partial["positive_fraction"] is None
    assert partial["deciles"] == [None] * 10
    json.dumps(partial, allow_nan=False)


def test_summary_keeps_last_close_sector_weight_when_exit_turns_account_to_cash():
    from research.monthly import execution
    from research.monthly.metrics import summary

    close, end = "2025-01-31", "2025-02-03"
    snapshot = dict(days=[close, end], end=end, members=[
        dict(id="A", price=10, sector="Tools", liquidity=2_000_000)])
    bars = {close: {"A": dict(open=10, close=11, volume=100)},
            end: {"A": dict(open=15, volume=100)}}
    period = execution.execute(execution.initial(105), snapshot, ["A"], bars,
                               slippage_bps=0, liquidate=True)
    result = summary([dict(period, cut="2024-12-31")], starting_equity=105)
    assert period["state"]["cash"] == period["equity"] == 153
    assert period["cash_weight"] == 1 and not period["state"]["shares"]
    assert result["sector_concentration"] == pytest.approx(110 / 114)
    assert period["sectors"] == pytest.approx({"Tools": 110 / 114})


def test_missing_month_or_unsettled_account_withholds_whole_path():
    from research.monthly.metrics import summary

    first = dict(cut="2024-12-31", complete=True, net_return=.01,
                 daily=[dict(session="2025-01-31", equity=101000)])
    second = dict(cut="2025-01-31", complete=True, net_return=0,
                  daily=[dict(session="2025-02-03", equity=101000)])
    for periods in ([], [first, first], [first, second | dict(cut="2025-02-28")],
                    [first, second | dict(complete=False)], [first, second | dict(net_return=None)]):
        result = summary(periods)
        assert result["total_return"] is result["max_drawdown"] is result["worst_month"] is None
        assert result["annual"] is result["cagr"] is result["volatility"] is None
        json.dumps(result, allow_nan=False)
    for daily in (None, [dict(session="2025-02-03", equity=None)], first["daily"]):
        result = summary([first, second | dict(daily=daily)])
        assert result["annual"] is result["max_drawdown"] is None
        assert result["total_return"] == pytest.approx(.01)


def test_incomplete_contest_preserves_coverage_but_cannot_advance():
    from research.monthly.metrics import judge, summary

    candidate, control = account(.02), account(0)
    for row in candidate:
        row["quality"] = dict(coverage=1)
    candidate[1].update(quality=dict(coverage=.4), complete=False)
    result = summary(candidate)
    assert result["coverage"] == pytest.approx(.975)
    assert result["total_return"] is None
    candidate[1]["complete"] = True  # Reconciled account, still missing original outcomes.
    assert judge(candidate, control, control, STRESSES)["verdict"] == "inconclusive"


def test_nullable_concentration_values_are_not_zero_or_nonfinite():
    from research.monthly.metrics import summary

    period = dict(cut="2025-01-31", complete=True, net_return=.01,
                  sectors={"A": .6, "B": None}, contributions={"A": float("nan")})
    result = summary([period])
    assert result["sector_concentration"] is result["contributor_concentration"] is None
    json.dumps(result, allow_nan=False)


CUTS = """
2023-12-29 2024-01-31 2024-02-29 2024-03-28 2024-04-30 2024-05-31
2024-06-28 2024-07-31 2024-08-30 2024-09-30 2024-10-31 2024-11-29
2024-12-31 2025-01-31 2025-02-28 2025-03-31 2025-04-30 2025-05-30
2025-06-30 2025-07-31 2025-08-29 2025-09-30 2025-10-31 2025-11-28
2025-12-31
""".split()
STRESSES = dict(double_cost=.0001, delay=.0002)


def account(rate, months=24):
    return [dict(cut=CUTS[i], complete=True, net_return=rate,
                 regime="positive" if i % 2 else "nonpositive",
                 daily=[dict(session=CUTS[i + 1], equity=100000 * (1 + rate) ** (i + 1))])
            for i in range(months)]


def test_judgment_never_pairs_by_position_across_different_dates_or_gaps():
    from research.monthly.metrics import judge

    candidate, control = account(.01), account(0)
    shifted = control.copy()
    shifted[1] = shifted[1] | dict(cut="2024-01-30")
    gap = candidate[:2] + candidate[3:]
    for rows in ((candidate, control, shifted), (candidate, shifted, control),
                 (candidate, control[:-1], control), (gap, gap, gap), ([], [], [])):
        result = judge(*rows, STRESSES)
        assert result["verdict"] == "inconclusive"
        assert result["mean_gain"] is result["mean_excess"] is None
        assert result["intervals"] == {"3": None, "6": None, "12": None}
    for change in (dict(complete=False), dict(net_return=None)):
        broken = [control[0] | change, *control[1:]]
        assert judge(candidate, broken, control, STRESSES)["verdict"] == "inconclusive"
        assert judge(candidate, broken, control, STRESSES, invalid=True)["verdict"] == "invalid"


@pytest.mark.parametrize("months, supported", [
    (5, []), (6, ["3"]), (11, ["3"]), (12, ["3", "6"]), (23, ["3", "6"]),
])
def test_interval_needs_two_blocks_of_its_own_length(months, supported):
    from research.monthly.metrics import judge

    control = account(.01, months)
    result = judge(account(.012, months), control, account(.0119, months), STRESSES)
    assert result["mean_gain"] == pytest.approx(.002)
    assert result["mean_excess"] == pytest.approx(.0001)
    assert result["verdict"] == "inconclusive"
    assert set(result["intervals"]) == {"3", "6", "12"}
    for key, bounds in result["intervals"].items():
        if key in supported:
            assert bounds == pytest.approx([.002, .002])
        else:
            assert bounds is None


def test_moving_blocks_keep_neighbors_and_truncate_the_last_draw():
    from research.monthly.metrics import judge

    candidate, control = account(.001), account(0)
    for p, rate in zip(candidate, [.001, .002, .006] * 8):
        p["net_return"] = rate
    result = judge(candidate, control, control, STRESSES)
    for bounds in result["intervals"].values():
        assert bounds == pytest.approx([.003, .003])
    short = judge(candidate[:7], control[:7], control[:7], STRESSES)
    assert short["intervals"]["3"] == pytest.approx([.019 / 7, .024 / 7])
    assert short == judge(candidate[:7], control[:7], control[:7], STRESSES)
    assert json.loads(json.dumps(short, allow_nan=False)) == short


def test_invalid_precedes_rejection_and_rejection_precedes_missing_stresses():
    from research.monthly.metrics import judge

    candidate, simpler, benchmark = account(.0105), account(.01), account(0)
    assert judge(candidate, simpler, benchmark, {}, invalid=True)["verdict"] == "invalid"
    assert judge(candidate, simpler, benchmark, {})["verdict"] == "reject"
    assert judge(candidate, benchmark, candidate, {})["verdict"] == "reject"
    assert judge(simpler, candidate, benchmark, {})["verdict"] == "reject"
    candidate[0]["daily"].insert(0, dict(session="2024-01-02", equity=92999))
    benchmark[0]["daily"].insert(0, dict(session="2024-01-02", equity=98000))
    assert judge(candidate, benchmark, account(.0104), {})["verdict"] == "reject"


def test_exact_drawdown_limit_and_small_positive_excess_can_advance_only_to_paper():
    from research.monthly.metrics import judge

    candidate, simpler, benchmark = account(.012), account(.01), account(.0119)
    candidate[0]["daily"].insert(0, dict(session="2024-01-02", equity=93000))
    simpler[0]["daily"].insert(0, dict(session="2024-01-02", equity=98000))
    result = judge(candidate, simpler, benchmark, STRESSES | dict(liquid_half=-.02))
    assert result["verdict"] == "paper"
    assert result["regimes"] == pytest.approx({"positive": .002, "nonpositive": .002})
    candidate[0]["daily"] = []
    assert judge(candidate, simpler, benchmark, STRESSES)["verdict"] == "inconclusive"


@pytest.mark.parametrize("stresses, first", [
    ({}, "double_cost"), (dict(double_cost=0, delay=-1), "double_cost"),
    (dict(double_cost=.001, delay=None), "delay"), (dict(double_cost=.001, delay=-.01), "delay"),
])
def test_required_stresses_must_improve_in_preset_order(stresses, first):
    from research.monthly.metrics import judge

    control = account(0)
    result = judge(account(.001), control, control, stresses)
    assert result["verdict"] == "inconclusive"
    assert first in result["reason"]


def test_regime_requires_all_dates_classified_and_both_paired_means_positive():
    from research.monthly.metrics import judge

    candidate, simpler, benchmark = account(.02), account(.01), account(.005)
    for p in candidate:
        p["regime"] = "positive"
    missing = judge(candidate, simpler, benchmark, STRESSES)
    assert missing["verdict"] == "inconclusive"
    assert missing["regimes"]["nonpositive"] is None
    candidate[0].update(regime="nonpositive", net_return=.01)
    tied = judge(candidate, simpler, benchmark, STRESSES)
    assert tied["regimes"]["nonpositive"] == 0
    assert tied["verdict"] == "inconclusive"
    candidate[0]["net_return"] = .02
    candidate[1]["regime"] = None
    assert judge(candidate, simpler, benchmark, STRESSES)["verdict"] == "inconclusive"


def test_lower_bound_tied_at_five_bp_blocks_paper_before_stress():
    from research.monthly.metrics import judge

    candidate, simpler = account(.0105), account(.01)
    candidate[-1]["net_return"] = .03
    result = judge(candidate, simpler, simpler, {})
    assert result["mean_gain"] > .0005
    assert result["intervals"]["12"][0] == pytest.approx(.0005)
    assert result["verdict"] == "inconclusive"
    assert "bound" in result["reason"]
