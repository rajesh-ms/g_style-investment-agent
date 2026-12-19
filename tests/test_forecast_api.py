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


def test_future_identity_break_cannot_change_cutoff_preview_or_reviewer_factors(tmp_path):
    from test_forecast_archive import reconstruction

    lab = Lab(Journal(tmp_path / "lab.db"))
    data = reconstruction()
    row = data["rows"][0]
    row.update(features={"mom": .2, "growth": -.1})
    row.update(reason="Security identity break", signal_reason=None)
    data["identity_breaks"] = {"DEMO": ["2026-07-20"]}
    draft = dict(action="run", dataset_id=lab.ingest(data), cuts=[row["cut"]])
    preview = lab.preview(draft)
    assert preview["gaps"] == 0 and preview["feature_coverage"]["mom"] == 1
    saved = lab.submit(draft, preview["preview_digest"], str(uuid4()))
    assert saved["result"]["cases"][0]["status"] == "abstained"
    request = dict(action="review", parent_id=saved["id"], symbol="DEMO", cut=row["cut"], mode="local")
    report = lab.submit(request, lab.preview(request)["preview_digest"], str(uuid4()))
    assert len(report["result"]["factors"]) == 2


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
    # Only compatibility controls predate the signal evidence contract.
    row = data["rows"][0]
    data["rows"], data["outcomes"] = [row], [data["outcomes"][0]]
    row["features"] = {"mom": row["features"]["mom"]}
    row["evidence"] = [e for e in row["evidence"] if e["id"] == "mom"]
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


def test_offline_replay_rejects_consistently_scored_but_wrong_outcome(tmp_path):
    from research.forecast import experiment, models
    from research.studies import fingerprint

    lab = Lab(Journal(tmp_path / "lab.db"))
    data = example.dataset()
    dataset_id = lab.ingest(data)
    draft = dict(action="run", dataset_id=dataset_id, cuts=["2020-03-18"])
    key = str(uuid4())
    lab.ledger.begin(key, dict(draft, draft=draft, policy=fingerprint(models.manifest()), space="practice"))
    data["outcomes"][0]["actual"] = 999
    lab.ledger.finish(key, experiment.evaluate(data, draft["cuts"]))
    with pytest.raises(IntegrityError):
        lab.read(key, report_only=True)


@pytest.mark.parametrize("fault", ["cohort", "time", "snapshot", "fictional", "empty"])
def test_shadow_replay_checks_registration_not_only_saved_scores(tmp_path, fault):
    from datetime import datetime
    from research.forecast import experiment, models
    from research.studies import fingerprint

    clock = datetime.fromisoformat("2026-12-18T22:00:00Z")
    lab = Lab(Journal(tmp_path / "lab.db"), clock=lambda: clock)
    data = example.dataset()
    key = lab.ingest(data)
    draft = dict(action="shadow", dataset_id=key, cuts=["2026-12-18"])
    spec = dict(draft, draft=draft, snapshot=key, policy=fingerprint(models.manifest()),
                cohort="simulated", space="practice")
    result = experiment.evaluate(data, draft["cuts"])
    result["cohort"] = "simulated"
    if fault == "cohort":
        result["cohort"] = "forward"
    elif fault == "time":
        clock = datetime.fromisoformat("2026-12-21T14:30:00Z")
    elif fault == "snapshot":
        spec["snapshot"] = "a" * 64
    elif fault == "fictional":
        spec["cohort"] = result["cohort"] = "forward"
    else:
        for case in result["cases"]:
            for prediction in case["predictions"].values():
                prediction.update(point=None, reason="Withheld")
        result["summary"] = experiment.score(result["cases"])
    lab.ledger.begin("shadow", spec)
    lab.ledger.finish("shadow", result)
    with pytest.raises(IntegrityError):
        lab.read("shadow", report_only=True)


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
    assert displayed["evidence_mode"] == "fictional"
    with pytest.raises(ValueError):
        submit(action="holdout",parent_id=lock["id"],**req)
    assert submit(action="run",**req)["mode"] == "already seen"
    key = str(uuid4())
    lab.ledger.begin(key,{"action":"run","cuts":["2025-03-18"]})
    assert lab.interrupt(key)["status"] == "interrupted"


def test_terminal_reservation_cannot_skip_a_missing_calendar_quarter(tmp_path):
    lab = Lab(Journal(tmp_path / "lab.db"))
    data = example.dataset()
    data["rows"] = [r for r in data["rows"] if r["cut"] != "2026-09-18"]
    draft = dict(action="reserve", dataset_id=lab.ingest(data), cuts=["2026-06-18", "2026-12-18"])
    with pytest.raises(ValueError, match="contiguous"):
        lab.submit(draft, lab.preview(draft)["preview_digest"], str(uuid4()))


def test_an_alias_cannot_publish_an_individual_shadow_score_before_group_resolution(tmp_path):
    from datetime import datetime

    now = datetime.fromisoformat("2026-12-18T22:00:00Z")
    lab = Lab(Journal(tmp_path / "lab.db"), clock=lambda: now)

    def submit(**draft):
        return lab.submit(draft, lab.preview(draft)["preview_digest"], str(uuid4()))

    cuts = ["2026-12-18"]
    shadow = submit(action="shadow", dataset_id="example", cuts=cuts)
    now = datetime.fromisoformat("2027-03-31T22:00:00Z")
    data = example.dataset()
    data["outcomes"].append(dict(symbol="EXAMPLE-01", cut=cuts[0], end="2027-03-31",
                                 actual=101, available_at="2027-03-31T21:00:00Z"))
    key = lab.ingest(data)
    with pytest.raises(ValueError, match="cohort"):
        submit(action="run", dataset_id=key, cuts=cuts)
    quotes = [dict(symbol=row["symbol"], session="2027-03-31", close="101", split="1",
                   available_at="2027-03-31T21:00:00Z", action="none", source="practice",
                   basis="as_traded") for row in shadow["result"]["cases"]]
    submit(action="resolve", parent_id=shadow["id"], observations=quotes)
    ordinary = submit(action="run", dataset_id=key, cuts=cuts)
    assert ordinary["result"]["summary"]["models"]["flat"]["scored"] == 1


def test_reopened_report_describes_the_actual_price_basis(tmp_path):
    from test_forecast_archive import reviewed

    lab = Lab(Journal(tmp_path / "lab.db"))
    key = lab.ingest(reviewed())
    saved, _ = confirm(desk(tmp_path), dict(action="run", dataset_id=key, cuts=["2026-06-18"]))
    assert saved["basis"] == "as_traded"
    assert saved["evidence_mode"] == "as_of"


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
