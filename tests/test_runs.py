import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from research.api import create_app


FIXTURE = Path(__file__).parents[1] / "fixtures/example-01.json"
QUESTION = {"intent": "margin_change", "decision_at": "2026-02-02T00:00:00Z"}


def test_persist_and_replay(tmp_path):
    db = tmp_path / "runs.sqlite3"
    source = tmp_path / "documents.json"
    source.write_bytes(FIXTURE.read_bytes())
    with TestClient(create_app(db, source)) as client:
        created = client.post("/runs", json=QUESTION)
        assert created.status_code == 201
        original = created.json()
        assert original["answer"]["metrics"]["delta_pp"] == "2.0"
        assert original["decision_at"] == QUESTION["decision_at"]
        assert len(original["snapshot_digest"]) == 64

    documents = json.loads(source.read_text())
    documents[1]["operating_income"] = "30"
    source.write_text(json.dumps(documents))
    url = f"/runs/{original['run_id']}"
    with TestClient(create_app(db, source)) as reopened:
        assert reopened.get(url).json() == original
        replay = reopened.post(f"{url}/replay")
        assert replay.status_code == 200
        result = replay.json()
        assert result["replay_status"] == "matched"
        assert result["answer"] == original["answer"]
        assert result["formula_version"] == "operating-margin/v1"
        assert {item["locator"]: item["value"] for item in result["inputs"]} == {
            "sample:FY1#/revenue": "100", "sample:FY1#/operating_income": "18",
            "sample:FY2#/revenue": "125", "sample:FY2#/operating_income": "25",
        }
        fresh = reopened.post("/runs", json=QUESTION).json()
        assert fresh["snapshot_digest"] != original["snapshot_digest"]
        assert fresh["answer"]["metrics"]["delta_pp"] == "6.0"


@pytest.mark.parametrize("damage", [
    "UPDATE runs SET sources = replace(sources, '\"125\"', '\"126\"')",
    "UPDATE runs SET snapshot_digest = 'wrong'",
    "UPDATE runs SET decision_at = '2026-03-01T00:00:00Z'",
    "UPDATE runs SET answer = replace(answer, '20.0', '21.0')",
    "UPDATE runs SET answer = replace(answer, 'FY1#/revenue', 'FY1#/other')",
    "UPDATE runs SET answer = 'not json'",
    "UPDATE runs SET formula_version = 'operating-margin/v99'",
])
def test_integrity_and_time(tmp_path, damage):
    db = tmp_path / "runs.sqlite3"
    client = TestClient(create_app(db, FIXTURE))
    run = client.post("/runs", json=QUESTION).json()
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute(damage)
    url = f"/runs/{run['run_id']}"
    for response in (client.post(f"{url}/replay"), client.get(url)):
        assert response.status_code == 409
        assert "metrics" not in response.text and "20.0" not in response.text


def test_early_snapshot_excludes_future_documents(tmp_path):
    db = tmp_path / "runs.sqlite3"
    client = TestClient(create_app(db, FIXTURE))
    early = dict(QUESTION, decision_at="2026-02-01T14:59:59Z")
    response = client.post("/runs", json=early)
    assert response.status_code == 201
    run = response.json()
    assert run["answer"]["status"] == "abstained"
    assert run["answer"]["metrics"] is None and not run["answer"]["citations"]
    assert "125" not in json.dumps(run["answer"])
    with closing(sqlite3.connect(db)) as connection:
        saved = connection.execute("SELECT sources FROM runs").fetchone()[0]
    assert json.loads(saved) == json.loads(FIXTURE.read_text())[:1]
    replay = client.post(f"/runs/{run['run_id']}/replay").json()
    assert replay["answer"] == run["answer"] and replay["inputs"] == []


def test_offset_is_normalized_and_source_order_does_not_matter(tmp_path):
    source = tmp_path / "sources.json"
    source.write_bytes(FIXTURE.read_bytes())
    client = TestClient(create_app(tmp_path / "runs.sqlite3", source))
    first = client.post("/runs", json=dict(QUESTION, decision_at="2026-02-01T10:00:00-05:00"))
    source.write_text(json.dumps(json.loads(FIXTURE.read_text())[::-1]))
    second = client.post("/runs", json=dict(QUESTION, decision_at="2026-02-01T15:00:00Z"))
    assert first.json()["decision_at"] == "2026-02-01T15:00:00Z"
    assert first.json()["snapshot_digest"] == second.json()["snapshot_digest"]
    assert first.json()["run_id"] != second.json()["run_id"]


def test_invalid_requests(tmp_path):
    client = TestClient(create_app(tmp_path / "runs.sqlite3", FIXTURE))
    assert client.get("/runs/missing").status_code == 404
    assert client.post("/runs/missing/replay").status_code == 404
    for change in ({"intent": "unknown"}, {"decision_at": "2026-02-01T15:00:00"},
                   {"decision_at": 1770000000}, {"decision_at": "1770000000"}):
        assert client.post("/runs", json=QUESTION | change).status_code == 422


def test_broken_source_field_blocks_and_preserves_verdict(tmp_path):
    rows = json.loads(FIXTURE.read_text())
    del rows[1]["operating_income"]
    source = tmp_path / "broken.json"
    source.write_text(json.dumps(rows))
    client = TestClient(create_app(tmp_path / "runs.sqlite3", source))
    result = client.post("/runs", json=QUESTION)
    assert result.status_code == 201
    run = result.json()
    assert run["answer"]["status"] == "blocked"
    assert run["answer"]["metrics"] is None and not run["answer"]["citations"]
    source.unlink()
    assert client.get(f"/runs/{run['run_id']}").json() == run


def test_duplicate_financial_field_blocks_instead_of_choosing_the_last_value(tmp_path):
    source = tmp_path / "conflicting-report.json"
    report = FIXTURE.read_text().replace(
        '"operating_income": "25"', '"operating_income": "25", "operating_income": "30"'
    )
    source.write_text(report)
    with TestClient(create_app(tmp_path / "runs.sqlite3", source)) as client:
        result = client.post("/runs", json=QUESTION)
        assert result.status_code == 201
        run = result.json()
        assert run["answer"]["status"] == "blocked"
        assert run["answer"]["metrics"] is None and not run["answer"]["citations"]
        source.unlink()
        replay = client.post(f"/runs/{run['run_id']}/replay").json()
        assert replay["answer"] == run["answer"]
        assert replay["inputs"] == []


def test_duplicate_fields_and_array_values_have_distinct_snapshots(tmp_path):
    source = tmp_path / "ambiguous.json"
    fixture = FIXTURE.read_text()
    with TestClient(create_app(tmp_path / "runs.sqlite3", source)) as client:
        source.write_text(fixture.replace(
            '"operating_income": "25"', '"operating_income": "25", "operating_income": "30"'
        ))
        duplicate = client.post("/runs", json=QUESTION).json()
        source.write_text(fixture.replace('"25"', '["25", "30"]'))
        array = client.post("/runs", json=QUESTION).json()
        assert duplicate["answer"]["status"] == array["answer"]["status"] == "blocked"
        assert duplicate["snapshot_digest"] != array["snapshot_digest"]


@pytest.mark.parametrize("missing_time", [None, "2026-02-01T15:00:00", "unknown"])
def test_unprovable_availability_is_never_stored_as_eligible(tmp_path, missing_time):
    rows = json.loads(FIXTURE.read_text())
    rows[1]["available_at"] = missing_time
    source = tmp_path / "undated.json"
    source.write_text(json.dumps(rows))
    db = tmp_path / "runs.sqlite3"
    client = TestClient(create_app(db, source))
    response = client.post("/runs", json=QUESTION)
    assert response.status_code == 201
    run = response.json()
    assert run["answer"]["status"] == "blocked"
    with closing(sqlite3.connect(db)) as connection:
        saved = connection.execute("SELECT sources FROM runs").fetchone()[0]
    assert json.loads(saved) == rows[:1]
    assert client.post(f"/runs/{run['run_id']}/replay").json()["answer"] == run["answer"]
