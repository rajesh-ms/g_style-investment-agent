from copy import deepcopy

import pytest

from research.forecast.example import dataset


CONTROLS = {"flat", "technical", "sec", "combined"}


def test_documented_miss_is_joined_after_prediction_and_only_for_its_model():
    from research.forecast.experiment import evaluate

    data = dataset()
    outcome = data["outcomes"][0]
    before = evaluate(data, [outcome["cut"]])
    outcome["attributions"] = {"flat": {"cause": "timing", "reference": "audit-7"}}
    result = evaluate(data, [outcome["cut"]])
    assert result["cases"][0]["predictions"] == before["cases"][0]["predictions"]
    learning = result["summary"]["learning"]
    assert learning["counts"]["flat"]["timing"] == 1
    assert any(item["reference"] == "audit-7" for item in learning["exemplars"])


def test_fallback_target_marks_case_without_changing_predictions_before_settlement():
    from research.forecast.experiment import evaluate

    data = dataset()
    cut = "2026-06-18"
    cuts = [cut, "2026-09-18"]
    baseline = evaluate(data, cuts)
    outcome = next(o for o in data["outcomes"] if o["cut"] == cut)
    outcome["observed_end"] = "2026-09-29"
    result = evaluate(data, cuts)
    case = result["cases"][0]
    assert [r["predictions"] for r in result["cases"]] == [
        r["predictions"] for r in baseline["cases"]]
    assert case["challenger_eligible"] is False and case["challenger_reason"]
    assert result["cases"][1]["challenger_eligible"] is True
    assert result["cases"][1]["challenger_reason"] is None
    for control in CONTROLS:
        assert result["summary"]["models"][control] == baseline["summary"]["models"][control]


@pytest.mark.parametrize("endpoint", ["start", "end"])
def test_legacy_labels_never_enter_challenger_fits_or_calibration(endpoint):
    from research.forecast.experiment import evaluate

    data = dataset()
    cut = "2026-06-18"
    # Early enough for the bad label to affect later combined residuals, too.
    source = "2021-03-18"
    row = next(r for r in data["rows"] if r["cut"] == source)
    outcome = next(o for o in data["outcomes"] if o["cut"] == source)
    if endpoint == "start":
        row["observed_cut"] = "2021-03-17"
    else:
        outcome["observed_end"] = "2021-06-29"
    original = evaluate(data, [cut])
    outcome["actual"] *= 2
    changed = evaluate(data, [cut])
    before = original["cases"][0]["predictions"]
    after = changed["cases"][0]["predictions"]
    assert before["combined"]["point"] != after["combined"]["point"]
    assert before["corrected"]["point"] is not None
    assert before["expanded"]["n"] == before["combined"]["n"] - 1
    for name in before.keys() - CONTROLS:
        assert before[name] == after[name], name
    # The strict path should be equivalent to never receiving the fallback.
    data["outcomes"].remove(outcome)
    strict = evaluate(data, [cut])["cases"][0]["predictions"]
    for name in before.keys() - CONTROLS:
        assert before[name] == strict[name], name


def test_fallback_start_is_for_controls_only():
    from research.forecast.experiment import evaluate

    data = dataset()
    cut = "2026-06-18"
    baseline = evaluate(data, [cut])["cases"][0]
    row = next(r for r in data["rows"] if r["cut"] == cut)
    row["observed_cut"] = "2026-06-17"
    result = evaluate(data, [cut])
    case = result["cases"][0]
    assert case["status"] == "resolved"
    for name, forecast in case["predictions"].items():
        if name in CONTROLS:
            assert forecast == baseline["predictions"][name]
        else:
            assert forecast["point"] is None and forecast["reason"]
    assert case["challenger_eligible"] is False and case["challenger_reason"]
    assert result["summary"]["models"]["combined"]["scored"] == 8
    assert result["summary"]["matched"]["expanded"]["combined"]["n"] == 7


def test_cold_start_keeps_flat_and_reports_all_other_arms_as_unavailable():
    from research.forecast.experiment import evaluate

    data = dataset()
    first = data["rows"][0]
    data["rows"][1]["reason"] = "Missing filing"
    result = evaluate(data, [first["cut"]])
    valid, rejected = result["cases"][:2]
    assert valid["status"] == "resolved" and valid["reason"] is None
    assert valid["predictions"]["flat"]["point"] == first["price"]
    assert result["summary"]["models"]["flat"]["scored"] == 7
    assert rejected["status"] == "abstained"
    for name in result["manifest"]["models"]:
        assert rejected["predictions"][name]["point"] is None
        assert rejected["predictions"][name]["reason"] == "Missing filing"
        if name != "flat":
            assert valid["predictions"][name]["point"] is None
            assert valid["predictions"][name]["reason"]
            assert result["summary"]["models"][name]["abstained"] == 8


def test_invalid_start_never_enters_training_even_when_an_outcome_exists():
    from research.forecast.experiment import evaluate

    data = dataset()
    first = data["rows"][0]
    first["price"] = 0
    result = evaluate(data, [first["cut"], "2020-09-18"])
    rejected = result["cases"][0]
    assert rejected["status"] == "abstained" and rejected["reason"]
    assert not rejected["challenger_eligible"]
    assert all(p["point"] is None and p["reason"] for p in rejected["predictions"].values())
    assert result["windows"][1]["training"] == result["windows"][1]["calibration"] == 7


def test_label_changes_only_score_and_not_earlier_fits():
    from research.forecast.experiment import evaluate
    data = dataset()
    cuts = ["2026-03-18", "2026-06-18", "2026-12-18"]
    before = evaluate(data, cuts)
    changed = deepcopy(data)
    for o in changed["outcomes"]:
        if o["cut"] == cuts[0]:
            o["actual"] *= 2
    after = evaluate(changed, cuts[:2])
    assert len(before["cases"]) == 24
    assert [r["predictions"] for r in before["cases"][:16]] == [r["predictions"] for r in after["cases"]]
    assert before["cases"][0]["errors"] != after["cases"][0]["errors"]
    assert before["summary"]["models"]["combined"]["pending"] == 8
    assert before["cases"][-1]["actual"] is None
    assert before["cases"][-1]["predictions"]["combined"]["bear"] > 0


def test_missing_and_withheld_are_not_dropped():
    from research.forecast.experiment import evaluate
    data = dataset()
    cut = "2026-06-18"
    data["outcomes"] = [o for o in data["outcomes"] if not (o["cut"] == cut and o["symbol"] == "EXAMPLE-01")]
    next(r for r in data["rows"] if r["cut"] == cut and r["symbol"] == "EXAMPLE-02")["reason"] = "Missing ratio"
    result = evaluate(data, [cut])
    assert result["summary"]["models"]["combined"]["abstained"] == 1
    assert result["summary"]["models"]["combined"]["missing"] == 1
    assert result["summary"]["models"]["combined"]["scored"] == 6
    with pytest.raises(ValueError):
        evaluate(data, ["2026-06-17"])
