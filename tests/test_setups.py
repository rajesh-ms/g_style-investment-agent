import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from research.journal import IntegrityError, Journal, SubmissionConflict
from research.studies import StudyBook

URL = "/desk/setups"
MANIFEST = Path("fixtures/market/manifest.json")


def example(**changes):
    return {
        "feed_id": "example-eod", "symbol": "EXAMPLE-02", "basis": "as_traded",
        "start_session": "2025-05-05", "decision_at": "2025-05-06T22:00:00Z",
        "rule": {
            "name": "Fictional breakout", "version": 1,
            "trigger_close": "110", "min_volume": 1000, "invalidate_close": "90",
            "expiry_sessions": 3, "tie_policy": "invalidation_first",
            "missing_policy": "withhold", "exit_policy": "first_terminal", **changes,
        },
    }


def install_feed(root, manifest=MANIFEST):
    subprocess.run([sys.executable, "-B", "-m", "research.market", "import", str(manifest),
                    "--archive", str(root / "active-archive")], check=True)


def desk(root):
    from research import setups

    app = FastAPI()
    router = APIRouter(prefix="/desk")
    book = StudyBook(Journal(root / "research.sqlite3"))

    @app.exception_handler(IntegrityError)
    @app.exception_handler(SubmissionConflict)
    async def conflict(_, exc):
        return JSONResponse({"detail": "Conflict"}, status_code=409)

    @router.get("/studies/{study_id}")
    @router.post("/studies/{study_id}/replay")
    def read(study_id: str):
        return book.read(study_id)

    setups.install(router, book, root / "active-archive")
    app.include_router(router)
    return TestClient(app)


@pytest.fixture
def client(tmp_path):
    install_feed(tmp_path)
    return desk(tmp_path)


def confirmation(client, body):
    review = client.post(URL + "/preview", json=body)
    assert review.status_code == 200, review.text
    return {**body, "preview_digest": review.json()["preview_digest"], "submission_id": str(uuid4())}


def save(client, body):
    receipt = client.post(URL, json=confirmation(client, body))
    assert receipt.status_code == 201, receipt.text
    return receipt.json()


def test_setup_boundary(client, tmp_path):
    record = save(client, example())
    assert record["kind"] == "setup"
    result = record["result"]
    assert result["state"] == "triggered"
    assert result["triggered_session"] == "2025-05-06"
    assert result["timeline"] == [
        {"session": "2025-05-05", "state": "watching"},
        {"session": "2025-05-06", "state": "triggered"},
    ]
    assert result["chart"][-1] == {
        "session": "2025-05-06", "close": "110", "volume": 1000,
        "available_at": "2025-05-06T22:00:00Z", "revision": 1,
    }
    assert result["sources"]["provider"] == "Example Exchange"
    assert result["symbol"] == "EXAMPLE-02"
    assert result["feed_id"] == "example-eod"
    assert result["decision_at"] == "2025-05-06T22:00:00Z"
    assert result["inputs"] == example()
    reopened = desk(tmp_path)
    path = f"/desk/studies/{record['study_id']}"
    assert reopened.get(path).json() == record
    assert reopened.post(path + "/replay").json() == record


@pytest.mark.parametrize("rule, states", [
    ({"trigger_close": "102", "min_volume": 900, "invalidate_close": "102",
      "expiry_sessions": 1}, ["invalidated"]),
    ({"trigger_close": "110", "expiry_sessions": 2}, ["watching", "triggered"]),
    ({"min_volume": 1001}, ["watching", "watching", "expired"]),
    ({"trigger_close": "110.000001", "expiry_sessions": 4}, ["watching"] * 3),
    ({"expiry_sessions": 1}, ["expired"]),
])
def test_only_the_first_terminal_session_counts(client, tmp_path, rule, states):
    body = {**example(**rule), "decision_at": "2025-05-07T22:00:00Z"}
    record = save(client, body)
    result = record["result"]
    assert [row["state"] for row in result["timeline"]] == states
    assert result["state"] == states[-1]
    assert len(result["chart"]) == len(states)
    assert result["triggered_session"] == ("2025-05-06" if states[-1] == "triggered" else None)
    assert desk(tmp_path).post(f"/desk/studies/{record['study_id']}/replay").json() == record


def test_refuse_unusable_windows_and_incompatible_identity(client):
    for patch in [
        {"start_session": "2025-05-04"},  # Sunday must not silently become Monday
        {"start_session": "2025-01-02"},
        {"decision_at": "2025-05-06T21:59:59.999999Z"},
        {"decision_at": "2025-05-12T22:00:00Z"},
        {"feed_id": "other-feed"}, {"symbol": "OTHER"},
    ]:
        body = {**example(), **patch}
        assert client.post(URL + "/preview", json=body).status_code == 409, patch
        assert client.post(URL, json={**body, "preview_digest": "0" * 64,
                                      "submission_id": str(uuid4())}).status_code == 409


def altered_feed(root, *, correction=False, delayed=False, split=False):
    manifest = json.loads(MANIFEST.read_bytes())
    bars = json.loads(MANIFEST.with_name("bars.json").read_bytes())
    first = next(b for b in bars if b["session"] == "2025-05-05" and b["symbol"] == "EXAMPLE-02")
    if correction:
        bars.append({**first, "revision": 2, "available_at": "2025-05-06T21:00:00Z",
                     "close": "90", "low": "90"})
    if delayed:
        first["available_at"] = "2025-05-06T21:00:00Z"
    if split:
        manifest["actions"] = [{"type": "split", "session": "2025-05-06", "value": "2",
                                "symbol": "EXAMPLE-02", "available_at": "2025-05-02T22:00:00Z"}]
    payload = json.dumps(bars).encode()
    (root / "bars.json").write_bytes(payload)
    manifest["bars"]["sha256"] = manifest["source"]["sha256"] = sha256(payload).hexdigest()
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    install_feed(root, path)


def test_later_revision_cannot_rewrite_an_earlier_close(tmp_path):
    altered_feed(tmp_path, correction=True)
    record = save(desk(tmp_path), example())
    assert record["result"]["state"] == "triggered"
    assert record["result"]["chart"][0]["close"] == "102"
    assert record["result"]["chart"][0]["revision"] == 1
    assert desk(tmp_path).get(f"/desk/studies/{record['study_id']}").json() == record


@pytest.mark.parametrize("problem", ["delayed", "split"])
def test_gap_or_split_cannot_be_skipped_to_reach_later_trigger(tmp_path, problem):
    altered_feed(tmp_path, **{problem: True})
    assert desk(tmp_path).post(URL + "/preview", json=example()).status_code == 409


def test_review_and_retry_bind_the_rule_and_evidence(client, tmp_path):
    body = {**example(), "decision_at": "2025-05-06T22:00:00+00:00"}
    review = client.post(URL + "/preview", json=body).json()
    assert review["inputs"] == example()
    assert review["sessions"] == ["2025-05-05", "2025-05-06"]
    request = {**body, "preview_digest": review["preview_digest"], "submission_id": str(uuid4())}
    changed = {**request, "rule": example(version=2)["rule"]}
    assert client.post(URL, json=changed).status_code == 409
    assert client.post(URL, json={**request, "symbol": "EXAMPLE-03"}).status_code == 409
    record = client.post(URL, json=request).json()
    assert record["result"]["market_digest"] == review["market_digest"]
    assert desk(tmp_path).post(URL, json=request).json() == record
    assert client.post(URL, json=changed).status_code == 409
    (tmp_path / "active-archive/market/example-eod/source.bin").write_bytes(b"changed")
    path = f"/desk/studies/{record['study_id']}"
    assert desk(tmp_path).post(path + "/replay").status_code == 409
    assert client.get(path).status_code == 409
    assert client.post(URL, json=request).status_code == 409


def test_bounded_rule_and_explicit_confirmation_are_required(client):
    assert client.post(URL, json=example()).status_code == 422
    for invalid in [
        {"version": True}, {"version": 0}, {"name": "  "}, {"trigger_close": 110},
        {"invalidate_close": "0"}, {"expiry_sessions": 31}, {"min_volume": -1},
        {"trigger_close": "1e2"}, {"min_volume": "1000"}, {"code": "always"},
        {"exit_policy": "continue"}, {"tie_policy": "trigger_first"}, {"missing_policy": "skip"},
    ]:
        assert client.post(URL + "/preview", json=example(**invalid)).status_code == 422, invalid
    for patch in [{"basis": "adjusted"}, {"decision_at": "2025-05-06T22:00:00"}, {"bars": []}]:
        assert client.post(URL + "/preview", json={**example(), **patch}).status_code == 422, patch
