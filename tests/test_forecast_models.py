"""Fictional, outcome-free signal rows at the public model boundary."""

import json

import pytest

from research.forecast import models
from research.forecast.models import predict


def signal(price=100, **features):
    return dict(symbol="SYN", cut="2025-12-18", end="2026-03-31", price=price,
                features=features, evidence=[], reason=None)


def observation(y, **features):
    return dict(signal(**features), cut="2024-12-18", end="2025-03-31", y=y)


def test_constant_label():
    train = [observation(.1, mom=i, margin=i / 100) for i in range(20)]
    forecasts = predict(train, [signal(mom=1), signal(50, margin=.1)], [])
    assert [row["flat"]["point"] for row in forecasts] == [100, 50]
    for model in ("technical", "sec", "combined"):
        assert [row[model]["point"] for row in forecasts] == pytest.approx([110, 55])


def test_controls_use_distinct_fields_and_unscaled_missing_flags():
    # Orthogonal momentum and missingness have variances 1 and 1/4 respectively.
    train = [observation(.1 * x + .05 * sign, mom=x, margin=1 if sign < 0 else None)
             for x in (-1, 1) for sign in (-1, 1)]
    row, = predict(train, [signal(mom=100, margin=None)], [])
    assert row["technical"]["point"] == pytest.approx(109.2592592593)
    assert row["sec"]["point"] == pytest.approx(103.7878787879)
    assert row["combined"]["point"] == pytest.approx(113.0471380471)


def settled():
    dates = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30"]
    return [dict(symbol=f"F{i}", end=day, status="resolved", price=100, actual=actual,
                 predictions={"combined": {"point": 100}})
            for day in dates for i, actual in enumerate([80, 90, 100, 110, 130])]


def test_calibration_requires_past():
    train = [observation(0)]
    past = settled()
    for sparse in (past[:-1], past[:15] + [dict(c, symbol="G" + c["symbol"]) for c in past[:5]]):
        row, = predict(train, [signal()], sparse)
        result = row["combined"]
        assert result["n"] == len(sparse) and result["reason"]
        assert result["point"] == 100
        assert all(result[k] is None for k in ("probability", "bear", "base", "bull"))
    row, = predict(train, [signal(50)], past)
    assert row["combined"] == dict(point=50, probability=.4, bear=40, base=50,
                                   bull=65, n=20, reason=None, direction="flat",
                                   probability_call="down")
    assert row["sec"]["probability"] is None


def test_calls_use_the_point_and_strict_probability_threshold_independently():
    history = [dict(c, actual=120 if i < 10 else 80) for i, c in enumerate(settled())]
    row, = predict([observation(.1)], [signal()], history)
    assert row["combined"]["direction"] == "up"
    assert row["combined"]["probability"] == .5
    assert row["combined"]["probability_call"] == "down"
    assert row["flat"]["direction"] == "flat" and row["flat"]["probability_call"] is None
    assert row["ar"]["direction"] is None and row["ar"]["probability_call"] is None
    history[-1]["actual"] = 120
    row, = predict([observation(-.1)], [signal()], history)
    assert row["combined"]["direction"] == "down"
    assert row["combined"]["probability_call"] == "up"


def test_mutating_future_outcome_cannot_change_earlier_predictions():
    train, past = [observation(.1)], settled()
    test = [signal()]
    baseline = predict(train, test, past)
    future = dict(observation(-.6), end="2026-03-31")
    late = dict(past[0], available_at="2025-12-18T22:00:00Z")
    for actual in (1, 1000):
        future["y"] = actual / 100 - 1
        extra = [dict(past[0], actual=actual, end="2025-12-18"),
                 dict(late, actual=actual), dict(past[0], status="expired")]
        assert predict(train + [future], test, past + extra) == baseline


def test_training_and_calibration_require_real_utc_instants_before_cutoff():
    before = "2025-12-18T21:59:59.999999+00:00"
    deadline = "2025-12-18T22:00:00Z"
    train = [dict(observation(.1), available_at=before), dict(observation(-.5), available_at=deadline)]
    history = [dict(c, available_at=before) for c in settled()]
    history.append(dict(history[0], available_at=deadline))
    row, = predict(train, [signal()], history)
    assert row["combined"]["point"] == pytest.approx(110)
    assert row["combined"]["n"] == 20
    # A clock reading without a zone is not a UTC availability time.
    for record in (train[0], history[0]):
        record["available_at"] = "2025-12-18T21:00:00"
        with pytest.raises(ValueError):
            predict(train, [signal()], history)
        record["available_at"] = before


def test_raw_legacy_observations_support_only_the_four_controls():
    train = [dict(observation(.1), observed_cut="2024-12-17"),
             dict(observation(.3), observed_end="2025-03-28")]
    row, = predict(train, [signal()], [])
    assert row["flat"]["point"] == 100
    for name in ("technical", "sec", "combined"):
        assert row[name]["point"] == pytest.approx(120)
    for name in row.keys() - {"flat", "technical", "sec", "combined"}:
        assert row[name]["point"] is None and row[name]["reason"]

    history = [dict(c, predictions={"combined": {"point": 100}, "expanded": {"point": 100}})
               for c in settled()]
    history[0]["observed_end"] = "2024-12-30"
    row, = predict([observation(.1)], [signal()], history)
    assert row["combined"]["n"] == 20
    assert row["expanded"]["n"] == 19 and row["expanded"]["probability"] is None
    assert row["corrected"]["point"] is None


@pytest.mark.parametrize("family", ["fund", "tech", "macro", "text"])
def test_family_addition_and_ablation_isolate_the_signal(family):
    key = family + "_signal"
    train = [observation(.1 * x, **{key: x, "mom": 0, "unrelated": x}) for x in (-1, 1)]
    row, = predict(train, [signal(**{key: 1, "mom": 0, "unrelated": -1})], [])
    assert row["combined"]["point"] == row["without_" + family]["point"] == 100
    assert row["plus_" + family]["point"] == row["expanded"]["point"] == pytest.approx(109.259259)
    absent = "text" if family != "text" else "macro"
    assert row["plus_" + absent]["point"] is None and row["plus_" + absent]["reason"]


def test_tree_learns_nonlinear_residuals_deterministically():
    train = [observation(.2 if x else -.2, tech_draw=x) for x in [-1, 0, 0, 1] * 10]
    test = [signal(tech_draw=x) for x in [-1, 0, 1]]
    forecasts = predict(train, test, [])
    assert forecasts == predict(train, test, [])
    assert [r["expanded"]["point"] for r in forecasts] == pytest.approx([100] * 3)
    left, middle, right = [r["tree"]["point"] for r in forecasts]
    assert 115 < left < 120 and 80 < middle < 85 and left == pytest.approx(right)


def test_ar_learns_lag_order_without_imputing_missing_months():
    train = [observation(.1 * x, lag1=x, lag2=-x, lag3=0, lag4=0, mom=x)
             for x in [-1, 1] * 10] + [observation(.6, lag1=1)]
    test = [signal(lag1=x, lag2=-x, lag3=0, lag4=0, mom=0) for x in (-1, 1)]
    low, high, missing = predict(train, test + [signal(lag1=1)], [])
    assert low["ar"]["point"] < 91 and high["ar"]["point"] > 109
    assert missing["ar"]["point"] is None and missing["ar"]["reason"]


def test_corrected_uses_only_prior_combined_errors_and_needs_own_calibration():
    train = [observation(.1)]
    history = [dict(c, actual=90) for c in settled()]
    row, = predict(train, [signal()], history)
    assert row["combined"]["point"] == pytest.approx(110)
    assert row["corrected"]["point"] == pytest.approx(99)
    assert row["corrected"]["n"] == 0 and row["corrected"]["probability"] is None
    assert predict(train, [signal()], history[:-1])[0]["corrected"]["point"] is None


def test_window_counts_use_only_successful_fits_and_each_models_own_residuals():
    details = {}
    history = settled() + [dict(settled()[0], end="2024-09-30", predictions={"combined": {"point": None}})]
    models.forecast_window([observation(.1, lag1=1)], [signal()], history, details=details)
    empty = dict(training=0, earliest=None, latest=None, calibration=0)
    assert details["combined"] == dict(training=1, earliest="2025-03-31", latest="2025-03-31", calibration=20)
    assert details["corrected"] == dict(training=20, earliest="2024-12-31", latest="2025-09-30", calibration=0)
    assert details["ar"] == details["plus_fund"] == details["without_text"] == empty


def test_blend_never_reweights_an_incomplete_row():
    train = [observation(.2 * x, lag1=x, lag2=0, lag3=0, lag4=0, fund_x=x)
             for x in [-1, 1] * 10]
    test = [signal(lag1=-1, lag2=0, lag3=0, lag4=0, fund_x=1), signal(fund_x=1)]
    row, incomplete = predict(train, test, [])
    points = [row[k]["point"] for k in ("expanded", "tree", "ar")]
    assert row["blend"]["point"] == pytest.approx(50 + sum(points) / 6)
    assert incomplete["blend"]["point"] is None and incomplete["blend"]["reason"]


def test_manifest_describes_every_arm_and_is_detached_from_fits():
    row, = predict([observation(.1)], [signal()], [])
    spec = models.manifest()
    assert set(spec["models"]) == set(row)
    assert spec["numpy"] and spec["version"]
    assert json.loads(json.dumps([spec, row], allow_nan=False)) == [spec, row]
    spec["models"]["blend"]["weights"]["tree"] = 1
    assert models.manifest()["models"]["blend"]["weights"]["tree"] == 1 / 6


def test_cold_start_and_ineligible_rows_keep_every_arm_visible():
    rejected = dict(signal(None), reason="No eligible close")
    valid, missing = predict([], [signal(), rejected], [])
    assert valid["flat"]["point"] == 100
    for name in models.manifest()["models"]:
        assert missing[name]["point"] is None and missing[name]["reason"]
        if name != "flat":
            assert valid[name]["point"] is None and valid[name]["reason"]
    json.dumps([valid, missing], allow_nan=False)


def test_unrepresentable_price_does_not_invalidate_other_outputs():
    history = [dict(c, predictions={"flat": {"point": 100}}) for c in settled()]
    row, normal = predict([observation(.5)], [signal(1.6e308), signal()], history)
    assert row["combined"]["point"] is None and row["combined"]["reason"]
    assert row["combined"].get("failed") is True
    assert normal["combined"]["point"] == pytest.approx(135)
    assert "failed" not in normal["combined"]
    assert row["flat"]["point"] == 1.6e308
    assert row["flat"]["probability"] == .4
    assert row["flat"]["bull"] is None and row["flat"]["reason"]
    assert "failed" not in row["flat"]
    json.dumps(row, allow_nan=False)


def test_solver_failure_withholds_dependent_arms_but_preserves_independent_points(monkeypatch):
    import numpy as np

    def singular(*args):
        raise np.linalg.LinAlgError("Singular matrix")

    monkeypatch.setattr(np.linalg, "solve", singular)
    row, = predict([observation(.1)], [signal()], settled())
    assert row["flat"]["point"] == 100
    assert row["tree"]["point"] == pytest.approx(110)
    failed = {"technical", "sec", "combined", "expanded", "corrected", "blend"}
    assert {name for name, result in row.items() if result.get("failed") is True} == failed
    for name in failed:
        assert row[name]["point"] is None and row[name]["reason"]
        assert row[name]["direction"] is row[name]["probability_call"] is None
    assert row["ar"]["point"] is None and "failed" not in row["ar"]
    json.dumps(row, allow_nan=False)


def test_nonfinite_solver_output_is_not_missing_lag_history(monkeypatch):
    import numpy as np

    monkeypatch.setattr(np.linalg, "solve", lambda a, b: np.full_like(b, np.nan))
    lags = dict(lag1=1, lag2=0, lag3=0, lag4=0)
    train = [observation(y, **lags) for y in (.1, -.1)]
    row, = predict(train, [signal(**lags)], settled())
    for name in ("ar", "blend", "combined", "corrected"):
        assert row[name]["point"] is None and row[name].get("failed") is True
    assert row["tree"]["point"] == 100
