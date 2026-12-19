import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from research.filings import FilingArchive, import_set
from research.journal import IntegrityError, Journal, SubmissionConflict
from research.studies import StudyBook


SETS = ("example-02", "example-03", "example-04")
URL = "/desk/comparisons"
CASE = {"set_ids": list(SETS), "decision_at": "2025-05-03T05:00:00Z",
        "criterion": "projected_operating_margin", "shock_pp": "-2.0",
        "protocol": "challenger", "mode": "local"}


def desk(root, sets=SETS, *, archive_enabled=True):
    from research import comparison

    app = FastAPI()
    router = APIRouter(prefix="/desk")
    archive = FilingArchive(root / "archive") if archive_enabled else None
    book = StudyBook(Journal(root / "test.sqlite3", archive))

    @app.exception_handler(IntegrityError)
    @app.exception_handler(SubmissionConflict)
    async def conflict(request, exc):
        return JSONResponse({"detail": "Conflict"}, status_code=409)

    @router.post("/studies/{study_id}/replay")
    def replay(study_id: str):
        return book.read(study_id)

    comparison.install(router, book, sets)
    app.include_router(router)
    return TestClient(app)


@pytest.fixture
def client(tmp_path):
    with desk(tmp_path) as client:
        for name in SETS:
            import_set(Path(__file__).parents[1] / "fixtures/filings" / name / "manifest.json",
                       tmp_path / "archive")
        yield client


def confirm(client, **changes):
    body = CASE | changes
    preview = client.post(URL + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    return body | {"preview_digest": preview.json()["preview_digest"], "submission_id": str(uuid4())}


def submit(client, **changes):
    response = client.post(URL, json=confirm(client, **changes))
    assert response.status_code == 201, response.text
    return response.json()


def test_material_dissent(client):
    result = submit(client)["result"]
    assert result["winner"] is None
    assert result["status"] == "abstained" and result["material"]
    assert result["base"] == {"winner": "EXAMPLE-02", "leaders": ["EXAMPLE-02"],
                              "margins_pct": ["12.0", "11.0", "9.0"]}
    assert result["disputed"] == {"winner": "EXAMPLE-03", "leaders": ["EXAMPLE-03"],
                                  "margins_pct": ["10.0", "11.0", "9.0"]}
    assert "-1.0" in result["reversal"] and "-2.0" in result["dissent"]
    assert result["rows"][0]["delta_pp"] == "2.0"
    assert all(len(row["citations"]) == 4 and row["sources"] for row in result["rows"])


def test_only_distinct_reviewed_sets_are_selectable(client, tmp_path):
    with desk(tmp_path, SETS[:2]) as restricted:
        catalog = restricted.get(URL + "/catalog").json()
        assert [s["issuer"] for s in catalog["sets"]] == ["EXAMPLE-02", "EXAMPLE-03"]
        assert restricted.post(URL + "/preview", json=CASE).status_code == 409
    repeat = CASE | {"set_ids": [SETS[0], SETS[0], SETS[1]]}
    assert client.post(URL + "/preview", json=repeat).status_code == 409
    for change in ({"decision_at": "2025-01-01"}, {"shock_pp": 1}, {"shock_pp": "-101"},
                   {"set_ids": [SETS[0]]}, {"parent_id": "another-run"}):
        assert client.post(URL + "/preview", json=CASE | change).status_code == 422


def test_cutoff_excludes_future_evidence_before_preview_and_on_replay(client, tmp_path):
    early = CASE | {"decision_at": "2025-02-15T04:59:59Z"}
    preview = client.post(URL + "/preview", json=early).json()
    assert preview.get("reason") and preview["outbound"] is None
    study = submit(client, decision_at=early["decision_at"])
    assert study["status"] == "abstained"
    result = study["result"]
    assert result["winner"] is result["base"] is result["disputed"] is None
    assert all(r["reason"] == "missing_period" and r["fy2_pct"] is None and
               len(r["sources"]) == 1 for r in result["rows"])
    assert result["usage"]["calls"] == 0
    eligible = submit(client, decision_at="2025-02-15T00:00:00-05:00", shock_pp="-1")
    assert eligible["decision_at"] == "2025-02-15T05:00:00Z"
    assert eligible["result"]["disputed"]["leaders"] == ["EXAMPLE-02", "EXAMPLE-03"]
    assert eligible["result"]["winner"] is None
    (tmp_path / "archive/sets/example-03.json").unlink()
    with desk(tmp_path) as offline:
        for saved in (study, eligible):
            assert offline.post(f"/desk/studies/{saved['study_id']}/replay").json() == saved


def test_local_exchange_is_linked_to_this_request_and_not_a_valuation(client):
    body = confirm(client, shock_pp="-0.999999")
    study = client.post(URL, json=body).json()
    result = study["result"]
    assert result["winner"] == "EXAMPLE-02" and result["status"] == "verified"
    assert result["model"] is None and result["usage"]["calls"] == 0
    assert result["mode"] == "local" and result["protocol"] == "challenger"
    assert result["run_id"] == body["submission_id"]
    assert result["valuation"].startswith("Unavailable") and result["portfolio_fit"].startswith("Unavailable")
    assert [m["kind"] for m in result["exchange"]][-3:] == ["challenge", "reply", "revision"]
    assert all(m["snapshot_digest"] == result["evidence_digest"] for m in result["exchange"])
    assert client.post(URL, json=body).json() == study
    assert client.post(URL, json=body | {"protocol": "single"}).status_code == 409
    assert client.post(URL, json=body | {"protocol": "single", "submission_id": str(uuid4())}).status_code == 409
    assert client.post(URL, json=body | {"exchange": result["exchange"]}).status_code == 422


def test_confirmed_copilot_previews_only_reviewed_figures_and_coalesces_retries(client, tmp_path, monkeypatch):
    sent = []

    def select(*, timeout, **request):
        sent.append(request)
        return {"arguments": {"claim": "both"},
                "usage": {"calls": 1, "tokens": 17, "cost": None, "latency_ms": 5}}

    monkeypatch.setattr("research.provider.call_tool", select)
    monkeypatch.setenv("RESEARCH_MODEL", "test")
    body = CASE | {"mode": "copilot", "protocol": "single"}
    preview = client.post(URL + "/preview", json=body).json()
    assert preview.get("model") == "test" and not sent
    payload = json.dumps(preview["outbound"])
    assert all(key not in payload for key in ("EXAMPLE", "9999999902", "amendment", "http", "path"))
    assert "12.0" in payload and "11.0" in payload and "9.0" in payload
    request = body | {"preview_digest": preview["preview_digest"], "submission_id": str(uuid4())}
    assert client.post(URL, json=request | {"shock_pp": "-1"}).status_code == 409
    assert not sent
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(lambda _: client.post(URL, json=request).json(), range(2))
    assert first == second
    assert first["result"]["usage"]["tokens"] == 17
    assert first["result"]["winner"] is None
    monkeypatch.setenv("RESEARCH_MODEL", "another-model")
    with desk(tmp_path) as reopened:
        assert reopened.post(f"/desk/studies/{first['study_id']}/replay").json() == first
    assert sent == preview["outbound"]


def test_failed_model_is_saved_without_fallback_or_untrusted_text(client, monkeypatch):
    from research.provider import ProviderError

    def unavailable(**kwargs):
        raise ProviderError("untrusted provider details")

    monkeypatch.setattr("research.provider.call_tool", unavailable)
    study = submit(client, protocol="single", mode="copilot", shock_pp="0")
    assert study["status"] == "failed" and study["result"]["winner"] is None
    assert study["result"]["base"]["winner"] == "EXAMPLE-02"
    assert study["result"]["usage"]["calls"] == 1
    assert study["result"]["usage"]["tokens"] is None
    assert "untrusted provider details" not in json.dumps(study)
    assert client.post(f"/desk/studies/{study['study_id']}/replay").json() == study


def test_missing_archive_or_changed_source_clears_the_ranking(client, tmp_path):
    study = submit(client, shock_pp="0")
    replay = f"/desk/studies/{study['study_id']}/replay"
    archive = tmp_path / "archive"
    filing = FilingArchive(archive).load("example-04").filings[1]
    (archive / "blobs" / filing.primary_hash).write_bytes(b"changed")
    assert client.post(replay).status_code == 409
    assert client.post(URL + "/preview", json=CASE).status_code == 409
    with desk(tmp_path, archive_enabled=False) as offline:
        assert offline.post(replay).status_code == 409


def test_mismatched_fiscal_years_block_peer_review(tmp_path, manifest, revise, archive, monkeypatch):
    def earlier(text):
        return text.replace("2022", "2019").replace("2023", "2020").replace("2024", "2021")

    for report in json.loads(manifest.read_text())["filings"]:
        for doc in report["documents"].values():
            text = (manifest.parent / doc["path"]).read_bytes().decode()
            if earlier(text) != text:
                revise(doc["path"], text, earlier(text))
    manifest.write_text(earlier(manifest.read_text()))
    import_set(manifest, archive)
    for name in SETS[1:]:
        import_set(Path(__file__).parents[1] / "fixtures/filings" / name / "manifest.json", archive)
    monkeypatch.setattr("research.provider.call_tool", lambda **_: pytest.fail("ineligible evidence"))
    with desk(tmp_path) as client:
        preview = client.post(URL + "/preview", json=CASE | {"mode": "copilot"}).json()
        assert preview["outbound"] is None
        result = submit(client, mode="copilot")["result"]
        assert result["status"] == "blocked" and result["winner"] is None
        assert "period" in result["reason"]
        assert [r["fy2_pct"] for r in result["rows"]] == ["12.0", "11.0", "9.0"]
        assert not result["exchange"] and result["usage"]["calls"] == 0
