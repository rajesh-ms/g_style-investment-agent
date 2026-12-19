from copy import deepcopy

import pytest

from research.forecast import archive, dates, experiment, models
from research.forecast.example import dataset


CONTROLS = {"flat", "technical", "sec", "combined"}


def revised_panel():
    from test_forecast_archive import receipt, reviewed

    data = reviewed()
    data.update(rows=[], sources=[], outcomes=[])
    for cut in ("2026-03-18", "2026-06-18", "2026-09-18", "2026-12-18"):
        stamp = cut + "T21:01:00Z"
        data["sources"].append(receipt(cut, "close", 100, cut, stamp, "USD", basis="as_traded"))
        data["rows"].append(dict(symbol="DEMO", cut=cut, end=dates.window(cut)["end"], price=100,
                                 source=cut, available_at=stamp, entered="2026-01-02",
                                 known_at="2026-01-02T12:00:00Z", features={}, evidence=[], reason=None))
    end = "2026-06-30"
    old = receipt("first", "close", 110, end, end + "T20:01:00Z", "USD", basis="as_traded")
    new = receipt("last", "close", 111, end, "2026-07-01T20:01:00Z", "USD", basis="as_traded",
                  revision=2, supersedes="first", retrieved_at="2026-10-01T12:00:00Z")
    data["sources"].extend([new, old])
    data["outcomes"].append(dict(symbol="DEMO", cut="2026-03-18", end=end, actual=111,
                                 source="last", available_at=new["retrieved_at"]))
    return data


def test_correction_scores_once_but_each_fit_uses_its_own_vintage():
    data = revised_panel()
    archive.validate(data)
    cuts = ["2026-03-18", "2026-09-18", "2026-12-18"]
    result = experiment.evaluate(data, cuts)
    june, september, december = result["cases"]
    assert june["actual"] == 111
    assert september["predictions"]["combined"]["point"] == pytest.approx(110)
    assert december["predictions"]["combined"]["point"] == pytest.approx(111)
    assert [c["predictions"]["flat"]["n"] for c in result["cases"]] == [0, 1, 1]
    assert [w["training"] for w in result["windows"]] == [0, 1, 1]
    frozen = experiment.evaluate(data, cuts[1:], holdout=True)
    assert frozen["cases"][1]["predictions"] == september["predictions"]


@pytest.mark.parametrize("retrieved, expected", [
    ("2026-08-01T12:00:00Z", 109),
    ("2026-09-20T12:00:00Z", 110),
])
def test_multiple_corrections_keep_the_last_complete_chain_before_cutoff(retrieved, expected):
    from test_forecast_archive import receipt

    data = revised_panel()
    data["sources"][-2:] = [
        data["sources"][-1],
        receipt("second", "close", 109, "2026-06-30", "2026-08-01T12:00:00Z", "USD",
                basis="as_traded", revision=2, supersedes="first", retrieved_at=retrieved),
        receipt("third", "close", 108, "2026-06-30", "2026-09-01T12:00:00Z", "USD",
                basis="as_traded", revision=3, supersedes="second",
                retrieved_at="2026-09-18T22:00:00Z" if expected == 109 else "2026-09-10T12:00:00Z"),
        receipt("last", "close", 111, "2026-06-30", "2026-10-01T12:00:00Z", "USD",
                basis="as_traded", revision=4, supersedes="third"),
    ]
    archive.validate(data)
    result = experiment.evaluate(data, ["2026-09-18"])
    assert result["cases"][0]["predictions"]["combined"]["point"] == pytest.approx(expected)
    assert result["windows"][0]["calibration"] == 1


def test_pre_window_detail_replay_preserves_original_join_and_fit():
    data = revised_panel()
    data["rows"] = data["rows"][:3]
    cuts = ["2026-06-18", "2026-09-18"]
    result = experiment.evaluate(data, cuts, legacy=True)
    assert result["cases"][0]["status"] == "pending"
    assert result["cases"][1]["predictions"]["combined"]["point"] is None
    assert result["windows"] == [dict(cut=cut, training=0, calibration=0, latest=None) for cut in cuts]
    experiment.verify_cases(data, cuts, result["cases"], legacy=True)
    with pytest.raises(ValueError):
        experiment.verify_cases(data, cuts, result["cases"])


def test_missing_target_uses_latest_known_outcome_intake_not_just_its_session():
    data = revised_panel()
    data["rows"] = data["rows"][:3]
    cuts = ["2026-06-18"]
    case, = experiment.evaluate(data, cuts)["cases"]
    assert case["status"] == "missing"
    experiment.verify_cases(data, cuts, [case])


def test_explicit_horizon_uses_only_receipts_already_retrieved():
    data = dict(revised_panel(), through="2026-09-18")
    data["outcomes"][0]["attributions"] = {"flat": {"cause": "model", "reference": "later"}}
    cuts = ["2026-03-18", "2026-06-18", "2026-12-18"]
    result = experiment.evaluate(data, cuts)
    june, september, future = result["cases"]
    assert june["actual"] == 110 and june["available_at"] == "2026-06-30T20:01:00Z"
    assert june["outcome_source"] == "first"
    assert "attributions" not in june
    assert september["status"] == "pending"
    assert future["predictions"]["combined"]["point"] == pytest.approx(110)
    experiment.verify_cases(data, cuts, result["cases"])


def test_reconstruction_with_unknown_outcome_time_keeps_only_mature_targets():
    data = dict(dataset(), mode="reconstruction", through="2020-06-30")
    for outcome in data["outcomes"]:
        outcome["available_at"] = None
    result = experiment.evaluate(data, ["2020-03-18", "2020-06-18", "2020-12-18"])
    assert [c["status"] for c in result["cases"][::8]] == ["resolved", "pending", "pending"]
    assert result["windows"][-1]["training"] == 8


def test_through_excludes_later_targets_and_their_notes_from_scoring_and_fits():
    data = dict(dataset(), through="2020-06-30")
    data["outcomes"][8]["attributions"] = {"flat": {"cause": "model", "reference": "later"}}
    cuts = ["2020-06-18", "2020-12-18"]
    result = experiment.evaluate(data, cuts)
    case = result["cases"][0]
    assert case["status"] == "pending" and case["actual"] is case["available_at"] is None
    assert "attributions" not in case
    assert result["windows"][1]["training"] == result["windows"][1]["calibration"] == 8
    experiment.verify_cases(data, cuts, result["cases"])


def test_windows_distinguish_available_history_from_fitted_and_calibration_samples():
    data = dataset()
    for row in data["rows"][:8]:
        row["observed_cut"] = "2020-03-17"
    for row in data["rows"][8:16]:
        row["features"]["lag2"] = None
    result = experiment.evaluate(data, ["2020-03-18", "2021-03-18"])
    cold, window = result["windows"]
    empty = dict(training=0, earliest=None, latest=None, calibration=0)
    assert all(detail == empty for detail in cold["models"].values())
    assert window["training"] == window["calibration"] == 24
    assert window["latest"] == "2020-12-31"
    arms = window["models"]
    assert arms.keys() == result["manifest"]["models"].keys()
    assert arms["flat"] == dict(empty, calibration=24)
    assert arms["combined"] == dict(training=24, earliest="2020-06-30", latest="2020-12-31", calibration=8)
    assert arms["expanded"] == dict(training=16, earliest="2020-09-30", latest="2020-12-31", calibration=0)
    assert arms["ar"] == dict(training=8, earliest="2020-12-31", latest="2020-12-31", calibration=0)
    assert arms["blend"] == arms["corrected"] == empty


def test_a_future_identity_break_invalidates_scoring_without_erasing_the_forecast():
    data = dict(dataset(), mode="reconstruction")
    cut = "2026-06-18"
    original = experiment.evaluate(data, [cut])["cases"][0]
    assert original["predictions"]["expanded"]["point"] is not None
    row = next(r for r in data["rows"] if experiment.case_key(r) == experiment.case_key(original))
    data["identity_breaks"] = {row["symbol"]: ["2026-07-01"]}
    row.update(reason="Security identity break", signal_reason=None)
    cases = experiment.evaluate(data, [cut])["cases"]
    experiment.verify_cases(data, [cut], cases)
    changed = cases[0]
    assert changed["predictions"] == original["predictions"]
    assert changed["status"] == "abstained" and changed["errors"]["expanded"]["dollars"] is None
    assert not changed["challenger_eligible"]


@pytest.mark.parametrize("mode, reason", [
    ("as_of", "Security identity break"), ("fictional", "Security identity break"),
    ("reconstruction", "Missing filing"),
])
def test_signal_override_cannot_erase_a_known_gap(mode, reason):
    data = dict(dataset(), mode=mode)
    row = data["rows"][0]
    row.update(reason=reason, signal_reason=None)
    case = experiment.evaluate(data, [row["cut"]])["cases"][0]
    assert all(p["point"] is None and p["reason"] == reason for p in case["predictions"].values())


def test_verify_cases_rejects_rescored_actual_without_refitting(monkeypatch):
    data = dataset()
    cuts = [data["rows"][0]["cut"]]
    cases = experiment.evaluate(data, cuts)["cases"]
    monkeypatch.setattr(models, "forecast_window", lambda *args: pytest.fail("Unexpected refit"))
    experiment.verify_cases(data, cuts, cases)

    cases[0]["actual"] = 1.0
    experiment.score(cases)
    with pytest.raises(ValueError):
        experiment.verify_cases(data, cuts, cases)


@pytest.fixture(scope="module")
def pending_forecast():
    data = dataset()
    cuts = ["2022-03-18"]
    data["rows"] = [r for r in data["rows"] if r["cut"] <= cuts[0]]
    data["outcomes"] = [o for o in data["outcomes"] if o["cut"] < cuts[0]]
    cases = experiment.evaluate(data, cuts)["cases"]
    assert cases[0]["status"] == "pending"
    experiment.verify_cases(data, cuts, cases)
    return data, cuts, cases


@pytest.mark.parametrize("changes", [
    {"direction": "down"}, {"direction": None}, {"point": -1, "direction": "down"},
    {"point": True}, {"point": 500}, {"probability": 1.1}, {"probability": True},
    {"probability": -.1, "probability_call": "down"}, {"probability_call": "flat"},
    {"probability": .5, "probability_call": "up"}, {"probability_call": None},
    {"bear": 110, "base": 100, "bull": 120}, {"bull": 0}, {"bear": True},
    {"n": -1}, {"n": 40.5}, {"n": 1}, {"failed": True}, {"reason": "No data"},
])
def test_verify_cases_rejects_malformed_pending_predictions(pending_forecast, changes):
    data, cuts, cases = pending_forecast
    changed = deepcopy(cases)
    changed[0]["predictions"]["combined"].update(changes)
    with pytest.raises(ValueError):
        experiment.verify_cases(data, cuts, changed)


@pytest.mark.parametrize("model, changes", [
    ("flat", {"probability_call": "down"}), ("flat", {"bear": 70}),
    ("flat", {"reason": None}), ("flat", {"point": 81, "direction": "up"}),
    ("combined", {"direction": "flat"}), ("combined", {"probability": .4}),
    ("combined", {"base": 90}), ("combined", {"n": True}), ("combined", {"n": 1}),
    ("combined", {"reason": " "}), ("combined", {"failed": 1}), ("combined", {"extra": 1}),
])
def test_verify_cases_rejects_inconsistent_sparse_or_withheld_outputs(model, changes):
    data = dataset()
    cuts = [data["rows"][0]["cut"]]
    cases = experiment.evaluate(data, cuts)["cases"]
    cases[0]["predictions"][model].update(changes)
    experiment.score(cases)
    with pytest.raises(ValueError):
        experiment.verify_cases(data, cuts, cases)


def test_verify_cases_accepts_partial_bands_and_independent_calls(pending_forecast):
    data, cuts, cases = pending_forecast
    changed = deepcopy(cases)
    prediction = changed[0]["predictions"]["combined"]
    assert prediction["direction"] == "up"
    prediction.update(probability=.5, probability_call="down", bull=None, reason="Band outside price range")
    experiment.verify_cases(data, cuts, changed)
    prediction.update(bear=110, base=100)
    with pytest.raises(ValueError):
        experiment.verify_cases(data, cuts, changed)


@pytest.mark.parametrize("legacy", [False, True])
def test_verify_cases_binds_oracle_and_receipt_wide_attribution_policy(legacy):
    data = dataset()
    cut = data["rows"][0]["cut"]
    data["originals"] = [dict(symbol="EXAMPLE-01", cut=cut, prices={"combined": 83.25})]
    for outcome in data["outcomes"][:2]:
        outcome["attributions"] = {"flat": {"cause": "timing", "reference": "audit-7"}}
    cases = experiment.evaluate(data, [cut], include_attributions=not legacy)["cases"]
    experiment.verify_cases(data, [cut], cases)

    changed = deepcopy(cases)
    changed[0]["original"]["combined"] = 84
    with pytest.raises(ValueError):
        experiment.verify_cases(data, [cut], changed)
    del changed[0]["original"]
    with pytest.raises(ValueError):
        experiment.verify_cases(data, [cut], changed)

    changed = deepcopy(cases)
    changed[0]["attributions"] = {"flat": {"cause": "model", "reference": "audit-8"}}
    with pytest.raises(ValueError):
        experiment.verify_cases(data, [cut], changed)
    if not legacy:
        del changed[0]["attributions"]
        with pytest.raises(ValueError):
            experiment.verify_cases(data, [cut], changed)


def test_verify_cases_requires_every_selected_member_in_order_and_complete():
    data = dataset()
    cuts = [data["rows"][0]["cut"]]
    cases = experiment.evaluate(data, cuts)["cases"]
    incomplete = deepcopy(cases)
    del incomplete[0]["predictions"]["flat"]
    del incomplete[0]["errors"]["flat"]
    for invalid in (cases[:-1], cases + cases[:1], cases[::-1], [cases[1], *cases[1:]],
                    incomplete, [{}, *cases[1:]], None):
        with pytest.raises(ValueError):
            experiment.verify_cases(data, cuts, invalid)


def test_verify_cases_checks_snapshot_fields_even_on_unscored_members():
    data = dataset()
    cuts = ["2020-03-18", "2020-06-18"]
    data["through"] = "2020-06-30"
    data["outcomes"] = data["outcomes"][:2]
    data["outcomes"][0]["observed_end"] = "2020-06-29"
    data["rows"][1]["reason"] = "Missing filing"
    data["rows"].reverse()
    cases = experiment.evaluate(data, cuts, holdout=True)["cases"]
    assert [cases[i]["status"] for i in (0, 1, 2, 8)] == ["resolved", "abstained", "missing", "pending"]
    experiment.verify_cases(data, cuts, cases)
    for index, changes in [
        (0, {"available_at": None}), (0, {"challenger_eligible": True}),
        (0, {"challenger_reason": None}), (1, {"reason": "Other gap"}),
        (1, {"actual": None}), (2, {"status": "pending"}), (2, {"evidence": []}),
        (8, {"price": 99}), (8, {"end": "2020-09-29"}), (8, {"original": None}),
        (8, {"challenger_eligible": 1}),
    ]:
        changed = cases.copy()
        changed[index] = dict(cases[index], **changes)
        with pytest.raises(ValueError):
            experiment.verify_cases(data, cuts, changed)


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
