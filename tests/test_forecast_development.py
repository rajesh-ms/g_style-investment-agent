from copy import deepcopy
import json
from math import exp, log, sqrt
from statistics import median
from uuid import uuid4

import pytest

from research.forecast import experiment, metrics, models
from research.forecast.example import dataset


@pytest.mark.parametrize("factor,incumbent,protected,before,after", [
    (.82, 90.20, 99.20, 100.10, 100.10),
    (.50, 65, 80, 82.50, 87.50),
    (1., 110, 110, 110, 110),
])
def test_half_discount_is_in_dollars_before_the_floor(factor, incumbent, protected, before, after):
    prices = models.discount_points(100., 110., factor)
    assert prices == pytest.approx(dict(incumbent=incumbent, protected=protected,
                                       half=before, after_cap=after))


def test_missing_volatility_keeps_the_blend_and_invalid_inputs_do_not_select_another_model():
    assert models.volatility_discount(None, .3, 63) == 1.
    assert models.volatility_discount(.4, .2, 63) == pytest.approx(.9559974818331)
    for invalid in (True, 0, -1, 1.5, None):
        with pytest.raises(ValueError):
            models.volatility_discount(.4, .2, invalid)
    for invalid in (None, True, -1, 0, float("nan"), float("inf"), 119):
        with pytest.raises(ValueError):
            models.discount_points(100, invalid, .9)


def test_development_is_opt_in_freezes_the_reference_and_keeps_full_stage_precision():
    data = dataset()
    cuts = ["2021-03-18", "2021-06-18", "2021-09-17"]
    prior = [r["features"]["vol"] for r in data["rows"] if r["end"] < cuts[0]]
    for r in data["rows"]:
        if r["cut"] in cuts:
            r["features"]["vol"] = 2.
    original = experiment.evaluate(data, cuts, holdout=True)
    trial = experiment.evaluate(data, cuts, holdout=True, development=True)
    assert not {"incumbent", "scaled"} & original["manifest"]["models"].keys()
    assert trial["manifest"] == models.manifest(development=True)
    assert trial["manifest"]["models"]["incumbent"]["version"] == "c264ccc"
    for old, case in zip(original["cases"], trial["cases"], strict=True):
        points, trace = case["predictions"], case["stages"]
        assert points.keys() == trial["manifest"]["models"].keys()
        assert points["blend"] == old["predictions"]["blend"]
        assert points["scaled"]["point"] == points["blend"]["point"]
        assert points["scaled"]["n"] == points["blend"]["n"] == trial["windows"][0]["models"]["scaled"]["calibration"]
        assert trace["reference"] == median(prior)
        assert trace["sessions"] > 60
        assert trace["raw"] < .65 and trace["capped"] == .65
        assert points["incumbent"]["point"] == .65 * case["price"]
        assert points["half"]["point"] >= points["incumbent"]["point"]
        assert all(points["omit_" + key]["point"] for key in ("tree", "expanded", "ar"))
    changed = deepcopy(data)
    for o in changed["outcomes"]:
        if o["cut"] >= cuts[0]:
            o["actual"] *= 5
    rerun = experiment.evaluate(changed, cuts, holdout=True, development=True)
    assert [c["predictions"] for c in trial["cases"]] == [c["predictions"] for c in rerun["cases"]]
    assert experiment.evaluate(data, cuts, holdout=True) == original


def test_research_arms_share_the_blend_eligibility_even_if_omitting_ar():
    data = dataset()
    cut = "2021-03-18"
    rows = [r for r in data["rows"] if r["cut"] == cut]
    rows[0]["features"]["lag1"] = None
    rows[1]["observed_cut"] = "2021-03-17"
    result = experiment.evaluate(data, [cut], development=True)
    for c in result["cases"][:2]:
        assert c["stages"] is None
        for name in ("incumbent", "half", "omit_ar", "scaled"):
            assert c["predictions"][name]["point"] is None
            assert c["predictions"][name]["reason"] == c["predictions"]["blend"]["reason"]
    assert result["summary"]["models"]["half"]["scored"] == 6


# Signal date: target close and the sessions between them.
_SETTLED = (("2019-12-18", "2020-03-31", 70), ("2020-03-18", "2020-06-30", 72),
            ("2020-06-18", "2020-09-30", 72), ("2020-09-18", "2020-12-31", 72))


def _past(misses):
    """Settled blend forecasts of $100 that missed by a known number of own-volatility units."""
    cases = []
    for i, miss in enumerate(misses):
        cut, end, count = _SETTLED[i % 4]
        vol = (.2, .8)[i % 2]
        cases.append(dict(symbol=f"EXAMPLE-{i:02}", cut=cut, end=end, price=100, features=dict(vol=vol),
                          actual=100 * exp(miss * vol**.75 * sqrt(count / 252)),
                          predictions=dict(blend=dict(point=100), incumbent=dict(point=100))))
    return cases


def _scaled(history, *volatilities):
    rows = [dict(symbol="EXAMPLE", cut="2021-03-18", price=100, features=dict(vol=v)) for v in volatilities]
    forecasts = [dict(blend=dict(point=110., reason=None), **{k: dict(point=110.) for k in models.BLEND_COMPONENTS})
                 for _ in rows]
    models.development_window(history, rows, history, forecasts, None)
    return [f["scaled"] for f in forecasts]


_MISSES = [-1.15 + .1*i for i in range(24)]  # The outer 10% points are -0.92 and 0.92.


def test_scaled_range_uses_each_stocks_own_volatility_around_an_unchanged_blend():
    calm, wild = _scaled(_past(_MISSES), .2, .8)
    for result, vol, rise in ((calm, .2, 18/24), (wild, .8, 14/24)):
        unit = vol**.75 * sqrt(72 / 252)
        assert result["point"] == 110 and result["n"] == 24 and result["reason"] is None
        assert [result[k] for k in ("bear", "base", "bull")] == pytest.approx(
            [110 * exp(m * unit) for m in (-.92, 0, .92)])
        assert result["probability"] == pytest.approx(rise)
    assert log(wild["bull"] / wild["bear"]) / log(calm["bull"] / calm["bear"]) == pytest.approx(4**.75)


def test_scaled_range_withholds_missing_flat_and_extreme_volatility():
    missing, flat, extreme = _scaled(_past(_MISSES), None, 0., 1e6)
    for result in (missing, flat):
        assert result["point"] is None and result["reason"] == "No usable volatility reading"
    assert extreme["point"] == 110 and extreme["bull"] is None
    assert extreme["reason"] == "Band outside price range"


def test_scaled_range_counts_only_past_cases_with_volatility_and_scheduled_closes():
    history = _past(_MISSES)
    for case, vol in zip(history, (None, None, 0., 0.)):
        case["features"]["vol"] = vol
    assert _scaled(history, .2)[0]["n"] == 20
    history[4]["observed_end"] = "2020-03-30"
    result, = _scaled(history, .2)
    assert result["point"] == 110 and result["n"] == 19
    assert result["bear"] is result["probability"] is None
    assert result["reason"] == "Insufficient pooled calibration history"


def test_scaled_range_is_withheld_with_the_blend_and_reports_no_support():
    history = _past(_MISSES)
    row = dict(symbol="EXAMPLE", cut="2021-03-18", price=100, features=dict(vol=.4))
    forecast = {k: models._withheld("Stale start", failed=True) for k in ("blend", *models.BLEND_COMPONENTS)}
    details = {}
    models.development_window(history, [row], history, [forecast], details)
    assert forecast["scaled"] == forecast["blend"]
    assert details["scaled"]["calibration"] == details["half"]["calibration"] == 0


def pair(symbol, actual, blend, factor, *, cut="2021-03-18"):
    points = models.discount_points(100, blend, factor)
    amounts = dict(points, flat=100, blend=blend, **{"omit_"+k: points["incumbent"] for k in models.BLEND_COMPONENTS})
    return dict(symbol=symbol, price=100, actual=actual, cut=cut, status="resolved", reason=None,
                predictions={k: {"point": point} for k, point in amounts.items()},
                stages=dict(blend=blend/100, raw=blend/100*factor, capped=points["incumbent"]/100,
                            volatility=.4, factor=factor))


def test_matched_diagnostics_count_tied_ranks_and_fractional_call_budget():
    rows = [pair("A", 110, 110, .82), pair("B", 90, 110, .5), pair("C", 115, 105, .6)]
    result = metrics.development_summary(rows)
    assert result["matched"] == 3
    by_date = result["dates"]["2021-03-18"]
    assert by_date["ordering"]["raw"] == 1.
    assert by_date["ordering"]["capped"] == .75
    assert by_date["new_ties"] == {"wins": 1, "losses": 0}
    assert by_date["calls"]["budget"] == 1
    assert by_date["calls"]["blend_hits"] == .5
    assert by_date["calls"]["half_hits"] == 1
    assert by_date["extra_vs_incumbent"] == dict(up=1, down=0, flat=0)
    assert result["lost_rises"] == dict(floor=1, above=1)
    assert result["models"]["flat"]["return_mae"] == pytest.approx(35/300)
    assert result["models"]["flat"]["median_ape"] == pytest.approx(10/90)
    assert result["models"]["half"]["up_recall"] == .5


def test_no_comparison_for_missing_targets_or_absent_classes():
    cases = [pair("A", 110, 110, .8), pair("B", 110, 105, .5)]
    cases[1]["status"] = "missing"
    report = metrics.development_summary(cases)
    assert report["matched"] == 1 and report["attempted"] == 2
    assert report["ordering"]["raw"] is None
    assert report["models"]["incumbent"]["down_recall"] is None
    cases[0]["status"] = "pending"
    assert metrics.development_summary(cases)["models"]["half"]["mape"] is None


def test_discount_reversals_and_omission_losses_are_attributed_before_and_after_clipping():
    rows = [pair("A", 110, 110, .5), pair("B", 90, 90, .8), pair("C", 105, 85, 1.)]
    for row, ratio in zip(rows, (.60, .81, .85)):
        row["stages"]["omitted_raw"] = {"ar": ratio}
    rows[1]["predictions"]["omit_ar"]["point"] = 81.
    date = metrics.development_summary(rows)["dates"]["2021-03-18"]
    assert date["discount_reversals"] == {"lost": 1, "gained": 1}
    omission = date["omissions"]["omit_ar"]
    assert omission["erased_by_clipping"] == 1
    assert omission["mape_delta"] == pytest.approx(-.10 / 3)
    assert omission["return_mae_delta"] == pytest.approx(-.03)


def test_weight_capping_cannot_manufacture_support_or_extra_issuers():
    history = [dict(symbol=issuer, end=date) for date in range(4) for issuer in ("A", "B", "C")]
    support = models.training_support(history, [100, 1, 1] * 4, cap=1, minimum=2)
    assert support["dates"] == 4
    assert support["before"]["effective"] == pytest.approx(102**2 / 10002)
    assert support["after"]["effective"] == 3
    assert support["supported"] is False
    assert models.training_support(history, [1] * 12, cap=1, minimum=2)["supported"]
    assert not models.training_support(history[:9], [1]*9, cap=1, minimum=2)["supported"]
    assert not models.training_support(history, [0]*12, cap=1, minimum=2)["supported"]


def test_only_exact_mature_rows_set_the_reference_and_the_two_signal_lag():
    data = dataset()
    cuts = ["2022-03-18", "2022-06-17", "2022-09-16"]
    for o in data["outcomes"]:
        if o["cut"] == cuts[0]:
            o["available_at"] = "2022-09-16T22:00:00Z"
    for r in data["rows"]:
        if r["cut"] == "2020-03-18":
            r["observed_cut"] = "2020-03-17"
            r["features"]["vol"] = 100.
    report = experiment.evaluate(data, cuts, development=True)
    case = report["cases"][-1]
    prior = [r["features"]["vol"] for r in data["rows"]
             if r["end"] < cuts[-1] and r["cut"] not in ("2020-03-18", cuts[0])]
    assert case["stages"]["reference"] == median(prior)
    assert case["stages"]["lag_cut"] == cuts[0]
    assert case["stages"]["lag_error"] is None
    for arm in ("feedback", "historical_bias"):
        assert case["predictions"][arm]["point"] == case["predictions"]["incumbent"]["point"]
    assert report["cases"][0]["stages"]["lag_error"] is not None
    assert report["cases"][0]["predictions"]["recent"]["point"] is not None


def test_median_rule_does_not_change_scenario_probabilities_or_distribution_loss():
    from research.forecast import scenarios

    dist = scenarios.distribution([.6, 1.2], [.4, .6])
    assert dist["median"] == 1.2
    assert dist["inverse"] == .65
    assert dist["largest_inverse"] == pytest.approx(4/7)
    assert dist["without_dominant"] == 1.2
    assert dist["rise"] == .6
    assert dist["severe"] == 0
    assert scenarios.loss(dist, .6) == pytest.approx(dict(crps=.216, brier=.36, severe_brier=0))
    assert scenarios.distribution([.5, 1.], [.4, .6])["severe"] == .4
    with pytest.raises(ValueError):
        scenarios.distribution([0., 1.], [.4, .6])


def test_scenarios_do_not_see_held_out_labels_and_require_four_dates():
    data = dataset()
    cuts = ["2022-03-18", "2022-06-17", "2022-09-16"]
    first = experiment.evaluate(data, cuts, development=True, holdout=True)
    for o in data["outcomes"]:
        if o["cut"] >= cuts[0]:
            o["actual"] *= 3
    second = experiment.evaluate(data, cuts, development=True, holdout=True)
    for left, right in zip(first["cases"], second["cases"], strict=True):
        assert set(left["scenarios"]) == {"pool", "quartile", "forest"}
        assert left["scenarios"] == right["scenarios"]
        assert left["scenario_losses"]["pool"]["crps"] != right["scenario_losses"]["pool"]["crps"]
    early = experiment.evaluate(data, ["2020-12-18"], development=True)
    assert early["cases"][0]["scenarios"] == {}


def test_probability_review_uses_date_means_and_bounds_pending_events():
    from research.forecast import direction
    forecasts = [
        dict(cut="day1", price=100, actual=100, status="resolved",
             rise=dict(reference=.25, raw=.75)),
        dict(cut="day2", price=100, actual=None, status="pending",
             rise=dict(reference=.5, raw=1.)),
        dict(cut="day2", price=100, actual=110, status="resolved",
             rise=dict(reference=.5, raw=1.)),
    ]
    check = direction.review(forecasts, "raw")
    assert check["pending"] == 1
    assert check["lower"] == pytest.approx(.125)
    assert check["upper"] == pytest.approx(.375)
    assert check["investigate"] is True
    forecasts[1]["rise"] = {}
    check = direction.review(forecasts, "raw")
    assert check["lower"] is check["upper"] is None
    assert not check["investigate"]


def test_rise_curves_are_fitted_only_to_prior_settled_predictions():
    cuts = ["2023-03-17", "2023-06-16", "2023-09-18"]
    data = dataset()
    initial = experiment.evaluate(data, cuts, holdout=True, development=True)
    for row in data["outcomes"]:
        if row["cut"] in cuts:
            row["actual"] *= 2
    changed = experiment.evaluate(data, cuts, holdout=True, development=True)
    for a, b in zip(initial["cases"], changed["cases"], strict=True):
        assert a["rise"] == b["rise"]
        assert set(a["rise"]) == {"blend", "raw", "capped", "factor", "reference"}
        assert all(0 <= p <= 1 for p in a["rise"].values())
    assert initial["cases"][0]["rise"]["reference"] == initial["cases"][-1]["rise"]["reference"]


def test_develop_cli_keeps_the_parent_run_and_reports_the_two_declared_blocks(tmp_path, capsys):
    from research.forecast.__main__ import main
    from research.forecast.service import Lab
    from research.journal import Journal

    db = tmp_path / "study.db"
    lab = Lab(Journal(db))
    cuts = ["2023-03-17", "2023-06-16", "2023-09-18", "2023-12-18"]
    draft = dict(action="run", dataset_id="example", cuts=cuts)
    rid = str(uuid4())
    original = lab.submit(draft, lab.preview(draft)["preview_digest"], rid)
    assert main(["--db", str(db), "develop", rid, "--split", cuts[2], "--details"]) == 0
    study = json.loads(capsys.readouterr().out)
    assert study["purpose"] == "development" and study["mode"] == "fictional"
    assert study["parent"] == original["digest"]
    assert study["comparison"]["matched"] == 32
    assert [block["matched"] for block in study["blocks"]] == [16, 16]
    assert study["comparison"]["models"]["half"]["return_mae"] > 0
    assert study["comparison"]["scenarios"]["forest"]["crps"] >= 0
    assert study["comparison"]["probability"]["raw"]["brier"] >= 0
    assert study["comparison"]["transfer"]["n"] == 32
    assert "weighted" in study["comparison"]["transfer"]["models"]
    assert study["decision"]["eligible_for_release"] is False
    assert "half_beats_incumbent" in study["decision"]
    assert study["cases"][0]["stages"]["raw"] > 0
    assert study["decision"]["probability_supported"] is None
    for case in study["cases"]:
        assert not case["rise"]
        assert all(p.get("probability") is None and p.get("probability_call") is None
                   for p in case["predictions"].values())
        assert all("rise" not in s and "severe" not in s for s in case["scenarios"].values())
        assert not case["scenario_losses"]  # Brier plus the known outcome reveals the forecast.
    assert lab.read(rid) == original
    assert lab.reproduce(rid)["matched"]
    assert len(lab.ledger.records()) == 1


def test_development_does_not_consume_a_reservation(tmp_path):
    from research.forecast import development
    from research.forecast.service import Lab
    from research.journal import Journal

    lab = Lab(Journal(tmp_path / "study.db"))
    draft = dict(action="reserve", dataset_id="example", cuts=["2026-09-18", "2026-12-18"])
    rid = str(uuid4())
    lab.submit(draft, lab.preview(draft)["preview_digest"], rid)
    with pytest.raises(ValueError, match="development"):
        development.run(lab, rid)
    assert len(lab.ledger.records()) == 1


def test_practice_shortcut_cannot_open_a_reserved_interval(tmp_path):
    from research.forecast import development
    from research.forecast.service import Lab
    from research.journal import Journal
    lab = Lab(Journal(tmp_path / "study.db"))
    draft = dict(action="reserve", dataset_id="example", cuts=["2026-09-18", "2026-12-18"])
    lab.submit(draft, lab.preview(draft)["preview_digest"], str(uuid4()))
    with pytest.raises(ValueError, match="Protected"):
        development.run(lab)


def test_claims_preflight_rejects_spent_years_tickers_and_renamed_issuers(tmp_path):
    import sqlite3
    from contextlib import closing
    from research.forecast import development
    path = tmp_path / "claims.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE trials(year INTEGER PRIMARY KEY);
            CREATE TABLE issuers(cik INTEGER PRIMARY KEY, ticker TEXT);
            INSERT INTO trials VALUES(2019);
            INSERT INTO issuers VALUES(11, 'DEMO');
        """)
    row = dict(symbol="FRESH", issuer="0000000022", cut="2027-03-18", end="2027-06-30")
    for field in (dict(symbol="DEMO"), dict(issuer="CIK0000000011"), dict(end="2019-12-31"),
                  dict(end="2026-09-30"), dict(issuer="unknown")):
        with pytest.raises(ValueError):
            development.check_claims([dict(row, **field)], [row["cut"]], path)
    development.check_claims([row], [row["cut"]], path)
    other_class = dict(row, symbol="FRESH.B", extension=True)
    for alias in ("CIK0000000022", "22"):
        with pytest.raises(ValueError, match="representation"):
            development.check_claims([row, dict(other_class, issuer=alias)], [row["cut"]], path)
    development.check_claims([row, dict(other_class, extension=False)], [row["cut"]], path)
    assert not (tmp_path / "claims.db-journal").exists()


def test_unsupported_training_is_not_hidden_by_weighting_or_scenario_selection():
    data = dataset()
    cut = "2024-03-18"
    row = next(r for r in data["rows"] if r["cut"] == cut)
    row["features"]["vol"] = 1.9
    run = experiment.evaluate(data, [cut], development=True)
    first = run["cases"][0]
    assert first["transfer"]["supported"] is False
    assert first["transfer"]["weighted"] == first["predictions"]["incumbent"]["point"]
    assert first["transfer"]["flat_fallback"] == first["price"]
    assert any(c["transfer"]["supported"] for c in run["cases"][1:])


def test_fixed_reference_is_identical_when_only_the_training_median_changes():
    from research.forecast import transfer
    sample = dict(price=100., blend=110., volatility=.4, sessions=63)
    assert transfer.reference_point(sample, .2) == pytest.approx(105.159723)
    assert transfer.reference_point(sample, .4) == 110.
    assert transfer.reference_point(dict(sample, actual=1), .2) == transfer.reference_point(
        dict(sample, actual=200), .2)


def test_reconstruction_requires_development_designation_and_dated_identity():
    from research.forecast import development
    data = dict(dataset(), mode="reconstruction")
    with pytest.raises(ValueError, match="development"):
        development.check_inputs(data)
    data["purpose"] = "development"
    with pytest.raises(ValueError, match="identity"):
        development.check_inputs(data)


def test_ticker_change_cannot_give_one_instrument_two_issuers():
    from research.forecast import development
    rows = [dict(symbol=s, issuer=i, instrument="asset") for s, i in (("OLD", "one"), ("NEW", "two"))]
    with pytest.raises(ValueError, match="identity"):
        development.check_inputs(dict(mode="as_of", purpose="development", rows=rows))


def test_identity_break_excludes_the_join_not_the_pre_break_forecast():
    data = dataset()
    cuts = ["2024-03-18", "2024-09-18"]
    base = experiment.evaluate(data, cuts, development=True)
    data["identity_breaks"] = {"EXAMPLE-01": ["2024-04-01"]}
    result = experiment.evaluate(data, cuts, development=True)
    case = result["cases"][0]
    assert case["predictions"] == base["cases"][0]["predictions"]
    assert not case["challenger_eligible"] and case["status"] == "missing"
    assert result["windows"][1]["training"] == base["windows"][1]["training"] - 1


def test_one_company_scores_cannot_disclose_a_withheld_probability(tmp_path):
    from research.forecast import development
    from research.forecast.service import Lab
    from research.journal import Journal
    lab = Lab(Journal(tmp_path / "study.db"))
    data = dataset()
    cuts = ["2024-03-18", "2024-06-18"]
    for r in data["rows"]:
        r["extension"] = r["symbol"] != "EXAMPLE-01"
    key = lab.ingest(data)
    draft = dict(action="run", dataset_id=key, cuts=cuts)
    rid = str(uuid4())
    lab.submit(draft, lab.preview(draft)["preview_digest"], rid)
    result = development.run(lab, rid, details=True)
    for block in [*result["blocks"], result["comparison"]]:
        score = block["probability"]["raw"]
        assert not score["reliability"] and not score["by_date"]
        assert score["brier"] is None and score["review"]["lower"] is None
        assert not score["review"]["dates"]
        assert block["scenarios"]["pool"]["brier"] is None
        assert block["windows"]["recent"]["model"]["brier"] is None
        for band in block["by_volatility"].values():
            assert band["comparison"]["model"]["brier"] is None


def _development_report(tmp_path, data, cuts):
    from research.forecast import development
    from research.forecast.service import Lab
    from research.journal import Journal
    lab = Lab(Journal(tmp_path / "study.db"))
    draft = dict(action="run", dataset_id=lab.ingest(data), cuts=cuts)
    rid = str(uuid4())
    lab.submit(draft, lab.preview(draft)["preview_digest"], rid)
    return development.run(lab, rid, details=True)


def test_overlapping_scores_cannot_reveal_a_single_issuer_by_subtraction(tmp_path):
    data = dataset()
    cuts = ["2024-03-18", "2024-06-18"]
    for row in data["rows"]:
        row["extension"] = row["symbol"] > "EXAMPLE-03"
        if row["cut"] == cuts[1] and row["symbol"] <= "EXAMPLE-02":
            row["features"]["vol"] = .65  # Two unsupported issuers in the same band as a supported one.
    report = _development_report(tmp_path, data, cuts)

    # March has a 2+1 split; June has all three in the same band.
    first, second = report["blocks"]
    for summary in (first, report["comparison"]):
        bands = summary["by_volatility"]
        small = bands["at_or_below_reference"]["comparison"]
        large = bands["above_reference"]["comparison"]
        assert small["probability_n"] == 1 and small["control"]["brier"] is None
        assert large["control"]["brier"] is not None
        for name in models.WINDOW_ARMS:
            pair = summary["windows"][name]
            assert pair["probability_n"] == large["probability_n"] + 1
            assert pair["control"]["brier"] is None
            assert pair["control"]["mape"] is not None
    assert second["windows"]["feedback"]["control"]["brier"] is not None
    assert second["by_volatility"]["above_reference"]["comparison"]["probability_n"] == 3
    for summary in (second, report["comparison"]):
        fallback = summary["transfer"]["fallback"]
        assert fallback["probability_n"] == 2
        assert fallback["model"]["brier"] is None
        assert fallback["control"]["brier"] is not None
        assert fallback["model"]["mape"] is not None


def test_review_bounds_cannot_isolate_one_issuer_outside_the_matched_curves(tmp_path):
    data = dataset()
    cuts = ["2024-03-18", "2024-06-18"]
    for row in data["rows"]:
        row["extension"] = row["symbol"] > "EXAMPLE-03"
        if row["cut"] == cuts[1] and row["symbol"] == "EXAMPLE-03":
            row["features"]["vol"] = 100.  # Blend available but no finite log factor.
    report = _development_report(tmp_path, data, cuts)

    first, second = report["blocks"]
    assert cuts[0] in first["probability"]["blend"]["review"]["dates"]
    for summary in (second, report["comparison"]):
        score = summary["probability"]["blend"]
        assert cuts[1] in score["by_date"]
        review = score["review"]
        assert cuts[1] not in review["dates"]
        assert review["lower"] is review["upper"] is None
        assert not review["investigate"]


def test_probability_decision_uses_only_the_disclosed_validation_dates(tmp_path):
    from research.forecast import development
    from research.forecast.service import Lab
    from research.journal import Journal
    lab = Lab(Journal(tmp_path / "study.db"))
    data = dataset()
    cuts = sorted({r["cut"] for r in data["outcomes"]})[-8:]
    for key in ("rows", "outcomes"):
        data[key] = [r for r in data[key] if r["cut"] != cuts[0] or r["symbol"] == "EXAMPLE-01"]
    draft = dict(action="run", dataset_id=lab.ingest(data), cuts=cuts)
    rid = str(uuid4())
    lab.submit(draft, lab.preview(draft)["preview_digest"], rid)
    report = development.run(lab, rid, details=True)
    score = report["blocks"][0]["probability"]["raw"]
    assert len(score["by_date"]) == 3 and score["brier"] is None
    assert report["decision"]["probability_supported"] is None
    assert all(not case["rise"] for case in report["cases"])
    assert report["decision"]["scenarios"]["forest"]["distribution"] is None
    assert report["decision"] == development.decision(report["blocks"])


def test_pooled_reliability_cannot_reveal_a_single_date_contribution(tmp_path):
    from research.forecast import development
    from research.forecast.service import Lab
    from research.journal import Journal
    lab = Lab(Journal(tmp_path / "study.db"))
    cuts = ["2025-09-18", "2025-12-18"]
    draft = dict(action="run", dataset_id="example", cuts=cuts)
    rid = str(uuid4())
    lab.submit(draft, lab.preview(draft)["preview_digest"], rid)
    report = development.run(lab, rid)

    def counts(summary, low, high):
        return [b["n"] for b in summary["probability"]["raw"]["reliability"]
                if low <= b["predicted"] < high]

    # The 80–100% bin contains one company in September and four in December.
    first, second = report["blocks"]
    assert not counts(first, .8, 1.01)
    assert counts(second, .8, 1.01) == [4]
    assert not counts(report["comparison"], .8, 1.01)
    assert counts(report["comparison"], .2, .4) == [2]  # No December contribution to hide.


def test_probability_and_scenario_scores_count_their_own_contributing_issuers(tmp_path):
    from research.forecast import development
    from research.forecast.service import Lab
    from research.journal import Journal
    lab = Lab(Journal(tmp_path / "study.db"))
    data = dataset()
    cuts = ["2024-03-18", "2024-06-18", "2026-09-18"]
    for row in data["rows"]:
        row["extension"] = row["symbol"] > "EXAMPLE-03"
        if row["symbol"] in ("EXAMPLE-01", "EXAMPLE-02"):
            row["issuer"] = "shared"
        if row["symbol"] == "EXAMPLE-03" and row["cut"] == cuts[1]:
            row["features"]["vol"] = 100.  # Zero factor: no log score, but valid scenarios.
    data["outcomes"] = [r for r in data["outcomes"]
                        if not (r["symbol"] == "EXAMPLE-03" and r["cut"] == cuts[0])]
    draft = dict(action="run", dataset_id=lab.ingest(data), cuts=cuts)
    rid = str(uuid4())
    lab.submit(draft, lab.preview(draft)["preview_digest"], rid)
    report = development.run(lab, rid)
    first, later = report["blocks"]
    score = later["probability"]["raw"]
    assert score["brier"] is None and not score["by_date"]
    assert cuts[1] not in score["review"]["dates"]
    assert cuts[1] in later["probability"]["blend"]["review"]["dates"]
    assert first["scenarios"]["pool"]["n"] == 2
    assert first["scenarios"]["pool"]["brier"] is None
    assert first["scenarios"]["pool"]["by_date"][cuts[0]]["severe_brier"] is None
    assert later["scenarios"]["pool"]["brier"] is not None
    for name in ("pool", "quartile", "forest"):
        assert first["scenarios"][name]["crps"] is None
        assert report["comparison"]["scenarios"][name]["crps"] is None
        assert later["scenarios"][name]["crps"] is not None
    assert first["windows"]["recent"]["model"]["brier"] is None
    assert later["windows"]["recent"]["model"]["brier"] is not None
    assert report["comparison"]["windows"]["recent"]["model"]["brier"] is None


def test_no_approval_or_direction_claim_for_a_block_without_evidence():
    from research.forecast import development
    cases = [pair("X", 101, 110, .82), pair("Y", 95, 110, .82)]
    missing = deepcopy(cases)
    for c in missing:
        c["status"] = "missing"
    verdict = development.decision([metrics.development_summary(rows) for rows in (cases, missing)])
    assert verdict["half_beats_incumbent"] is None
    assert verdict["recovers_rises"] is None
    assert not verdict["eligible_for_release"]


def test_mixed_periods_do_not_pool_away_a_failure():
    from research.forecast import development
    first = [pair("A", 101, 110, .82), pair("B", 103, 110, .82)]
    second = [pair("C", 90, 110, .82)]
    verdict = development.decision([metrics.development_summary(rows) for rows in (first, second)])
    assert verdict["half_beats_incumbent"] is False
    assert not verdict["eligible_for_release"]


def test_issuer_and_date_sensitivity_expose_a_single_driver_without_removing_it():
    rows = [pair("A", 110, 110, .82), pair("B", 94, 110, .82, cut="2021-06-18")]
    rows[0]["stages"]["reference"] = .6
    rows[1]["stages"]["reference"] = .2
    report = metrics.development_summary(rows)
    assert report["matched"] == 2
    assert report["sensitivity"]["positive_without_any_date"] is False
    assert report["sensitivity"]["positive_without_any_issuer"] is False
    assert report["by_volatility"]["above_reference"]["matched"] == 1
    assert report["by_volatility"]["at_or_below_reference"]["matched"] == 1
    assert report["dates"]["2021-03-18"]["paired_mape"]["half"] == pytest.approx(.09)


def test_unchanged_weight_report_withholds_probabilities_for_thin_evidence():
    from research.forecast import development

    lab = development.run(None)
    assert lab["comparison"]["probability"]["raw"]["reliability"]
    assert lab["comparison"]["scenarios"]["pool"]["by_date"]
    assert lab["comparison"]["scenarios"]["pool"]["inverse"]["mape"] >= 0
    assert lab["decision"]["probability_supported"] in (False, None)
    assert not lab["decision"]["eligible_for_release"]


def test_reference_includes_settled_outcomes_even_when_no_prior_blend_was_possible():
    data = dataset()
    cut = "2023-03-17"
    ends = {(r["symbol"], r["cut"]): r["actual"] for r in data["outcomes"] if r["end"] < cut}
    rows = [r for r in data["rows"] if r["end"] < cut]
    rises = sum(ends[r["symbol"], r["cut"]] > r["price"] for r in rows)
    run = experiment.evaluate(data, [cut], development=True)
    assert run["cases"][0]["rise"]["reference"] == rises / len(rows)


def test_forests_are_independent_of_other_test_stocks():
    data = dataset()
    cut = "2023-03-17"
    original = experiment.evaluate(data, [cut], development=True)
    data["rows"] = [r for r in data["rows"] if r["cut"] != cut or r["symbol"] == "EXAMPLE-01"]
    single = experiment.evaluate(data, [cut], development=True)
    assert original["cases"][0]["scenarios"] == single["cases"][0]["scenarios"]


def test_date_scenario_mass_is_shared_by_issuer_not_number_of_share_classes():
    from research.forecast import scenarios
    rows = [dict(end="a", issuer=i, symbol=s) for i, s in (("X", "A"), ("X", "B"), ("Y", "C"))]
    rows.append(dict(end="b", issuer="X", symbol="A"))
    assert scenarios.date_weights(rows) == pytest.approx([.25, .25, .5, 1.])


def test_calendar_warmup_has_no_lag_before_coverage():
    data = dataset()
    original = data["rows"][0]
    data["rows"] = [dict(original, cut="2000-03-17", end="2000-06-30")]
    data["outcomes"] = []
    result = experiment.evaluate(data, ["2000-03-17"], development=True)
    assert result["cases"][0]["predictions"]["half"]["point"] is None


def test_bad_volatility_is_rejected_before_it_can_enter_a_reference():
    data = dataset()
    data["rows"][0]["features"]["vol"] = -.1
    with pytest.raises(ValueError, match="volatility"):
        experiment.evaluate(data, ["2021-03-18"], development=True)
    assert models.volatility_discount(1e200, .2, 63) == 0.


def test_failed_component_preserves_the_blend_and_withholds_dependent_arms():
    row = dict(price=100, cut="2020-03-18", features={"vol": .2})
    forecast = dict(blend=dict(point=100), tree=dict(point=None, failed=True), expanded=dict(point=100),
                    ar=dict(point=100))
    details = {}
    traces = models.development_window([dict(row, end="2019-12-31")], [row], [], [forecast], details)
    assert traces == [None]
    assert forecast["blend"]["point"] == 100
    assert forecast["half"]["failed"] and forecast["half"]["point"] is None
    assert details["half"] == dict(training=0, earliest=None, latest=None, calibration=0)


def test_single_date_improvement_is_not_a_failed_sensitivity_test():
    from research.forecast import development
    block = metrics.development_summary([pair("A", 110, 110, .82), pair("B", 105, 110, .82)])
    assert development.decision([block, block])["half_beats_incumbent"] is None


def test_one_date_cannot_qualify_a_model_removal():
    from research.forecast import development
    rows = [pair("A", 110, 110, .82), pair("B", 105, 110, .82)]
    for row in rows:
        row["predictions"]["omit_tree"]["point"] = 105
    block = metrics.development_summary(rows)
    assert development.decision([block, block])["omissions"]["omit_tree"] is None


def test_cross_group_rounding_and_interval_diagnostics():
    up, down = pair("A", 110, 100.000000001, 1.), pair("B", 90, 100, 1.)
    up["stages"]["reference"], down["stages"]["reference"] = .3, .5
    for row in (up, down):
        row["predictions"]["half"].update(bear=95, base=100, bull=105)
    summary = metrics.development_summary([up, down])
    day = summary["dates"]["2021-03-18"]
    assert day["cross_group"]["capped"] == 1.
    assert day["rounded_ordering"]["capped"] == .5
    assert summary["models"]["half"]["interval"] == dict(n=2, below=1, above=1, coverage=0, relative_width=.1,
                                                         score=.6)  # Width of 10, plus ten times a miss of 5.


def _range_block(*rows):
    """Rows of (signal date, actual, volatility, today's range, own-volatility range) on a $100 start."""
    from research.forecast import development
    cases = []
    for cut, actual, volatility, shared, own in rows:
        row = pair(f"EXAMPLE-{volatility}", actual, 100, 1., cut=cut)
        row["stages"].update(volatility=volatility, reference=.4)
        row["predictions"]["blend"].update(bear=shared[0], base=100, bull=shared[1])
        row["predictions"]["scaled"] = dict(point=100)
        if own:
            row["predictions"]["scaled"].update(bear=own[0], base=100, bull=own[1])
        cases.append(row)
    return dict(metrics.development_summary(cases), ranges=development._ranges(cases))


def test_ranges_are_scored_on_the_same_rows_by_volatility_and_date():
    calm = ("2021-03-18", 101, .2, (95, 105), (98, 102))
    wild = ("2021-06-18", 112, .6, (95, 105), (85, 115))
    ranges = _range_block(calm, wild, ("2021-06-18", 100, .9, (95, 105), None))["ranges"]
    assert ranges["n"] == 2
    assert ranges["models"]["blend"]["score"] == pytest.approx((.10 + .80) / 2)
    assert ranges["models"]["scaled"]["score"] == pytest.approx((.04 + .30) / 2)
    assert ranges["by_volatility"]["above_reference"]["blend"]["coverage"] == 0
    assert ranges["by_volatility"]["above_reference"]["scaled"]["coverage"] == 1
    assert ranges["by_date"] == pytest.approx({"2021-03-18": .06, "2021-06-18": .50})
    assert ranges["uncertainty"]["mean_gain"] == pytest.approx(.28)
    assert ranges["uncertainty"]["standard_error"] is None


def test_range_verdict_needs_gains_that_no_single_date_company_or_period_supplies():
    from research.forecast import development

    first, second, third = "2021-09-17", "2021-12-17", "2022-03-18"

    def rows(cuts, volatilities, actual, shared, own):
        return [(cut, actual, vol, shared, own) for cut in cuts for vol in volatilities]

    good = rows((first, second), (.6, .9), 112, (95, 105), (85, 115))

    def verdict(*block):
        blocks = [_range_block(*good), _range_block(*block)]
        result = development.decision(blocks)["scaled_range"]
        assert development.decision(blocks[::-1])["scaled_range"] is result
        return result

    assert verdict(*good) is True
    assert verdict(*good[:2]) is None                                        # one date
    assert verdict(*good[::2]) is None                                       # one company
    assert verdict(*good, (second, 100, .7, (95, 105), None)) is None        # a missing range
    assert verdict(*good[:2], *rows([second], (.6, .9), 100, (95, 105), (85, 115))) is False  # one lucky date
    # One company's gain hides worse scores for the other three on every date.
    assert verdict(*rows((first, second), [.5], 200, (90, 110), (60, 160)),
                   *rows((first, second), (.6, .7, .8), 101, (90, 110), (80, 120))) is False
    # Two good dates with one company each cannot outweigh a bad date with five.
    assert verdict(*rows((first, second), [.6], 130, (90, 110), (75, 135)),
                   *rows([third], (.1, .15, .2, .25, .3), 101, (98, 102), (60, 140))) is False
    # A date with one company counts as much as a date with two.
    assert verdict(*good, *rows([third], [.6], 100, (95, 105), (40, 140))) is False
    # A slightly better score cannot excuse a range that now misses every calm stock.
    assert verdict(*rows((first, second), (.2, .3), 101, (95, 105), (99.9, 100.1))) is False


def test_equally_distant_coverage_ties_whichever_side_it_falls():
    from research.forecast import development

    inside_70, inside_90 = dict(n=10, below=2, above=1, coverage=.7), dict(n=10, below=0, above=1, coverage=.9)
    for blend, scaled in ((inside_70, inside_90), (inside_90, inside_70)):
        block = dict(matched=10, ranges=dict(
            n=10, by_date={"2021-09-17": .1, "2021-12-17": .1},
            by_volatility=dict(unknown=dict(blend=blend, scaled=scaled)),
            sensitivity=dict(positive_without_any_date=True, positive_without_any_issuer=True)))
        assert development._range_screen([block, block]) is True


def test_favorable_blocks_cannot_hide_a_single_date_or_issuer_driver():
    from research.forecast import development
    rows = [pair("A", 110, 110, .82), pair("B", 94, 110, .82, cut="2021-06-18")]
    block = metrics.development_summary(rows)
    assert block["models"]["half"]["mape"] < block["models"]["incumbent"]["mape"]
    assert development.decision([block, block])["half_beats_incumbent"] is False


def test_probability_screen_compares_clipping_only_when_it_changes_the_order():
    from research.forecast import development
    def score(loss):
        return dict(brier=loss, by_date=dict.fromkeys(range(4), loss), review=dict(pending=0, unavailable=0),
                    reliability=[dict(n=32, predicted=.5, observed=.5)])

    orders = dict(raw=.7, capped=.7, factor=.5, volatility=.6, blend=.7)
    scores = dict(reference=score(.25), factor=score(.23), raw=score(.18), capped=score(.20))
    block = dict(matched=32, dates={k: dict(n=8, extra_vs_incumbent=dict(up=1)) for k in range(4)},
                 probability=scores, by_volatility=dict(
                     quiet=dict(ordering=orders), active=dict(ordering=dict(orders, capped=.55))),
                 sensitivity=dict(positive_without_any_date=True, positive_without_any_issuer=True),
                 models={k: dict(mape=m, return_mae=m, median_ape=m) for k,m in
                         (("flat", .3), ("incumbent", .2), ("half", .1))})
    assert development.decision([block, block])["probability_supported"]
    for key, change in (
        ("raw", dict(brier=None)),
        ("raw", dict(reliability=[])),
        ("reference", dict(reliability=[dict(n=31, predicted=.5, observed=.5)])),
        ("factor", dict(by_date=dict.fromkeys(range(1, 5), .23))),
    ):
        incomplete = deepcopy(block)
        incomplete["probability"][key].update(change)
        assert development.decision([block, incomplete])["probability_supported"] is None
    scores["raw"]["review"]["pending"] = 1
    assert development.decision([block, block])["probability_supported"] is None
    scores["raw"]["review"]["pending"] = 0
    scores["raw"]["reliability"][0]["observed"] = .95
    assert not development.decision([block, block])["probability_supported"]


def test_development_compares_feedback_and_window_controls_on_matched_rows():
    from research.forecast import development
    study = development.run(None)
    for block in study["blocks"]:
        for key in ("feedback_vs_historical_bias", "window_midpoint_vs_recent"):
            comparison = block["windows"][key]
            assert comparison["n"] == block["matched"]
            assert comparison["model"]["return_mae"] is not None
            assert comparison["control"]["return_mae"] is not None


def test_window_and_removal_screens_cannot_hide_a_weaker_control_or_missing_coverage():
    from research.forecast import development
    blocks = development.run(None)["blocks"]
    for block in blocks:
        for result in block["windows"].values():
            result["model"].update(mape=.1, return_mae=.1)
            result["control"].update(mape=.2, return_mae=.1)
            result["sensitivity"].update(positive_without_any_date=True, positive_without_any_issuer=True)
        block["models"]["omit_tree"].update(mape=.01, return_mae=.01, sensitivity=result["sensitivity"])
    verdict = development.decision(blocks)
    assert verdict["window_midpoint"] and verdict["feedback"] and verdict["omissions"]["omit_tree"]
    blocks[1]["windows"]["window_midpoint_vs_recent"]["control"]["mape"] = .09
    blocks[0]["models"]["omit_tree"]["return_mae"] = .99
    blocks[1]["windows"]["feedback"]["n"] -= 1
    verdict = development.decision(blocks)
    assert verdict["window_midpoint"] is False
    assert verdict["omissions"]["omit_tree"] is False
    assert verdict["feedback"] is None


def test_a_legacy_reconstruction_cannot_be_promoted_by_adding_identifiers():
    from research.forecast import development

    data = dict(dataset(), mode="reconstruction", purpose="development", identity_breaks={})
    for row in data["rows"]:
        row.update(instrument=row["symbol"], issuer=row["symbol"], observed_cut=row["cut"])
        data["identity_breaks"][row["symbol"]] = []
    for o in data["outcomes"]:
        o["observed_end"] = o["end"]
    with pytest.raises(ValueError, match="as_of"):
        development.check_inputs(data)


def test_unsupported_group_cannot_change_a_supported_weight():
    from research.forecast import transfer

    def case(i, end):
        return dict(symbol=str(i), issuer=str(i), end=end, price=100., actual=110. if i < 5 else 30.,
                    predictions={"blend": {"point": 110.}},
                    stages=dict(volatility=(.14 if i < 5 else 1.5), sessions=63))

    history = [case(i, day) for day in range(6) for i in range(6)]
    point = dict(volatility=.14, reference=.12, blend=1.1, capped=1.09, sessions=63)
    baseline, = transfer.window(history, [dict(price=100.)], [point])
    assert baseline["supported"]
    assert baseline["weighted"] == pytest.approx(110)
    for r in history:
        if r["issuer"] == "5":
            r["actual"] = 200
    assert transfer.window(history, [dict(price=100.)], [point])[0]["weighted"] == baseline["weighted"]


def test_unchanged_training_volatility_cannot_hide_a_shift_in_settled_outcomes():
    from research.forecast import transfer
    history = [dict(symbol=str(i), issuer=str(i), end=end, price=100., actual=110. if end < 3 else 50.,
                    predictions={"blend": {"point": 110.}, "incumbent": {"point": 90.}},
                    stages=dict(volatility=.3, sessions=63)) for end in range(6) for i in range(5)]
    point = dict(volatility=.3, blend=1.1, capped=.9, sessions=63)
    result, = transfer.window(history, [dict(price=100.)], [point])
    assert result["supported"] is False
    assert result["support"]["stability"]["stable"] is False
    assert result["support"]["stability"]["recent"]["gross"] == [.5, .5]
    assert result["weighted"] == result["fixed_equal"] == 90
    for row in history:
        row["actual"] = 110.
    stable, = transfer.window(history, [dict(price=100.)], [point])
    assert stable["supported"]
    assert stable["support"]["stability"]["stable"]


def test_support_floor_uses_earlier_unstable_periods_not_test_outcomes():
    from research.forecast import transfer
    history = [dict(symbol=str(i), issuer=str(i), end=end, price=100., actual=50. if 2 <= end < 4 else 110.,
                    predictions={"blend": {"point": 110.}}, stages=dict(volatility=.3, sessions=63))
               for end in range(8) for i in range(5)]
    point = dict(volatility=.3, blend=1.1, capped=.9, sessions=63)
    result, = transfer.window(history, [dict(price=100.)], [point])
    assert result["support"]["stability"]["stable"]
    assert result["support"]["minimum"] == 6
    assert not result["supported"]


def test_training_extension_holds_underlying_points_and_control_dates_fixed():
    data = dataset()
    cuts = ["2024-03-18", "2024-06-18"]
    source = experiment.evaluate(data, cuts, development=True)
    for row in data["rows"]:
        row["extension"] = row["symbol"] == "EXAMPLE-08"
    changed = experiment.evaluate(data, cuts, development=True)
    assert len(changed["cases"]) == 14
    assert changed["summary"]["models"]["half"]["scored"] == 14
    targets = [r for r in source["cases"] if r["symbol"] != "EXAMPLE-08"]
    for a, b in zip(targets, changed["cases"], strict=True):
        assert a["symbol"] == b["symbol"]
        assert a["predictions"]["blend"] == b["predictions"]["blend"]
        assert b["transfer"]["original"]["issuers"] == 7
        assert b["transfer"]["issuers"] == 8
        assert b["transfer"]["original"]["fixed_reference"] == b["transfer"]["fixed_reference"]
        assert b["transfer"]["original"]["ends"] == b["transfer"]["ends"]
        assert b["transfer"]["validation"]["equal"] > 0


def test_training_only_roles_are_permanent_across_share_classes_and_dates():
    data = dataset()
    for row in data["rows"]:
        row["issuer"] = "one-company"
        row["extension"] = row["symbol"] == "EXAMPLE-08"
    with pytest.raises(ValueError, match="role"):
        experiment.evaluate(data, ["2024-03-18"], development=True)
    for row in data["rows"]:
        row["extension"] = True
    with pytest.raises(ValueError, match="target"):
        experiment.evaluate(data, ["2024-03-18"], development=True)


def test_transfer_reports_prediction_error_of_the_weighted_validation_not_just_the_fit():
    from research.forecast import development
    results = development.run(None)["comparison"]["transfer"]
    assert results["validation"]["dates"] == 8
    assert results["validation"]["equal_mae"] >= 0
    assert results["validation"]["weighted_mae"] >= 0


def test_transfer_discloses_outcome_shift_and_paired_fallback_losses_in_each_block():
    from research.forecast import development
    report = development.run(None)
    for block in report["blocks"]:
        result = block["transfer"]
        assert sum(g["n"] for g in result["groups"].values()) == result["n"]
        for group in result["groups"].values():
            assert group["gross_quartiles"][0] <= group["gross_quartiles"][2]
            assert group["weighted_mape_delta"] is not None
        assert result["unsupported_share"] == result["unsupported"] / result["n"]
        assert "return_mae" in result["fallback"]["model"]
        if not result["unsupported"]:
            assert result["models"]["flat_fallback"] == result["models"]["weighted"]
    assert report["decision"]["unchanged_fallback"] in (True, False, None)


def test_scenario_changes_reconcile_in_both_orders_and_require_repeated_evidence():
    from research.forecast import development
    report = development.run(None)
    for block in report["blocks"]:
        pool = block["scenarios"]["pool"]
        for name in ("quartile", "forest"):
            alternative = block["scenarios"][name]
            assert alternative["n"] == pool["n"]
            for loss in ("mape", "return_mae"):
                changes = alternative["attribution"][loss]
                total = pool["median"][loss] - alternative["inverse"][loss]
                assert changes["median_in_pool"] + changes["model_at_inverse"] == pytest.approx(total)
                assert changes["model_at_median"] + changes["median_in_model"] == pytest.approx(total)
                assert changes["interaction"] == pytest.approx(changes["median_in_model"] -
                                                               changes["median_in_pool"])
    assert report["decision"]["scenarios"]["forest"]["downside"] is None
    for block in report["blocks"]:
        block["scenarios"]["forest"]["crps"] = 0.
    assert development.decision(report["blocks"])["scenarios"]["forest"]["distribution"]
    report["blocks"][1]["scenarios"]["forest"]["crps"] = 1.
    assert not development.decision(report["blocks"])["scenarios"]["forest"]["distribution"]
