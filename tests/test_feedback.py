from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from research.api import create_app


FIXTURE = Path(__file__).parents[1] / "fixtures/example-01.json"
QUESTION = {"intent": "margin_change", "decision_at": "2026-02-02T00:00:00Z"}
FEEDBACK = {
    "submission_id": str(uuid4()),
    "category": "missing_evidence",
    "note": "The pricing explanation needs a source.",
}


def test_feedback_retry(tmp_path):
    client = TestClient(create_app(tmp_path / "research.db", FIXTURE))
    original = client.post("/runs", json=QUESTION).json()
    run_url = f"/runs/{original['run_id']}"
    feedback_url = f"{run_url}/feedback"
    first = client.post(feedback_url, json=FEEDBACK)
    retry = client.post(feedback_url, json=FEEDBACK)
    assert (first.status_code, retry.status_code) == (201, 200)
    assert first.json() == retry.json()
    assert first.json() == {
        "feedback_id": str(UUID(first.json()["feedback_id"])),
        "run_id": original["run_id"], "status": "received",
    }
    assert client.get(feedback_url).json() == [first.json()]
    assert client.get(run_url).json() == original
    normalized = client.post(feedback_url, json=dict(FEEDBACK, note=f"  {FEEDBACK['note']}  "))
    assert normalized.status_code == 200 and normalized.json() == first.json()


def test_feedback_isolation(tmp_path):
    db = tmp_path / "research.db"
    with TestClient(create_app(db, FIXTURE)) as client:
        run = client.post("/runs", json=QUESTION).json()
        url = f"/runs/{run['run_id']}/feedback"
        receipt = client.post(url, json=FEEDBACK)
        assert receipt.status_code == 201
        for change in ({"note": "Another note"}, {"category": "incorrect_fact"}):
            assert client.post(url, json=FEEDBACK | change).status_code == 409
        assert client.post("/runs/missing/feedback", json=FEEDBACK).status_code == 404
        assert client.get("/runs/missing/feedback").status_code == 404

    with TestClient(create_app(db, FIXTURE)) as reopened:
        assert reopened.get(url).json() == [receipt.json()]
        second = reopened.post("/runs", json=QUESTION).json()
        other = f"/runs/{second['run_id']}/feedback"
        assert reopened.get(other).json() == []
        assert reopened.post(other, json=FEEDBACK).status_code == 201
        replay = reopened.post(f"/runs/{run['run_id']}/replay")
        assert FEEDBACK["note"] not in replay.text
        assert replay.json()["answer"] == run["answer"]


@pytest.mark.parametrize("change", [
    {"note": " \t "}, {"note": "x" * 501}, {"category": "apply_change"},
    {"submission_id": "invalid"},
])
def test_invalid_feedback(tmp_path, change):
    client = TestClient(create_app(tmp_path / "research.db", FIXTURE))
    run = client.post("/runs", json=QUESTION).json()
    url = f"/runs/{run['run_id']}/feedback"
    assert client.post(url, json=FEEDBACK | change).status_code == 422
    assert client.get(url).json() == []


def test_concurrent_feedback_delivery(tmp_path):
    with TestClient(create_app(tmp_path / "research.db", FIXTURE)) as client:
        run = client.post("/runs", json=QUESTION).json()
        url = f"/runs/{run['run_id']}/feedback"
        with ThreadPoolExecutor(max_workers=3) as pool:
            attempts = list(pool.map(lambda _: client.post(url, json=FEEDBACK), range(3)))
        assert sorted(r.status_code for r in attempts) == [200, 200, 201]
        assert client.get(url).json() == [attempts[0].json()]
