import pytest


def prediction(point, probability=None, band=(None, None, None), reason=None):
    bear, base, bull = band
    return dict(point=point, probability=probability, bear=bear, base=base,
                bull=bull, n=24 if probability is not None else 0, reason=reason)


def case(symbol="ALFA", actual=80, point=90, **changes):
    row = dict(symbol=symbol, cut="2025-03-18", end="2025-06-30", price=100,
               actual=actual, status="resolved", reason=None,
               predictions={"trial": prediction(point)})
    return row | changes


def test_errors_keep_the_sign_and_distinguish_price_from_return_error():
    from research.forecast.metrics import errors

    assert errors(case(), "trial") == {
        "dollars": 10, "percentage": .125, "return_error": .10,
    }
    assert errors(case(actual=125, point=110), "trial") == {
        "dollars": -15, "percentage": -.12, "return_error": -.15,
    }


def test_only_resolved_positive_prices_are_scorable_even_with_a_late_label():
    from research.forecast.metrics import errors

    for row in (case(status="expired"), case(status="pending", actual=None),
                case(status="abstained"), case(status="failed"), case(status="missing"),
                case(price=None), case(price=0), case(actual=0), case(point=None),
                case(point=-1), case(predictions={})):
        assert errors(row, "trial") == dict(dollars=None, percentage=None, return_error=None)


def test_statuses_partition_all_attempts_for_each_model_and_cut():
    from research.forecast.metrics import summarize

    rows = [
        case(), case("BETA", status="expired", reason="late"),
        case("GAMMA", status="pending", actual=None),
        case("DELTA", status="missing", price=None, reason="no close"),
        case("ETA", predictions={"trial": prediction(None, reason="short history")}),
        case("ZETA", predictions={"flat": prediction(100)}),
        case("THETA", status="failed", reason="interrupted"),
        case("IOTA", status="abstained", reason="identity break"),
    ]
    report = summarize(rows)
    score = report["models"]["trial"]
    assert score["attempted"] == 8
    assert score["coverage"] == .125
    assert [score[k] for k in ("scored", "expired", "pending", "missing", "failed", "abstained")] == [
        1, 1, 1, 1, 2, 2,
    ]
    assert score["reasons"]["abstained"] == {"short history": 1, "identity break": 1}
    assert score["reasons"]["expired"] == {"late": 1}
    assert report["periods"]["2025-03-18"]["flat"]["attempted"] == 8
    assert report["periods"]["2025-03-18"]["flat"]["scored"] == 1


def test_fit_failures_score_separately_from_unmarked_v1_abstentions(monkeypatch):
    import numpy as np

    from research.forecast.metrics import summarize
    from research.forecast.models import predict

    def singular(*args):
        raise np.linalg.LinAlgError("Singular matrix")

    monkeypatch.setattr(np.linalg, "solve", singular)
    train = [dict(end="2024-12-31", features={}, y=.1)]
    forecasts, = predict(train, [dict(cut="2025-03-18", price=100, features={})], [])
    legacy = {"combined": prediction(None, reason="Numerical fit failed")}
    report = summarize([
        case(predictions=forecasts),
        case("BETA", predictions=legacy),
        case("GAMMA", predictions=forecasts, status="pending", actual=None),
    ])
    for scores in (report["models"], report["periods"]["2025-03-18"]):
        combined = scores["combined"]
        assert combined["reasons"]["failed"] == {"Numerical fit failed": 1}
        assert combined["reasons"]["abstained"] == {"Numerical fit failed": 1}
        assert combined["pending"] == 1
        assert scores["corrected"]["reasons"]["failed"]["Combined fit unavailable"] == 1
        assert scores["blend"]["reasons"]["failed"]["Blend component unavailable"] == 1
        assert scores["ar"]["abstained"] == 1
        assert scores["tree"]["scored"] == 1


def test_price_errors_and_strict_hypotheses_ignore_pending_rows():
    from research.forecast.metrics import summarize

    score = summarize([case(actual=80, point=88), case("BETA", 200, 160),
                       case("C", 100, 100), case("D", status="pending")])["models"]["trial"]
    assert score["mean_dollars"] == pytest.approx(-32 / 3)
    assert score["mae_dollars"] == 16
    assert score["bias"] == pytest.approx(-.1 / 3)
    assert score["mean_return_error"] == pytest.approx(-.32 / 3)
    assert score["mape"] == pytest.approx(.1)
    assert score["median_ape"] == .10
    assert score["within10"] == pytest.approx(2 / 3)
    assert score["hypotheses"]["mape"] == {"below": .15, "met": True}
    assert score["hypotheses"]["within10"] == {"above": .55, "met": True}
    pending = summarize([case(status="pending")])["models"]["trial"]
    assert pending["mape"] is pending["within10"] is pending["hypotheses"]["mape"]["met"] is None


def test_flat_is_not_a_direction_and_downside_uses_only_declines():
    from research.forecast.metrics import summarize

    report = summarize([
        case(), case("B", 80, 100), case("C", 80, 120), case("D", 100, 100),
        case("E", 125, 115, cut="2025-06-18", end="2025-09-30"),
    ])
    score = report["models"]["trial"]
    assert score["confusion"]["down"] == {"down": 1, "flat": 1, "up": 1}
    assert score["confusion"]["flat"]["flat"] == 1
    assert score["direction"] == .5
    assert score["predicted_up"] == .4
    assert score["observed_up"] == .2
    assert score["down_recall"] == score["false_bull"] == pytest.approx(1 / 3)
    assert score["up_recall"] == 1
    assert score["balanced_accuracy"] == pytest.approx(2 / 3)
    assert score["down_mape"] == score["down_bias"] == pytest.approx(.875 / 3)
    assert score["hypotheses"]["direction"] == {"above": .60, "met": False}
    rising = report["periods"]["2025-06-18"]["trial"]
    assert rising["balanced_accuracy"] is rising["down_recall"] is rising["false_bull"] is None
    assert rising["down_bias"] is rising["down_mape"] is None
    assert summarize([case(actual=100, point=100)])["models"]["trial"]["direction"] is None


def test_probability_and_interval_use_their_own_samples_and_include_endpoints():
    from research.forecast.metrics import summarize

    rows = [
        case(predictions={"trial": prediction(110, .5, (80, 95, 120))}),
        case("B", 120, predictions={"trial": prediction(90, .8)}),
        case("C", 100, predictions={"trial": prediction(100, 1, (110, 120, 130))}),
        case("D", predictions={"trial": prediction(90, None, (75, 78, 80))}),
        case("E", predictions={"trial": prediction(90, 1.1, (90, 85, 95))}),
    ]
    score = summarize(rows)["models"]["trial"]
    assert score["scored"] == 5
    assert score["probability_n"] == 3
    assert score["probability_up"] == pytest.approx(2 / 3)
    assert score["probability_accuracy"] == pytest.approx(2 / 3)
    assert score["probability_disagreements"] == 3
    assert score["brier"] == pytest.approx(.43)
    assert score["reliability"][-1] == {
        "lower": .8, "upper": 1, "count": 2, "mean_probability": .9, "hit_rate": .5,
    }
    assert score["interval_n"] == 3
    assert score["interval_coverage"] == pytest.approx(2 / 3)
    assert score["interval_width"] == pytest.approx(65 / 3)
    sparse = summarize([case()])["models"]["trial"]
    assert sparse["brier"] is sparse["probability_accuracy"] is sparse["interval_coverage"] is None
    assert sparse["reliability"] == []


def paired(symbol="ALFA", actual=80, point=90, combined=110, p=.2, baseline_p=.8, **changes):
    return case(symbol, actual, predictions={
        "trial": prediction(point, p), "flat": prediction(100),
        "combined": prediction(combined, baseline_p),
    }, **changes)


def test_each_control_gets_its_own_intersection_and_fixed_market_conditions():
    from research.forecast.metrics import summarize

    rows = [
        paired(), paired("B", 110, 100, 110, p=None),
        paired("C", 50, None), paired("D", 80, 80, None),
        paired("E", 125, 125, 105, .8, .6, cut="2025-06-18", end="2025-09-30"),
    ]
    report = summarize(rows)
    comparisons = report["matched"]["trial"]
    flat, combined = comparisons["flat"], comparisons["combined"]
    assert flat["n"] == 4
    assert (flat["wins"], flat["losses"], flat["ties"]) == (3, 0, 1)
    assert combined["n"] == 3
    assert combined["model"]["mape"] == pytest.approx((.125 + 1 / 11) / 3)
    assert combined["control"]["mape"] == pytest.approx((.375 + .16) / 3)
    assert combined["probability_n"] == 2
    assert combined["model"]["brier"] == pytest.approx(.04)
    assert combined["control"]["brier"] == pytest.approx(.40)
    assert combined["periods"]["2025-03-18"]["losses"] == 1
    assert combined["conditions"]["falling"]["n"] == 2
    assert combined["conditions"]["rising"]["mape_gain"] == pytest.approx(.16)
    assert report["models"]["trial"]["coverage"] == .8


def test_uncertainty_counts_matched_dates_not_simultaneous_issuers():
    from research.forecast.metrics import summarize

    rows = [paired(f"F{i}") for i in range(30)]
    single = summarize(rows)["matched"]["trial"]["flat"]["uncertainty"]
    assert single["dates"] == 1
    assert single["standard_error"] is None
    assert single["status"] == "insufficient independent periods"
    # Three block gains of +.125, one of -.125, regardless of the first block's size.
    rows += [
        paired(cut="2025-06-18", end="2025-09-30"),
        paired(cut="2025-09-18", end="2025-12-31"),
        paired(point=110, cut="2025-12-18", end="2026-03-31"),
        paired(status="pending", cut="2026-03-18", end="2026-06-30"),
    ]
    blocks = summarize(rows)["matched"]["trial"]["flat"]["uncertainty"]
    assert blocks["dates"] == 4
    assert blocks["mean_gain"] == .0625
    assert blocks["standard_error"] == pytest.approx(.0625)


def test_promising_requires_all_matched_checks_and_cannot_hide_failures():
    from research.forecast.metrics import summarize

    def promising(*rows):
        return summarize(list(rows))["models"]["trial"]["promising"]

    assert promising(paired())
    assert promising(paired(p=.8))  # Brier tie
    assert not promising(paired(p=.9))
    assert not promising(paired(p=None))
    assert not promising(paired(combined=95))  # recall tie
    assert not promising(paired(point=60))  # flat MAPE tie
    assert not promising(paired(actual=120, point=120))  # no declines
    assert not promising(paired(), paired("B", point=None))
    assert not promising(paired(), paired("B", p=None))
    assert not promising(paired(), paired("B", actual=125, point=90, combined=125))
    no_flat = paired()
    del no_flat["predictions"]["flat"]
    assert not promising(no_flat)
    assert not summarize([paired()])["models"]["combined"]["promising"]


def test_learning_links_worst_misses_and_regressions_without_inventing_causes():
    from research.forecast.metrics import summarize

    learning = summarize([
        paired(point=120, combined=80), paired("B", point=85, combined=80),
        paired("C", point=81, attributions={"trial": {"cause": "timing", "reference": "audit-7"}}),
        paired("D", point=125, status="expired"), paired("E", point=80),
    ])["learning"]
    assert learning["counts"]["trial"] == {"unresolved": 2, "timing": 1}
    examples = {r["cause"]: r for r in learning["exemplars"] if r["model"] == "trial"}
    assert examples["unresolved"]["symbol"] == "ALFA"
    assert examples["unresolved"]["percentage"] == .5
    assert examples["timing"]["reference"] == "audit-7"
    losses = [r for r in learning["regressions"] if r["model"] == "trial"]
    assert [(r["symbol"], r["control"]) for r in losses] == [
        ("ALFA", "flat"), ("ALFA", "combined"), ("B", "combined"),
    ]
    assert losses[0]["cut"] == "2025-03-18"
    assert losses[0]["end"] == "2025-06-30"
    assert losses[0]["mape_gain"] == -.25
    assert any(p["cause"] == "timing" and p["version"] == 1 for p in learning["proposals"])


def test_all_abstention_window_keeps_the_required_controls_visible():
    from research.forecast.metrics import summarize

    report = summarize([case(predictions={}, status="abstained", reason="No training window")])
    for model in ("flat", "technical", "sec", "combined"):
        assert report["models"][model]["abstained"] == 1
        assert report["periods"]["2025-03-18"][model]["coverage"] == 0
    assert summarize([])["models"] == {}


def test_unverified_endpoint_only_scores_the_compatibility_controls():
    from research.forecast.metrics import summarize
    case = dict(symbol="AAA", cut="2026-06-18", end="2026-09-30", actual=80, price=100,
                status="resolved",reason=None,challenger_eligible=False,
                challenger_reason="Missing scheduled close",
                predictions={m:dict(point=90) for m in ("combined","flat","tree")})
    result=summarize([case])["models"]
    assert result["tree"]["scored"]==0 and result["tree"]["missing"]==1
    assert result["combined"]["scored"]==1
