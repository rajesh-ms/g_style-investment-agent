"""Explicitly enabled local acceptance checks. Never run on public CI credentials."""

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from research import market
from research.api import create_app
from research.filings import import_set


FIXTURES = Path(__file__).parents[1] / "fixtures"
MODEL = pytest.mark.skipif(os.getenv("RESEARCH_MODEL_CHECK") != "1", reason="Opt-in live model")


def test_private_history_import(tmp_path):
    if "RESEARCH_MARKET_CHECK_DIR" not in os.environ:
        pytest.skip("Opt-in historical source reconciliation")
    try:
        folder = Path(os.environ["RESEARCH_MARKET_CHECK_DIR"])
        assert folder.is_absolute()
        expected = json.loads((folder / "expected.json").read_text("utf-8"))
        feed = market.import_feed(folder / "manifest.json", tmp_path)
        assert feed == expected["feed_id"]
        history = market.inspect(tmp_path, feed, expected["symbol"])
        assert history["source_sha256"] == expected["source_sha256"]
        rows = history["bars"]
        assert rows[0]["session"] == expected["first_session"] and rows[-1]["session"] == expected["last_session"]
        assert [r["close"] for r in rows] == expected["closes"]
        assert [r["volume"] for r in rows] == expected["volumes"]
        assert market.inspect(tmp_path, feed, expected["symbol"]) == history
        assert history["mode"] == "historical_reconstruction"
        assert not market.catalog(tmp_path)
        try:
            market.pin(tmp_path, feed, expected["symbol"], expected["decision_at"])
        except market.MarketError:
            return
    except Exception:
        pass
    pytest.fail("Check private export, expected observations and availability refusal", pytrace=False)


def submit(client, path, payload):
    response = client.post("/desk/" + path, json={**payload, "submission_id": str(uuid4())})
    assert response.status_code == 201
    return response.json()


@MODEL
def test_live_correction_evaluation_is_isolated(tmp_path):
    app = create_app(tmp_path / "lab.db", FIXTURES / "example-01.json")
    with TestClient(app) as client:
        parent = client.post("/runs", json={"intent": "margin_change", "decision_at": "2026-03-01T00:00:00Z"}).json()
        body = {"question": "Show the calculation", "mode": "local", "run_id": parent["run_id"]}
        preview = client.post("/desk/followups/preview", json=body).json()
        study = submit(client, "followups", {**body, "preview_digest": preview["preview_digest"]})
        receipt = submit(client, "lab/feedback", {
            "study_id": study["study_id"], "claim_id": "FY1", "snapshot_digest": study["snapshot_digest"],
            "note": "Fictional feedback marker", "category": "omission",
        })
        candidate = submit(client, "lab/candidates", {"receipt_id": receipt["receipt_id"], "strategy": "attribution"})
        request = {"mode": "copilot", "candidate_id": candidate["candidate_id"]}
        preview = client.post("/desk/lab/preview", json=request).json()
        assert "Fictional feedback marker" not in str(preview["outbound"])
        assert len(preview["outbound"]) == 8
        result = submit(client, "lab/evaluations", {**request, "preview_digest": preview["preview_digest"]})
        assert not result["failed"]
        assert len(result["cases"]) == 4
        assert all(r[side]["usage"]["calls"] == 1 for r in result["cases"] for side in ("baseline", "candidate"))
        history = client.get("/desk/lab/history/" + study["study_id"]).json()
        assert history["candidates"][0]["status"] == "pending"
        assert history["candidates"][0]["evaluation"] == result


@MODEL
def test_live_challenger_stays_within_budget(tmp_path):
    sets = ("example-02", "example-03", "example-04")
    for key in sets:
        import_set(FIXTURES / "filings" / key / "manifest.json", tmp_path)
    app = create_app(tmp_path / "comparison.db", FIXTURES / "example-01.json",
                     archive_root=tmp_path, comparison_sets=sets)
    with TestClient(app) as client:
        body = {"set_ids": list(sets), "decision_at": "2025-05-03T05:00:00Z", "shock_pp": "-2.0",
                "criterion": "projected_operating_margin", "protocol": "challenger", "mode": "copilot"}
        preview = client.post("/desk/comparisons/preview", json=body).json()
        assert preview["outbound"]
        study = submit(client, "comparisons", {**body, "preview_digest": preview["preview_digest"]})
        result = study["result"]
        assert result["status"] == "abstained" and result["winner"] is None
        assert [m["kind"] for m in result["exchange"]] == ["initial", "initial", "challenge", "reply", "revision"]
        assert 5 <= result["usage"]["calls"] <= 8
        assert client.post("/desk/studies/" + study["study_id"] + "/replay").json() == study


@MODEL
def test_live_protocols_use_identical_inputs_and_reopen_without_the_bridge(tmp_path, monkeypatch):
    sets = ("example-02", "example-03", "example-04")
    for key in sets:
        import_set(FIXTURES / "filings" / key / "manifest.json", tmp_path)
    db = tmp_path / "learning.db"
    with TestClient(create_app(db, FIXTURES / "example-01.json", archive_root=tmp_path,
                               comparison_sets=sets)) as client:
        body = {"set_ids": list(sets), "decision_at": "2025-05-03T05:00:00Z", "shock_pp": "-2.0",
                "criterion": "projected_operating_margin", "protocol": "single", "mode": "local"}
        preview = client.post("/desk/comparisons/preview", json=body).json()
        comparison = submit(client, "comparisons", {**body, "preview_digest": preview["preview_digest"]})
        request = {"comparison_id": comparison["study_id"], "repetitions": 1, "mode": "copilot", "calls": 8}
        preview = client.post("/desk/learning/preview", json=request)
        assert preview.status_code == 200
        context = preview.json()
        assert context["outbound"] and "EXAMPLE-" not in str(context["outbound"])
        assert len(context["order"]) == 4
        study = submit(client, "learning", {**request, "preview_digest": context["preview_digest"]})
        result = study["result"]
        assert set(result["protocols"]) == {"single", "parallel", "targeted", "challenger"}
        assert result["attempts"] == 4 and result["failures"] == 0
        assert all(0 < p["calls"] <= 8 for p in result["protocols"].values())
        assert {trial["snapshot_digest"] for trial in result["trials"]} == {comparison["result"]["evidence_digest"]}
        print("Matched live trials:", {name: row["calls"] for name, row in result["protocols"].items()})
    monkeypatch.setenv("RESEARCH_COPILOT_KEY_FILE", "")
    with TestClient(create_app(db, tmp_path / "no-legacy-fixture", archive_root=tmp_path)) as client:
        assert client.post("/desk/studies/" + study["study_id"] + "/replay").json() == study
