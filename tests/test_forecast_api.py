from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from research.api import create_app
from research.forecast import archive, example
from research.forecast.service import Lab
from research.journal import IntegrityError, Journal


BASE = "/desk/forecast"


def desk(tmp_path):
    return TestClient(create_app(tmp_path/"lab.db", tmp_path/"no-legacy-fixture"))


def confirm(client, request):
    preview = client.post(BASE+"/preview", json=request)
    assert preview.status_code == 200, preview.text
    payload = dict(request, preview_digest=preview.json()["preview_digest"], submission_id=str(uuid4()))
    saved = client.post(BASE, json=payload)
    assert saved.status_code == 201, saved.text
    return saved.json(), payload


def test_run_retry_reopen_and_review_without_new_fits(tmp_path, monkeypatch):
    client = desk(tmp_path)
    catalog = client.get(BASE)
    assert catalog.status_code == 200
    assert catalog.json()["datasets"][0]["mode"] == "fictional"
    draft = dict(action="run",dataset_id="example",cuts=["2026-06-18","2026-12-18"])
    assert client.post(BASE+"/preview",json=draft).json()["feature_coverage"]["mom"] == 16
    saved, body = confirm(client, draft)
    assert saved["status"] == "completed" and saved["result"]["summary"]["models"]["combined"]["pending"] == 8
    def unexpected_fit(*args):
        pytest.fail("Opening an existing forecast ran a new numerical fit")

    monkeypatch.setattr("numpy.linalg.solve", unexpected_fit)
    assert client.post(BASE, json=body).json() == saved
    assert client.post(BASE,json=dict(body,cuts=["2026-06-18"])).status_code == 409
    client = desk(tmp_path)
    assert client.post(BASE+"/"+saved["id"]+"/replay").json()==saved
    review, _ = confirm(client, dict(action="review",parent_id=saved["id"],symbol="EXAMPLE-01",
                                     cut="2026-06-18",mode="local"))
    assert "challenged" in review["result"]["arms"]
    assert client.get(BASE+"/"+review["id"]).json() == review
    assert client.get(BASE+"/"+str(uuid4())).status_code == 404


def test_invalid_and_stale_requests_do_not_dispatch(tmp_path):
    client = desk(tmp_path)
    draft = dict(action="run",dataset_id="example",cuts=["2026-06-18"])
    assert client.post(BASE+"/preview", json=dict(draft,path="bad")).status_code == 422
    assert client.post(BASE,json=dict(draft,preview_digest="a"*64,submission_id=str(uuid4()))).status_code == 409
    assert client.get(BASE).json()["records"] == []


def test_preview_counts_zero_coverage_and_excludes_abstentions(tmp_path):
    data = example.dataset()
    rows = [row for row in data["rows"] if row["cut"] == "2026-06-18"]
    for row in rows:
        row["features"]["macro_rate"] = None
        row["signal_gaps"] = {"macro_spread": "stale"}
    rows[0]["reason"] = "Insufficient evidence"
    key = archive.save(tmp_path / "forecast" / "lab", data)
    draft = dict(action="run", dataset_id=key, cuts=["2026-06-18"])
    preview = desk(tmp_path).post(f"{BASE}/preview", json=draft).json()
    assert preview["feature_coverage"]["macro_rate"] == 0
    assert preview["feature_coverage"]["macro_spread"] == 0
    assert preview["feature_coverage"]["mom"] == 7


def test_originals_display_only_after_fitting(tmp_path):
    data = example.dataset()
    data["originals"] = [dict(symbol="EXAMPLE-01",cut="2026-06-18",prices={"combined":1.25})]
    identity = archive.save(tmp_path/"forecast"/"lab", data)
    saved, _ = confirm(desk(tmp_path), dict(action="run",dataset_id=identity,cuts=["2026-06-18"]))
    case = saved["result"]["cases"][0]
    assert case["original"]["combined"] == 1.25
    assert case["predictions"]["combined"]["point"] > 20


def test_browser_report_resolves_only_display_metadata_and_labels_fallback_prices(tmp_path):
    data = example.dataset()
    data["sources"] = [
        dict(id="practice", locator="report/section-3", raw="not for display"),
        dict(id="quotes", locator="prices/close"),
    ]
    row, outcome = data["rows"][0], data["outcomes"][0]
    row.update(source="quotes")
    outcome.update(source="quotes", observed_end="2020-06-29")
    key = archive.save(tmp_path / "forecast" / "lab", data)
    client = desk(tmp_path)
    saved, _ = confirm(client, dict(action="run", dataset_id=key, cuts=[row["cut"]]))
    case = saved["result"]["cases"][0]
    assert case["observed_end"] == "2020-06-29"
    assert case["cutoff"] == "2020-03-18T22:00:00Z"
    assert case["evidence"][0]["locator"] == "report/section-3"
    prices = [entry for entry in case["evidence"] if entry.get("unit") == "USD"]
    assert [(entry["label"], entry["locator"], entry["period"]) for entry in prices] == [
        ("Starting close", "prices/close", "2020-03-18"),
        ("Actual close", "prices/close", "2020-06-29"),
    ]
    assert "not for display" not in str(case)
    assert client.post(f"{BASE}/{saved['id']}/replay").json() == saved
    assert Lab(Journal(tmp_path / "lab.db")).reproduce(saved["id"])["matched"]


def test_legacy_evidence_without_a_source_does_not_prevent_reopening(tmp_path):
    data = example.dataset()
    data["mode"] = "reconstruction"
    row = data["rows"][0]
    row["evidence"][0].pop("source")
    key = archive.save(tmp_path / "forecast" / "lab", data)
    client = desk(tmp_path)
    saved, _ = confirm(client, dict(action="run", dataset_id=key, cuts=[row["cut"]]))
    assert client.get(f"{BASE}/{saved['id']}").json() == saved
    assert "locator" not in saved["result"]["cases"][0]["evidence"][0]


def test_refit_preserves_legacy_scoring_when_archive_already_had_notes(tmp_path):
    from research.forecast import experiment, models
    from research.studies import fingerprint

    lab = Lab(Journal(tmp_path / "lab.db"))
    data = example.dataset()
    cuts = [data["rows"][0]["cut"]]
    # The original scorer ignored notes even when supplied in the outcome export.
    original = experiment.evaluate(data, cuts)
    data["outcomes"][0]["attributions"] = {"flat": {"cause": "timing", "reference": "audit-7"}}
    dataset_id = lab.ingest(data)
    draft = dict(action="run", dataset_id=dataset_id, cuts=cuts)
    key = str(uuid4())
    lab.ledger.begin(key, dict(draft, draft=draft, policy=fingerprint(models.manifest()), space="practice"))
    lab.ledger.finish(key, original)
    assert lab.reproduce(key)["matched"]
    assert lab.read(key)["result"] == original


def test_command_line_reproduce_and_no_unreviewed_submit(tmp_path,capsys):
    import json
    from research.forecast.__main__ import main
    def call(*args):
        assert main(["--db",str(tmp_path/"test.db"),*args])==0
        return json.loads(capsys.readouterr().out)
    draft = json.dumps(dict(action="run",dataset_id="example",cuts=["2026-06-18"]))
    preview = call("preview",draft)
    result = call("confirm",draft,preview["preview_digest"],str(uuid4()))
    assert call("reproduce",result["id"])["matched"]


def test_confirmation_freezes_holdout_and_recovers_interruptions(tmp_path):
    lab = Lab(Journal(tmp_path/"lab.db"))
    def submit(**kw):
        return lab.submit(kw,lab.preview(kw)["preview_digest"],str(uuid4()))
    req = dict(dataset_id="example",cuts=["2026-06-18","2026-09-18","2026-12-18"])
    lock = submit(action="reserve",**req)
    with pytest.raises(ValueError):
        submit(action="run",**req)
    saved = submit(action="holdout",parent_id=lock["id"],**req)
    assert saved["mode"] == "holdout"
    assert lab.catalog()["records"][0]["id"] == saved["id"]
    displayed=desk(tmp_path).get(BASE+"/"+saved["id"]).json()
    assert displayed["action"]=="holdout" and displayed["mode"]=="holdout"
    with pytest.raises(ValueError):
        submit(action="holdout",parent_id=lock["id"],**req)
    assert submit(action="run",**req)["mode"] == "already seen"
    key = str(uuid4())
    lab.ledger.begin(key,{"action":"run","cuts":["2025-03-18"]})
    assert lab.interrupt(key)["status"] == "interrupted"


def test_operator_receipts_stay_out_of_browser_reads_and_replay(tmp_path):
    lab = Lab(Journal(tmp_path / "lab.db"))
    draft = dict(action="reserve", dataset_id="example", cuts=["2026-12-18"])
    key = str(uuid4())
    lab.submit(draft, lab.preview(draft)["preview_digest"], key)
    assert lab.read(key)["result"]["locked"]

    client = desk(tmp_path)
    assert client.get(BASE).json()["records"] == []
    assert client.get(f"{BASE}/{key}").status_code == 404
    assert client.post(f"{BASE}/{key}/replay").status_code == 404


def test_cannot_preview_a_review_for_an_unreported_symbol(tmp_path):
    client=desk(tmp_path)
    parent,_=confirm(client,dict(action="run",dataset_id="example",cuts=["2026-06-18"]))
    request=dict(action="review",parent_id=parent["id"],symbol="EXAMPLE-01",cut="2025-06-18",mode="local")
    assert client.post(BASE+"/preview",json=request).status_code==409


def test_catalog_index_is_not_authority_to_run_damaged_evidence(tmp_path):
    lab = Lab(Journal(tmp_path/"test.db"))
    key = lab.ingest(example.dataset())
    assert lab.catalog()["datasets"][1]["id"] == key
    assert (lab.root/"index"/key).exists()
    (lab.root/f"{key}.json").write_bytes(b"{}")
    with pytest.raises(IntegrityError):
        lab.preview(dict(action="run",dataset_id=key,cuts=["2026-06-18"]))
