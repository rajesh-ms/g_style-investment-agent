from uuid import uuid4

from fastapi.testclient import TestClient

from research.api import create_app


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
    monkeypatch.setattr("research.forecast.models.predict", lambda *_: (_ for _ in ()).throw(AssertionError()))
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


def test_originals_display_only_after_fitting(tmp_path):
    from research.forecast import archive, example
    data = example.dataset()
    data["originals"] = [dict(symbol="EXAMPLE-01",cut="2026-06-18",prices={"combined":1.25})]
    identity = archive.save(tmp_path/"forecast"/"lab", data)
    saved, _ = confirm(desk(tmp_path), dict(action="run",dataset_id=identity,cuts=["2026-06-18"]))
    case = saved["result"]["cases"][0]
    assert case["original"]["combined"] == 1.25
    assert case["predictions"]["combined"]["point"] > 20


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
    import pytest
    from research.forecast.service import Lab
    from research.journal import Journal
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


def test_cannot_preview_a_review_for_an_unreported_symbol(tmp_path):
    client=desk(tmp_path)
    parent,_=confirm(client,dict(action="run",dataset_id="example",cuts=["2026-06-18"]))
    request=dict(action="review",parent_id=parent["id"],symbol="EXAMPLE-01",cut="2025-06-18",mode="local")
    assert client.post(BASE+"/preview",json=request).status_code==409


def test_catalog_index_is_not_authority_to_run_damaged_evidence(tmp_path):
    from research.forecast import archive, example
    from research.forecast.service import Lab
    from research.journal import Journal, IntegrityError
    import pytest
    lab = Lab(Journal(tmp_path/"test.db"))
    key = lab.ingest(example.dataset())
    assert lab.catalog()["datasets"][1]["id"] == key
    assert (lab.root/"index"/key).exists()
    (lab.root/f"{key}.json").write_bytes(b"{}")
    with pytest.raises(IntegrityError):
        lab.preview(dict(action="run",dataset_id=key,cuts=["2026-06-18"]))
