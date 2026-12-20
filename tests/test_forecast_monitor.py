import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from research.forecast.__main__ import main
from research.forecast.service import Lab
from research.journal import Journal


def test_monitor_never_treats_practice_or_reservations_as_market_results(tmp_path, capsys):
    db = tmp_path / "study.db"
    lab = Lab(Journal(db))
    for action, cuts in (("run", ["2024-03-18", "2024-06-18"]),
                         ("reserve", ["2026-09-18", "2026-12-18"])):
        draft = dict(action=action, dataset_id="example", cuts=cuts)
        lab.submit(draft, lab.preview(draft)["preview_digest"], str(uuid4()))
    before = lab.ledger.records()
    assert main(["--db", str(db), "monitor"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "no_evidence"
    assert main(["--db", str(db), "monitor", "--practice"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == "fictional"
    assert result["latest"] == "2024-06-18"
    assert "stale" in result["alerts"]
    assert "cases" not in result
    assert lab.ledger.records() == before


def test_monitor_skips_completed_runs_with_no_development_targets(tmp_path):
    from research.forecast import example, monitor
    lab = Lab(Journal(tmp_path / "study.db"))
    training = example.dataset()
    for row in training["rows"]:
        row["extension"] = True
    draft = dict(action="run", dataset_id=lab.ingest(training), cuts=["2024-03-18", "2024-06-18"])
    lab.submit(draft, lab.preview(draft)["preview_digest"], str(uuid4()))
    assert monitor.check(lab, practice=True)["status"] == "no_evidence"
    older = dict(action="run", dataset_id="example", cuts=["2023-03-17", "2023-06-16"])
    receipt = lab.submit(older, lab.preview(older)["preview_digest"], str(uuid4()))
    assert monitor.check(lab, practice=True)["parent"] == receipt["digest"]


def test_monitor_does_not_mistake_a_broken_evaluation_for_no_evidence(tmp_path):
    from research.forecast import example, monitor
    lab = Lab(Journal(tmp_path / "study.db"))
    data = example.dataset()
    data["rows"][0]["features"]["vol"] = -1.
    draft = dict(action="run", dataset_id=lab.ingest(data), cuts=["2024-03-18", "2024-06-18"])
    lab.submit(draft, lab.preview(draft)["preview_digest"], str(uuid4()))
    with pytest.raises(ValueError, match="volatility"):
        monitor.check(lab, practice=True)


def test_excess_brier_alarm_requires_a_visible_positive_bound():
    from research.forecast import direction, monitor
    now = datetime(2026, 12, 20, tzinfo=UTC)
    cut = "2026-06-18"
    row = dict(cut=cut, status="resolved", price=100, actual=90, rise=dict(reference=.25, raw=.75))
    for issuers, expected in [(("A",), []), (("A", "B"), ["excess_brier"])]:
        rows = [dict(row, issuer=issuer) for issuer in issuers]
        review = direction.review(rows, "raw", suppress_singletons=True)
        dates = {cut: dict(n=len(rows), paired_mape=dict(half=.05, incumbent=.1))}
        study = dict(mode="fictional", comparison=dict(dates=dates, probability={"raw": dict(review=review)}))
        assert review["lower"] == (.5 if expected else None)
        assert review["investigate"] is bool(expected)
        assert monitor.assess(study, now)["alerts"] == expected


def test_monitor_flags_deterioration_without_calling_pending_outcomes_losses():
    from research.forecast import monitor
    now = datetime(2026, 12, 20, tzinfo=UTC)
    review = dict(pending=1, unavailable=0, lower=-.1, upper=.2, investigate=False,
                  dates={"2026-06-18": [-.1, -.1], "2026-09-18": [-.1, .3]})
    dates = {"2026-06-18": dict(n=8, paired_mape=dict(half=.05, incumbent=.1)),
             "2026-09-18": dict(n=0, paired_mape=dict(half=None, incumbent=None))}
    study = dict(mode="fictional", comparison=dict(dates=dates, probability={"raw": dict(review=review)}))
    report = monitor.assess(study, now)
    assert report["status"] == "pending" and report["alerts"] == []
    review.update(lower=.05, upper=.1, investigate=True)
    dates["2026-06-18"]["paired_mape"]["half"] = .2
    report = monitor.assess(study, now)
    assert report["status"] == "investigate"
    assert {"excess_brier", "higher_mape"} <= set(report["alerts"])
    review.update(unavailable=1, lower=None, upper=None, investigate=False)
    assert "incomplete" in monitor.assess(study, now)["alerts"]
    assert monitor.assess(study, datetime(2028, 10, 20, tzinfo=UTC))["latest_due"] == "2028-06-16"
