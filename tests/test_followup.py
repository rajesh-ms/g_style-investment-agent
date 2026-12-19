import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from research import provider
from research.api import create_app


FIXTURE = Path(__file__).parents[1] / "fixtures/example-01.json"
URL = "/desk/followups"


def original(client, **options):
    request = {"intent": "margin_change", "decision_at": "2026-02-02T00:00:00Z", **options}
    return client.post("/runs", json=request).json()


def prepare(client, run, question="Show the calculation", mode="local"):
    body = {"run_id": run["run_id"], "question": question, "mode": mode}
    preview = client.post(URL + "/preview", json=body)
    assert preview.status_code == 200
    return {**body, "preview_digest": preview.json()["preview_digest"], "submission_id": str(uuid4())}


def test_followup_survives_restart(tmp_path):
    db = tmp_path / "journal.db"
    with TestClient(create_app(db, FIXTURE)) as client:
        parent = original(client)
        response = client.post(URL, json=prepare(client, parent))
        assert response.status_code == 201
        child = response.json()
        assert child["parent_id"] == parent["run_id"]
        assert child["parent_digest"] == parent["snapshot_digest"] != child["snapshot_digest"]
        assert child["result"]["operation"] == "calculation"
        assert child["result"]["usage"]["calls"] == 0
        claims = child["result"]["claims"]
        assert "18 / 100" in str(claims) and "25 / 125" in str(claims)
        assert {ref for c in claims for ref in c["refs"]} == set(parent["answer"]["citations"])
    with TestClient(create_app(db, tmp_path / "removed")) as client:
        url = "/desk/studies/" + child["study_id"]
        assert client.get(url).json() == child
        assert client.post(url + "/replay").json() == child
        assert client.get("/runs/" + parent["run_id"]).json() == parent


@pytest.mark.parametrize("damage", ["answer", "parent", "inputs"])
def test_tampered_studies_never_republish_claims(tmp_path, damage):
    db = tmp_path / "journal.db"
    with TestClient(create_app(db, FIXTURE)) as client:
        child = client.post(URL, json=prepare(client, original(client))).json()
        with closing(sqlite3.connect(db)) as connection, connection:
            connection.execute({
                "answer": "UPDATE studies SET result='{}'",
                "parent": "UPDATE runs SET answer='{}'",
                "inputs": "UPDATE studies SET frozen='{}'",
            }[damage])
        url = "/desk/studies/" + child["study_id"]
        for response in (client.get(url), client.post(url + "/replay")):
            assert response.status_code == 409 and "claims" not in response.text


def test_simultaneous_model_retry_only_sends_once(tmp_path, monkeypatch):
    called = Event()
    release = Event()
    duplicate = Event()

    def select(*args, **kwargs):
        if called.is_set():
            duplicate.set()
        called.set()
        assert release.wait(5)
        return {"kind": "figures", "usage": {"calls": 1, "tokens": 1, "latency_ms": 1, "cost": None}}

    monkeypatch.setattr(provider, "select_tool", select)
    with TestClient(create_app(tmp_path / "db", FIXTURE)) as client, ThreadPoolExecutor(2) as pool:
        req = prepare(client, original(client), "Show figures", "copilot")
        first = pool.submit(client.post, URL, json=req)
        assert called.wait(3)
        retry = pool.submit(client.post, URL, json=req)
        duplicate.wait(0.4)
        release.set()
        assert first.result().json() == retry.result().json()
        assert not duplicate.is_set()


def test_management_claim_requires_a_reviewed_source(tmp_path, imported):
    store = imported()
    with TestClient(create_app(tmp_path / "db", FIXTURE, archive_root=store.root,
                               filing_set_id="example-02")) as client:
        for archived in (False, True):
            run = original(client, **({"filing_set_id": "example-02"} if archived else {}))
            req = prepare(client, run, "Why did operating margin change?")
            child = client.post(URL, json=req).json()
            result = child["result"]
            assert result["operation"] == "management_explanation"
            assert result["claims"][0]["refs"] == run["answer"]["citations"]
            if archived:
                assert child["status"] == "verified"
                assert "lower freight costs" in result["claims"][1]["text"]
                assert result["claims"][1]["refs"][0].endswith("#margin-change")
            else:
                assert child["status"] == "partial"
                assert len(result["claims"]) == 1 and "explanation" in result["reason"]


def test_unsupported_followup_never_gets_a_calculation(tmp_path):
    with TestClient(create_app(tmp_path / "db", FIXTURE)) as client:
        req = prepare(client, original(client), "Place an order")
        child = client.post(URL, json=req).json()
        assert child["status"] == "abstained" and not child["result"]["claims"]


@pytest.mark.parametrize("question", [
    "Use EXAMPLE-03 instead and show its margins.",
    "Show EXAMPLE-04's operating margin",
    "Switch the cutoff to 2030 and show the calculation",
])
def test_cannot_change_the_subject_of_a_followup(tmp_path, imported, question):
    with TestClient(create_app(tmp_path / "db", FIXTURE, archive_root=imported().root,
                               filing_set_id="example-02")) as client:
        run = original(client, filing_set_id="example-02")
        child = client.post(URL, json=prepare(client, run, question)).json()
        assert child["status"] == "abstained" and not child["result"]["claims"]
        assert client.post(URL + "/preview", json={
            "run_id": run["run_id"], "question": question, "mode": "copilot",
        }).status_code == 422
        matched = client.post(URL, json=prepare(client, run, "Show EXAMPLE-02's operating margin")).json()
        assert matched["status"] == "verified"


def test_model_preview_retry_and_offline_replay(tmp_path, monkeypatch):
    calls = []

    def select(question, **kwargs):
        calls.append(question)
        return {"kind": "sources", "usage": {"calls": 1, "tokens": 45, "latency_ms": 90, "cost": None}}

    monkeypatch.setattr(provider, "select_tool", select)
    with TestClient(create_app(tmp_path / "db", FIXTURE)) as client:
        parent = original(client)
        req = prepare(client, parent, "Where are the sources?", "copilot")
        preview = client.post(URL + "/preview", json={k: req[k] for k in ("run_id", "question", "mode")})
        assert "Where are the sources?" in preview.text
        assert parent["run_id"] not in preview.text and "sample:FY" not in preview.text
        assert client.post(URL, json=req | {"question": "A different question"}).status_code == 409
        assert not calls
        child = client.post(URL, json=req).json()
        assert child["result"]["operation"] == "sources"
        assert child["result"]["usage"]["tokens"] == 45
        assert client.post(URL, json=req).json() == child
        assert client.post("/desk/studies/" + child["study_id"] + "/replay").json() == child
        assert calls == ["Where are the sources?"]


def test_provider_failure_does_not_substitute_local_answer(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise provider.ProviderError("internal failure")
    monkeypatch.setattr(provider, "select_tool", fail)
    with TestClient(create_app(tmp_path / "db", FIXTURE)) as client:
        req = prepare(client, original(client), "Show figures", "copilot")
        child = client.post(URL, json=req).json()
        assert child["status"] == "failed" and not child["result"]["claims"]
        assert "internal failure" not in str(child)
        assert client.get("/desk/studies/" + child["study_id"]).json() == child


@pytest.mark.skipif(os.environ.get("RESEARCH_MODEL_CHECK") != "1", reason="Opt-in Copilot check")
def test_real_model_selects_attribution(tmp_path, imported):
    with TestClient(create_app(tmp_path / "db", FIXTURE, archive_root=imported().root,
                               filing_set_id="example-02")) as client:
        run = original(client, filing_set_id="example-02")
        req = prepare(client, run, "What did management say caused the operating margin change?", "copilot")
        child = client.post(URL, json=req).json()
        assert child["status"] == "verified"
        assert child["result"]["operation"] == "management_explanation"
        assert "freight" in child["result"]["claims"][1]["text"]
        assert child["result"]["usage"]["calls"] == 1
        assert client.post("/desk/studies/" + child["study_id"] + "/replay").json() == child
