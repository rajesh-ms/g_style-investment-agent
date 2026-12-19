from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from research.api import create_app
from research.filings import import_set


FIXTURES = Path(__file__).parents[1] / "fixtures"
SETS = ("example-02", "example-03", "example-04")


def test_claim_feedback_is_scoped_to_a_verified_study(tmp_path):
    with TestClient(create_app(tmp_path / "db", FIXTURES / "example-01.json")) as client:
        run = client.post("/runs", json={"intent": "margin_change", "decision_at": "2026-03-01T00:00:00Z"}).json()
        body = {"run_id": run["run_id"], "question": "Why did margin change?", "mode": "local"}
        preview = client.post("/desk/followups/preview", json=body).json()
        study = client.post("/desk/followups", json={
            **body, "submission_id": str(uuid4()), "preview_digest": preview["preview_digest"]
        }).json()
        report = {"study_id": study["study_id"], "snapshot_digest": study["snapshot_digest"],
                  "claim_id": "margin", "note": "Show both years", "category": "preference",
                  "submission_id": str(uuid4())}
        receipt = client.post("/desk/lab/feedback", json=report)
        assert receipt.status_code == 201
        assert receipt.json()["claim"]["id"] == "margin"
        assert client.get("/desk/studies/" + study["study_id"]).json() == study
        assert client.post("/desk/lab/feedback", json=report | {"claim_id": "invented"}).status_code == 409


def test_comparison_catalog_is_separate_from_legacy_selection(tmp_path):
    store = tmp_path / "filings"
    for name in SETS:
        import_set(FIXTURES / "filings" / name / "manifest.json", store)
    with TestClient(create_app(tmp_path / "db", FIXTURES / "example-01.json", archive_root=store,
                               filing_set_id=SETS[0], comparison_sets=SETS)) as client:
        assert len(client.get("/filing-sets").json()) == 1
        assert [r["set_id"] for r in client.get("/desk/comparisons/catalog").json()["sets"]] == list(SETS)
        body = {"set_ids": list(SETS), "decision_at": "2025-05-03T05:00:00Z", "shock_pp": "-2.0",
                "criterion": "projected_operating_margin", "protocol": "challenger", "mode": "local"}
        preview = client.post("/desk/comparisons/preview", json=body).json()
        study = client.post("/desk/comparisons", json={
            **body, "preview_digest": preview["preview_digest"], "submission_id": str(uuid4()),
        }).json()
        assert study["result"]["material"] and study["result"]["winner"] is None
        assert client.post("/desk/studies/" + study["study_id"] + "/replay").json() == study


def test_price_catalog_exposes_only_imported_feeds(tmp_path):
    from research.market import import_feed
    prices = tmp_path / "prices"
    with TestClient(create_app(tmp_path / "db", FIXTURES / "example-01.json", market_root=prices)) as client:
        assert client.get("/desk/market/catalog").json() == {"feeds": []}
        import_feed(FIXTURES / "market/manifest.json", prices)
        feed, = client.get("/desk/market/catalog").json()["feeds"]
        assert feed["feed_id"] == "example-eod" and "EXAMPLE-02" in feed["symbols"]
        assert "path" not in feed


def test_simulation_routes_require_explicit_inputs(tmp_path):
    with TestClient(create_app(tmp_path / "db", FIXTURES / "example-01.json")) as client:
        for route in ("portfolios", "setups", "outcomes", "backtests"):
            resp = client.post(f"/desk/{route}/preview", json={})
            assert resp.status_code in (409, 422), route
        assert client.post("/desk/lab/activate", json={}).status_code == 404
        assert client.post("/desk/orders", json={}).status_code == 404
