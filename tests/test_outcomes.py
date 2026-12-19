import json
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from research import market, outcomes, setups
from research.journal import IntegrityError, Journal
from research.studies import StudyBook

URL = "/desk/outcomes"
SOURCE = Path("fixtures/market")
NOW = "2025-05-06T22:00:00Z"
DEADLINE = "2025-05-09T22:00:00Z"


def feed(root, name="initial", end="2025-05-06", *, actions=None, edit=None):
    manifest = json.loads((SOURCE / "manifest.json").read_text())
    bars = [{**bar, "feed_id": name} for bar in json.loads((SOURCE / "bars.json").read_text())
            if "2025-05-05" <= bar["session"] <= end]
    if edit:
        edit(bars)
    raw = json.dumps(bars).encode()
    file = {"path": "bars.json", "sha256": sha256(raw).hexdigest()}
    manifest.update(feed_id=name, first_session="2025-05-05", last_session=end,
                    actions=actions or [], source=file, bars=file)
    (root / "bars.json").write_bytes(raw)
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest))
    return market.import_feed(path, root)


def desk(root, clock):
    book = StudyBook(Journal(root / "test.sqlite3"))
    app = FastAPI()
    router = APIRouter(prefix="/desk")
    setups.install(router, book, root)
    outcomes.install(router, book, root, clock=(lambda: datetime.fromisoformat(clock[0])) if clock else None)
    app.include_router(router)
    return TestClient(app)


def forecast(**changes):
    return {
        "action": "register", "mode": "prospective", "feed_id": "initial",
        "symbol": "EXAMPLE-02", "benchmark": "EXAMPLE-INDEX", "probability": "0.8",
        "target_usd": "114", "cost_bps": "10", "start_session": "2025-05-07",
        "horizon_session": "2025-05-09", "deadline": DEADLINE,
        "process": "reviewed", "rule": "open-close-v1", "tie_policy": "hit",
        "missing_policy": "expire", **changes,
    }


def confirmation(client, draft, url=URL):
    result = client.post(url + "/preview", json=draft)
    assert result.status_code == 200, result.text
    return {**draft, "preview_digest": result.json()["preview_digest"], "submission_id": str(uuid4())}


def save(client, draft):
    response = client.post(URL, json=confirmation(client, draft))
    assert response.status_code == 201, response.text
    return response.json()


def resolve(record, name="example-eod"):
    return {"action": "resolve", "outcome_id": record["outcome_id"], "feed_id": name}


def test_forecast_clock(tmp_path):
    now = [NOW]
    feed(tmp_path)
    client = desk(tmp_path, now)
    record = save(client, forecast())
    assert record["status"] == "pending"
    assert record["registered_at"] == NOW and record["cohort"] == "simulated"
    assert record["initial_digest"]
    market.import_feed(SOURCE / "manifest.json", tmp_path)
    now[0] = "2025-05-09T19:59:59Z"
    assert client.post(URL + "/preview", json=resolve(record)).status_code == 409
    now[0] = DEADLINE
    result = save(client, resolve(record))
    assert result["status"] == "resolved"
    assert result["score"]["brier"] == "0.04"
    assert result["score"]["hit"] is True
    assert result["registered_at"] == NOW


def test_confirming_only_a_hit_cannot_exclude_an_eligible_miss(tmp_path):
    now = [NOW]
    feed(tmp_path)
    client = desk(tmp_path, now)
    hit = save(client, forecast())
    miss = save(client, forecast(target_usd="116"))
    market.import_feed(SOURCE / "manifest.json", tmp_path)
    now[0] = DEADLINE
    reviewed = confirmation(client, resolve(hit))
    confirmation(client, resolve(miss))
    saved = client.post(URL, json=reviewed)
    assert saved.status_code == 201 and saved.json()["score"]["hit"]

    now[0] = "2025-05-10T00:00:00Z"
    restarted = desk(tmp_path, now)
    missed = restarted.post(f"{URL}/{miss['outcome_id']}/replay").json()
    assert missed["status"] == "resolved"
    assert not missed["score"]["hit"] and missed["score"]["brier"] == "0.64"
    group = restarted.get(URL).json()["summary"]["simulated"]
    assert group["resolved"] == 2 and group["expired"] == 0
    assert group["brier"] == "0.34" and group["coverage"] == "1"
    assert outcomes.summary(StudyBook(Journal(tmp_path / "test.sqlite3")), tmp_path)["simulated"] == group


def test_blind_intake_binds_peer_feeds_and_cutoffs_even_without_a_peer_preview(tmp_path):
    now = [NOW]
    feed(tmp_path)
    client = desk(tmp_path, now)
    early = save(client, forecast(horizon_session="2025-05-08"))
    peer = save(client, forecast(target_usd="116"))
    feed(tmp_path, "short", "2025-05-08")
    feed(tmp_path, "window", "2025-05-09")
    now[0] = "2025-05-09T21:59:59Z"
    stale = confirmation(client, resolve(early, "short"))
    now[0] = DEADLINE
    assert client.post(URL, json=stale).status_code == 409
    assert client.get(URL).json()["summary"]["simulated"]["pending"] == 2
    assert client.post(URL + "/preview", json=resolve(peer, "short")).status_code == 409
    preview = client.post(URL + "/preview", json=resolve(early, "short")).json()
    assert "score" not in preview and "hit" not in json.dumps(preview)
    assert [r["feed_id"] for r in preview["also_resolving"]] == ["window"]
    submission = {**preview["inputs"], "preview_digest": preview["preview_digest"], "submission_id": str(uuid4())}
    receipt = client.post(URL, json=submission)
    assert receipt.status_code == 201
    assert client.post(URL, json=submission).json() == receipt.json()
    feed(tmp_path, "aaa-later", "2025-05-09")
    restarted = desk(tmp_path, now)
    url = f"{URL}/{peer['outcome_id']}"
    result = restarted.get(url).json()
    assert result["history"][-1]["feed_id"] == "window"
    assert result["score"]["hit"] is False
    (tmp_path / "market/window/source.bin").write_bytes(b"changed")
    assert restarted.post(url + "/replay").status_code == 409


def test_trusted_window_rechecked_on_confirmation(tmp_path):
    feed(tmp_path)
    now = [NOW]
    client = desk(tmp_path, now)
    draft = forecast()
    reviewed = confirmation(client, draft)
    for changes in ({"registered_at": NOW}, {"probability": 0.7}, {"probability": "1.01"},
                    {"cost_bps": "10000"}, {"target_usd": "0"}, {"benchmark": "EXAMPLE-02"},
                    {"start_session": "2025-05-06"}, {"horizon_session": "2025-05-10"},
                    {"deadline": "2025-05-09T19:59:59Z"}, {"rule": "client"},
                    {"tie_policy": "skip"}, {"missing_policy": "skip"}):
        assert client.post(URL + "/preview", json=forecast(**changes)).status_code in (409, 422), changes
    assert client.post(URL, json={**reviewed, "probability": "0.9"}).status_code == 409
    now[0] = "2025-05-07T00:00:00Z"
    assert client.post(URL, json=reviewed).status_code == 409
    now[0] = NOW
    market.import_feed(SOURCE / "manifest.json", tmp_path)
    assert client.post(URL, json=reviewed).status_code == 409
    assert client.post(URL + "/preview", json=forecast(feed_id="example-eod")).status_code == 409


def test_restart_retry_clock_regression_and_single_resolution(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    feed(tmp_path)
    now = ["2025-05-06T22:01:00Z"]
    client = desk(tmp_path, now)
    body = confirmation(client, forecast())
    record = client.post(URL, json=body).json()
    url = URL + "/" + record["outcome_id"]
    client = desk(tmp_path, now)
    now[0] = NOW
    assert client.post(URL + "/preview", json=forecast()).status_code == 409
    now[0] = DEADLINE
    market.import_feed(SOURCE / "manifest.json", tmp_path)
    assert client.post(URL, json=body).json() == record
    assert client.post(URL, json={**body, "target_usd": "100"}).status_code == 409
    first = confirmation(client, resolve(record))
    second = {**first, "submission_id": str(uuid4())}
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda r: client.post(URL, json=r), [first, second]))
    assert sorted(response.status_code for response in responses) == [201, 409]
    receipt = next(response.json() for response in responses if response.status_code == 201)
    assert receipt["sequence"] == 2
    assert desk(tmp_path, now).get(url).json() == receipt
    assert client.post(url + "/replay").json() == receipt
    assert client.get(URL + "/" + str(uuid4())).status_code == 404
    (tmp_path / "market/example-eod/source.bin").write_bytes(b"changed")
    assert client.get(url).status_code == 409
    assert client.post(url + "/replay").status_code == 409


def historical(**changes):
    return forecast(mode="historical", feed_id="example-eod", **changes)


@pytest.fixture
def history(tmp_path):
    market.import_feed(SOURCE / "manifest.json", tmp_path)
    return desk(tmp_path, ["2025-05-12T22:00:00Z"])


def test_lucky_target_tie_does_not_repair_process(history):
    pending = save(history, historical(process="failed", target_usd="115"))
    assert pending["cohort"] == "historical"
    assert history.post(URL + "/preview", json=resolve(pending, "wrong-feed")).status_code == 409
    result = save(history, resolve(pending))
    score = result["score"]
    assert score["process"] == "failed"
    assert score["hit"] and score["brier"] == "0.04"
    assert score["net_return"] == score["excess_return"] == "0.044454545455"
    assert score["benchmark_return"] == "0"
    assert score["comparison"] == "ahead"
    assert score["entry"] == "110" and score["exit"] == "115"
    assert score["benchmark_entry"] == score["benchmark_exit"] == "212"
    assert score["sessions"] == ["2025-05-07", "2025-05-08", "2025-05-09"]
    assert score["cost_bps"] == "10" and score["fill"] is None


def test_missing_and_incompatible_evidence_stay_in_coverage(tmp_path):
    feed(tmp_path, "short", "2025-05-08")
    feed(tmp_path, "split", "2025-05-09", actions=[{
        "type": "split", "value": "2", "symbol": "EXAMPLE-INDEX",
        "session": "2025-05-08", "available_at": NOW,
    }])
    feed(tmp_path, "full", "2025-05-09")
    client = desk(tmp_path, ["2025-05-12T00:00:00Z"])
    for name, state in [("short", "expired"), ("split", "abstained"), ("full", "resolved")]:
        record = save(client, forecast(mode="historical", feed_id=name, process="failed"))
        result = save(client, resolve(record, name))
        assert result["status"] == state
        if state != "resolved":
            assert result["reason"] and "score" not in result
        assert client.post(URL + "/preview", json=resolve(record, name)).status_code == 409
    save(client, forecast(mode="historical", feed_id="full"))
    report = client.get(URL).json()
    assert len(report["records"]) == 4
    group = report["summary"]["historical"]
    assert group == {
        "total": 4, "pending": 1, "expired": 1, "abstained": 1, "resolved": 1,
        "coverage": "0.25", "brier": "0.04", "setup_count": 0, "expectancy": None,
        "calibration": [{"band": "0.8–1", "count": 1, "mean_probability": "0.8", "hit_rate": "1"}],
        "process_failed": 3, "mean_net_return": "0.044454545455", "mean_benchmark_return": "0",
        "mean_excess_return": "0.044454545455", "mean_cost_bps": "10",
        "first_session": "2025-05-07", "last_session": "2025-05-09",
    }
    from research.outcomes import summary

    public = summary(StudyBook(Journal(tmp_path / "test.sqlite3")), tmp_path)
    assert public == report["summary"]
    assert public["forward"]["coverage"] is None and public["simulated"]["total"] == 0
    assert "EXAMPLE" not in json.dumps(public)


def setup(client, trigger="110"):
    draft = {
        "feed_id": "example-eod", "symbol": "EXAMPLE-02", "basis": "as_traded",
        "start_session": "2025-05-05", "decision_at": NOW,
        "rule": {"name": "Fictional breakout", "version": 1, "trigger_close": trigger,
                 "min_volume": 1000, "invalidate_close": "90", "expiry_sessions": 3,
                 "tie_policy": "invalidation_first", "missing_policy": "withhold",
                 "exit_policy": "first_terminal"},
    }
    url = "/desk/setups"
    return client.post(url, json=confirmation(client, draft, url)).json()


def test_only_triggered_next_open_fills_contribute_to_expectancy(history):
    trigger = setup(history)
    draft = historical(setup_id=trigger["study_id"])
    for change in ({"symbol": "EXAMPLE-03"}, {"start_session": "2025-05-08"},
                   {"setup_id": setup(history, "125")["study_id"]}, {"setup_id": str(uuid4())}):
        assert history.post(URL + "/preview", json={**draft, **change}).status_code == 409
    record = save(history, draft)
    assert record["setup_digest"] == trigger["snapshot_digest"]
    scored = save(history, resolve(record))
    assert scored["score"]["fill"] == {
        "type": "simulated", "adverse": "-0.027272727273", "favorable": "0.054545454545",
        "drawdown": "-0.018181818182",
    }
    assert history.get(URL).json()["summary"]["historical"]["expectancy"] == "0.044454545455"


def test_linked_correction_and_actual_observation_never_replace_score(history, tmp_path):
    def revision(bars):
        original = next(b for b in bars if b["session"] == "2025-05-09" and b["symbol"] == "EXAMPLE-02")
        bars.append({**original, "revision": 2, "close": "112", "available_at": "2025-05-10T00:00:00Z"})

    feed(tmp_path, "corrected", "2025-05-09", edit=revision)
    record = save(history, historical())
    correction = {**resolve(record, "corrected"), "action": "correct", "reason": "Close revised"}
    assert history.post(URL + "/preview", json=correction).status_code == 409
    scored = save(history, resolve(record))
    observed = {"action": "observe", "outcome_id": record["outcome_id"], "actual_net_return": "-0.031"}
    stale = confirmation(history, correction)
    receipt = save(history, observed)
    assert receipt["history"][-1]["parent"] == scored["digest"]
    assert receipt["actual_net_return"] == "-0.031"
    assert history.post(URL, json=stale).status_code == 409
    corrected = save(history, correction)
    event = corrected["history"][-1]
    assert event["parent"] == receipt["digest"] and event["reason"] == "Close revised"
    assert event["score"]["brier"] == "0.64"
    assert corrected["score"] == scored["score"]
    assert history.post(URL + "/preview", json=correction).status_code == 409
    assert history.get(URL + "/" + record["outcome_id"]).json() == corrected
    summary = history.get(URL).json()["summary"]
    assert summary["historical"]["brier"] == "0.04"
    assert "revised" not in json.dumps(summary) and "-0.031" not in json.dumps(summary)


def test_prospective_deadline_cannot_be_reopened_by_late_ingestion(tmp_path):
    now = [NOW]
    feed(tmp_path)
    client = desk(tmp_path, now)
    pending = save(client, forecast())
    market.import_feed(SOURCE / "manifest.json", tmp_path)
    now[0] = "2025-05-09T21:59:59Z"
    assert client.post(URL + "/preview", json=resolve(pending)).status_code == 409
    now[0] = DEADLINE
    reviewed = confirmation(client, resolve(pending))
    now[0] = "2025-05-09T22:00:00.000001Z"
    assert client.post(URL, json=reviewed).status_code == 409
    expired = client.get(URL + "/" + pending["outcome_id"]).json()
    assert expired["status"] == "expired" and "score" not in expired
    report = client.get(URL).json()["summary"]
    assert report["simulated"]["expired"] == 1
    assert report["forward"]["total"] == 0


def test_clock_rehearsal_cannot_mix_with_real_receipts(tmp_path):
    now = [NOW]
    feed(tmp_path)
    client = desk(tmp_path, now)
    record = save(client, forecast())
    now[0] = DEADLINE
    market.import_feed(SOURCE / "manifest.json", tmp_path)
    save(client, resolve(record))
    real = desk(tmp_path, None)
    report = real.get(URL).json()["summary"]
    assert report["forward"]["total"] == 0 and report["simulated"]["resolved"] == 1
    actual = {"action": "observe", "outcome_id": record["outcome_id"], "actual_net_return": "0.1"}
    assert real.post(URL + "/preview", json=actual).status_code == 409


def test_learning_and_desk_refuse_results_from_future_receipts(tmp_path):
    market.import_feed(SOURCE / "manifest.json", tmp_path)
    future = desk(tmp_path, ["2099-01-01T00:00:00Z"])
    save(future, resolve(save(future, historical())))
    assert desk(tmp_path, None).get(URL).status_code == 409
    with pytest.raises(IntegrityError):
        outcomes.summary(StudyBook(Journal(tmp_path / "test.sqlite3")), tmp_path)


def test_truncated_last_resolution_cannot_restore_pending_forecast(history, tmp_path):
    pending = save(history, historical())
    save(history, resolve(pending))
    book = StudyBook(Journal(tmp_path / "test.sqlite3"))
    with book.journal.connect() as db:
        db.execute("DELETE FROM outcome_events WHERE sequence = (SELECT MAX(sequence) FROM outcome_events)")

    client = desk(tmp_path, None)
    url = f"{URL}/{pending['outcome_id']}"
    assert client.get(url).status_code == 409
    assert client.post(url + "/replay").status_code == 409
    assert client.post(URL + "/preview", json=resolve(pending)).status_code == 409
    with pytest.raises(IntegrityError):
        outcomes.summary(book, tmp_path)


def test_return_tie_and_calibration_use_exact_inputs_before_rounding(tmp_path):
    def flat_then_gain(bars):
        for bar in bars:
            if bar["symbol"] == "EXAMPLE-02" and bar["session"] >= "2025-05-07":
                price = "120" if bar["session"] == "2025-05-09" else "90"
                bar.update(open=price, high=price, low=price, close=price)

    feed(tmp_path, "simple", "2025-05-09", edit=flat_then_gain)
    client = desk(tmp_path, [DEADLINE])
    def score(horizon, p):
        terms = forecast(mode="historical", feed_id="simple", probability=p, cost_bps="0",
                         horizon_session=horizon)
        return save(client, resolve(save(client, terms), "simple"))["score"]

    tied = score("2025-05-07", "0.8")
    assert tied["comparison"] == "tie" and tied["brier"] == "0.64" and not tied["hit"]
    assert score("2025-05-09", "1")["brier"] == "0"
    group = client.get(URL).json()["summary"]["historical"]
    assert group["brier"] == "0.32"
    assert group["calibration"] == [
        {"band": "0.8–1", "count": 2, "mean_probability": "0.9", "hit_rate": "0.5"}
    ]
    assert group["mean_excess_return"] == "0.166666666667"
