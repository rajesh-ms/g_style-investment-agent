import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from research.api import create_app
from research.journal import Journal


FIXTURE = Path(__file__).parents[1] / "fixtures/example-01.json"
QUESTION = {"intent": "margin_change", "decision_at": "2025-05-03T05:00:00Z",
            "filing_set_id": "example-02"}


@pytest.fixture
def client(imported, tmp_path):
    store = imported()
    with TestClient(create_app(tmp_path / "runs.sqlite3", FIXTURE,
                               archive_root=store.root, filing_set_id="example-02")) as app:
        yield app


def test_filing_run_survives_restart(tmp_path, client, manifest, archive):
    assert client.get("/filing-sets").json() == [
        {"set_id": "example-02", "issuer": "EXAMPLE-02", "periods": ["2023-12-31", "2024-12-31"]}
    ]
    response = client.post("/runs", json=QUESTION)
    assert response.status_code == 201
    saved = response.json()
    assert saved["filing"]["events"][0]["scope"] == "non_financial"
    assert saved["answer"]["metrics"]["delta_pp"] == "2.0"
    manifest.parent.rename(tmp_path / "offline")
    (archive / "sets/example-02.json").unlink()
    url = f"/runs/{saved['run_id']}"
    with TestClient(create_app(tmp_path / "runs.sqlite3", FIXTURE, archive_root=archive)) as reopened:
        assert reopened.get("/filing-sets").json() == []
        assert reopened.post("/runs", json=QUESTION).status_code == 404
        assert reopened.get(url).json() == saved
        replay = reopened.post(f"{url}/replay").json()
        assert replay["replay_status"] == "matched"
        assert replay["answer"] == saved["answer"]
        assert len(replay["inputs"]) == 4
        assert [item["value"] for item in replay["inputs"]] == [
            "100000000", "10000000", "125000000", "15000000",
        ]
        assert "path" not in json.dumps(replay)


def test_no_future_evidence_in_journal(client, manifest, tmp_path):
    created = client.post("/runs", json=QUESTION | {"decision_at": "2025-02-15T04:59:59Z"})
    assert created.status_code == 201
    assert created.json()["answer"]["status"] == "abstained"
    with closing(sqlite3.connect(tmp_path / "runs.sqlite3")) as db:
        saved, = db.execute("SELECT sources FROM runs").fetchone()
    for future in json.loads(manifest.read_text())["filings"][1:]:
        assert future["accession"] not in saved + created.text
        for doc in future["documents"].values():
            assert doc["sha256"] not in saved + created.text
            assert doc["url"] not in saved + created.text


@pytest.mark.parametrize("damage", [
    "remove", "replace", "index", "note", "digest", "answer", "version", "formula",
])
def test_filing_integrity_failure_never_republishes_numbers(client, archive, manifest, tmp_path, damage):
    saved = client.post("/runs", json=QUESTION).json()
    if damage in {"remove", "replace", "index", "note"}:
        _, second, amendment = json.loads(manifest.read_text())["filings"]
        doc = (amendment["documents"]["primary"] if damage == "note"
               else second["documents"]["index" if damage == "index" else "instance"])
        blob = archive / "blobs" / doc["sha256"]
        if damage == "remove":
            blob.unlink()
        else:
            blob.write_bytes(b"corrupt")
    else:
        with closing(sqlite3.connect(tmp_path / "runs.sqlite3")) as db, db:
            db.execute({
                "digest": "UPDATE runs SET snapshot_digest = 'unknown'",
                "answer": "UPDATE runs SET answer = replace(answer, '12.0', '17.0')",
                "version": "UPDATE runs SET sources = replace(sources, 'annual-filings/v1', 'other')",
                "formula": "UPDATE runs SET formula_version = 'unknown'",
            }[damage])
    url = f"/runs/{saved['run_id']}"
    for result in (client.get(url), client.post(url + "/replay")):
        assert result.status_code == 409
        assert "metrics" not in result.text and "inputs" not in result.text


def test_filing_selection_is_explicit(client):
    for change in ({"filing_set_id": "../archive"}, {"path": "other"}, {"url": "other"}):
        assert client.post("/runs", json=QUESTION | change).status_code == 422
    assert client.post("/runs", json=QUESTION | {"filing_set_id": "missing"}).status_code == 404
    default = client.post("/runs", json={"intent": "margin_change", "decision_at": "2026-02-02T00:00:00Z"})
    assert "filing" not in default.json()
    assert default.json()["answer"]["metrics"]["fy2_pct"] == "20.0"


def test_withdrawal_replay_still_checks_eligible_originals(amend_manifest, imported, tmp_path):
    amend_manifest(lambda data: data["filings"][2].update(scope="withdrawal"))
    store = imported()
    first = store.load("example-02").filings[0]
    with TestClient(create_app(tmp_path / "db", FIXTURE, archive_root=store.root,
                               filing_set_id="example-02")) as app:
        run = app.post("/runs", json=QUESTION).json()
        assert run["answer"]["status"] == "blocked"
        blob = store.root / "blobs" / first.documents["instance"].sha256
        blob.write_bytes(b"changed")
        replay = app.post(f"/runs/{run['run_id']}/replay")
        assert replay.status_code == 409
        assert "metrics" not in replay.text


def test_editing_the_catalog_cannot_reverse_a_withdrawal(amend_manifest, imported, tmp_path):
    amend_manifest(lambda data: data["filings"][2].update(scope="withdrawal"))
    store = imported()
    with TestClient(create_app(tmp_path / "db", FIXTURE, archive_root=store.root,
                               filing_set_id="example-02")) as app:
        saved = app.post("/runs", json=QUESTION).json()
        assert saved["answer"]["status"] == "blocked"
        catalog = store.root / "sets/example-02.json"
        catalog.write_bytes(catalog.read_bytes().replace(b"withdrawal", b"non_financial"))
        assert app.get("/filing-sets").status_code == 409
        refused = app.post("/runs", json=QUESTION)
        assert refused.status_code == 409 and "metrics" not in refused.text
        assert app.get(f"/runs/{saved['run_id']}").json() == saved


def test_m01_history_and_filing_feedback_are_independent(client, tmp_path):
    old, receipt = json.loads((Path(__file__).parent / "fixtures/m01-run.json").read_text())
    with Journal(tmp_path / "runs.sqlite3").connect() as db:
        db.execute("""INSERT INTO runs VALUES
            (:run_id,:decision_at,:sources,:undated,:snapshot_digest,:formula_version,:answer)""", old)
        db.execute("""INSERT INTO feedback VALUES
            (:feedback_id,:run_id,:submission_id,:category,:note)""", receipt)
    old_url = f"/runs/{old['run_id']}"
    assert client.get(old_url).json()["answer"] == json.loads(old["answer"])
    assert client.post(old_url + "/replay").json()["replay_status"] == "matched"
    assert client.get(old_url + "/feedback").json()[0]["feedback_id"] == receipt["feedback_id"]
    run = client.post("/runs", json=QUESTION).json()
    url = f"/runs/{run['run_id']}"
    note = {"submission_id": str(uuid4()), "category": "presentation", "note": "Show the year"}
    assert client.post(url + "/feedback", json=note).status_code == 201
    assert client.post(url + "/feedback", json=note).status_code == 200
    assert len(client.get(url + "/feedback").json()) == 1
    assert client.get(url).json() == run
    assert len(client.get(old_url + "/feedback").json()) == 1
