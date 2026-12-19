import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from research import comparison, followup, lab, market, outcomes, provider
from research.filings import FilingArchive, import_set
from research.journal import IntegrityError, Journal, SubmissionConflict, canonical
from research.studies import StudyBook, fingerprint


URL = "/desk/learning"
SETS = ("example-02", "example-03", "example-04")
CUTOFF = "2025-02-15T05:00:00Z"


def desk(root):
    from research import learning

    router = APIRouter(prefix="/desk")
    app = FastAPI()
    book = StudyBook(Journal(root / "journal.db", FilingArchive(root / "archive")))

    @app.exception_handler(IntegrityError)
    @app.exception_handler(SubmissionConflict)
    async def conflict(request, exc):
        return JSONResponse({}, status_code=409)

    @router.get("/studies/{identity}")
    @router.post("/studies/{identity}/replay")
    def read(identity: str):
        return book.read(identity)

    comparison.install(router, book, SETS)
    followup.install(router, book, root)
    lab.install(router, book)
    outcomes.install(router, book, root / "archive")
    learning.install(router, book, root / "archive")
    app.include_router(router)
    return TestClient(app)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(provider, "call_tool", lambda **_: pytest.fail("unexpected model call"))
    monkeypatch.setenv("RESEARCH_MODEL", "fictional-model-v3")
    for name in SETS:
        import_set(Path("fixtures/filings") / name / "manifest.json", tmp_path / "archive")
    with desk(tmp_path) as api:
        yield api


def post(client, url, body, status=201):
    response = client.post(url, json=body)
    assert response.status_code == status, response.text
    return response.json()


def confirm(client, body, url=URL):
    preview = post(client, url + "/preview", body, 200)
    return {**body, "preview_digest": preview["preview_digest"], "submission_id": str(uuid4())}


def case(client, shock="-2", cutoff=CUTOFF):
    body = {"set_ids": list(SETS), "decision_at": cutoff, "mode": "local", "protocol": "single",
            "criterion": "projected_operating_margin", "shock_pp": shock}
    url = "/desk/comparisons"
    return post(client, url, confirm(client, body, url))


def test_failed_trials_count(client, monkeypatch, tmp_path):
    parent = case(client)
    body = confirm(client, {"comparison_id": parent["study_id"], "mode": "copilot", "repetitions": 2})

    def down(**kwargs):
        raise provider.ProviderError("do not persist transport details")

    monkeypatch.setattr(provider, "call_tool", down)
    study = post(client, URL, body)
    result = study["result"]
    assert study["status"] == "failed" and study["parent_digest"] == parent["snapshot_digest"]
    assert result["attempts"] == result["failures"] == len(result["trials"]) == 8
    assert result["calls"] == 14 and result["tokens"] is result["cost"] is None
    assert result["covered"] == 0
    assert all(t["reason"] == "provider_failure" and t["grade"]["cause"] == "execution"
               for t in result["trials"])
    assert "transport details" not in json.dumps(result)
    monkeypatch.setattr(provider, "call_tool", lambda **_: pytest.fail("called on replay"))
    monkeypatch.setenv("RESEARCH_MODEL", "changed")
    with desk(tmp_path) as reopened:
        url = f"/desk/studies/{study['study_id']}"
        assert reopened.get(url).json() == reopened.post(url + "/replay").json() == study
        assert post(reopened, URL, body) == study


def selection(claim):
    return {"arguments": {"claim": claim},
            "usage": {"calls": 1, "tokens": 7, "cost": None, "latency_ms": 1}}


def test_restart_keeps_failed_trial_and_never_resends_interrupted_trial(client, tmp_path, monkeypatch):
    body = confirm(client, {"comparison_id": case(client)["study_id"], "mode": "copilot", "repetitions": 1})

    def crash(**payload):
        if "unique leader" in payload["question"]:
            raise provider.ProviderError("fictional transport details")
        raise RuntimeError("fictional interruption")

    monkeypatch.setattr(provider, "call_tool", crash)
    with pytest.raises(RuntimeError, match="fictional interruption"):
        client.post(URL, json=body)

    sent = []

    def resume(**payload):
        sent.append(payload["question"])
        return selection("both")

    monkeypatch.setattr(provider, "call_tool", resume)
    with desk(tmp_path) as reopened:
        study = post(reopened, URL, body)
        result = study["result"]
        assert [t["reason"] for t in result["trials"]] == ["provider_failure", "interrupted", None, None]
        assert len(sent) == 10  # Only targeted and challenger remain.
        assert result["attempts"] == 4 and result["failures"] == 2 and result["covered"] == 2
        interrupted = result["trials"][1]
        assert interrupted["status"] == "failed" and interrupted["grade"]["cause"] == "execution"
        assert "interrupted" in interrupted["grade"]["finding"]
        assert result["calls"] is result["latency_ms"] is None
        assert "fictional transport" not in json.dumps(study)
    monkeypatch.setattr(provider, "call_tool", lambda **_: pytest.fail("sent on offline read"))
    with desk(tmp_path) as offline:
        url = f"/desk/studies/{study['study_id']}"
        assert offline.get(url).json() == offline.post(url + "/replay").json() == study
        assert post(offline, URL, body) == study


def test_concurrent_desks_do_not_take_over_an_active_dispatch(client, tmp_path, monkeypatch):
    body = confirm(client, {"comparison_id": case(client)["study_id"], "mode": "copilot", "repetitions": 1})
    started, release = Event(), Event()
    sent = []

    def choose(**payload):
        sent.append(payload["question"])
        if "unique leader" in payload["question"]:
            started.set()
            assert release.wait(10)
        return selection("both")

    monkeypatch.setattr(provider, "call_tool", choose)
    with desk(tmp_path) as other, ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(post, client, URL, body)
        assert started.wait(10)
        try:
            pending, = other.get(URL + "/context").json()["unfinished"]
            assert pending["scheduled"] == 4 and pending["recorded"] == 0
            assert pending["preview_digest"] == body["preview_digest"]
            assert pending["unconfirmed"] == {"case": 1, "repetition": 1, "protocol": "single"}
            retry = pool.submit(post, other, URL, body)
            with pytest.raises(TimeoutError):
                retry.result(timeout=1)
        finally:
            release.set()
        study = first.result()
        assert retry.result() == study
        assert study["result"]["failures"] == 0 and len(sent) == 13


def test_journal_shows_locked_work_and_rechecks_before_resuming(client, tmp_path, monkeypatch):
    draft = {"comparison_id": case(client)["study_id"], "mode": "copilot", "repetitions": 1}
    body = confirm(client, draft)

    def stop(**payload):
        if "unique leader" in payload["question"]:
            return selection("base")
        raise RuntimeError("fictional model output")

    monkeypatch.setattr(provider, "call_tool", stop)
    with pytest.raises(RuntimeError):
        client.post(URL, json=body)
    monkeypatch.setattr(provider, "call_tool", lambda **_: pytest.fail("unauthorized retry"))
    with desk(tmp_path) as reopened:
        pending, = reopened.get(URL + "/context").json()["unfinished"]
        assert pending["submission_id"] == body["submission_id"]
        assert pending["preview_digest"] == body["preview_digest"]
        assert pending["scheduled"] == 4 and pending["recorded"] == 1
        assert pending["unconfirmed"] == {"case": 1, "repetition": 1, "protocol": "parallel"}
        assert "fictional model output" not in json.dumps(pending)
        other = confirm(reopened, draft | {"calls": 3})
        post(reopened, URL, other | {"submission_id": body["submission_id"]}, 409)
        monkeypatch.setenv("RESEARCH_MODEL", "changed")
        post(reopened, URL, body, 409)
        assert reopened.get(URL + "/context").json()["unfinished"] == [pending]
        monkeypatch.setenv("RESEARCH_MODEL", "fictional-model-v3")
        monkeypatch.setattr(provider, "call_tool", lambda **_: selection("both"))
        result = post(reopened, URL, body)["result"]
        assert result["trials"][0]["grade"]["selected"] == ["base"]
        assert result["trials"][1]["reason"] == "interrupted"
        assert reopened.get(URL + "/context").json()["unfinished"] == []


@pytest.mark.parametrize("complete", [False, True])
def test_truncated_journal_never_permits_redispatch_or_unverified_replay(client, tmp_path, monkeypatch, complete):
    body = confirm(client, {"comparison_id": case(client)["study_id"], "mode": "copilot", "repetitions": 1})

    def choose(**payload):
        if not complete and "unique leader" not in payload["question"]:
            raise RuntimeError("stop")
        return selection("both")

    monkeypatch.setattr(provider, "call_tool", choose)
    if complete:
        study = post(client, URL, body)
    else:
        with pytest.raises(RuntimeError):
            client.post(URL, json=body)
    # Incomplete journal restore: the final dispatch or outcome is absent.
    with Journal(tmp_path / "journal.db").connect() as db:
        db.execute("DELETE FROM learning_events WHERE seq=(SELECT MAX(seq) FROM learning_events)")
    sent = []
    monkeypatch.setattr(provider, "call_tool", lambda **p: sent.append(p) or selection("both"))
    with desk(tmp_path) as reopened:
        assert reopened.post(URL, json=body).status_code == 409
        if complete:
            url = f"/desk/studies/{study['study_id']}"
            assert reopened.get(url).status_code == reopened.post(url + "/replay").status_code == 409
        assert not sent


def test_lucky_leader_does_not_hide_a_regression_against_its_own_baseline(client, monkeypatch):
    first, second = case(client), case(client, "-0.5")
    draft = {"comparison_id": first["study_id"], "additional_ids": [second["study_id"]],
             "mode": "copilot", "repetitions": 2}
    preview = post(client, URL + "/preview", draft, 200)
    sent = []

    def choose(*, timeout, **payload):
        sent.append(payload)
        question = json.loads(payload["question"])
        if question["kind"] == "reply":
            return selection("insufficient")
        if question["kind"] == "revision" and question["actor"] == "reviewer":
            return selection("base")
        return selection("both")

    monkeypatch.setattr(provider, "call_tool", choose)
    review = post(client, URL, confirm(client, draft))["result"]
    assert review["preview_digest"] == preview["preview_digest"]
    assert len(sent) == review["calls"] == 52 and review["tokens"] == 364
    outbound = [p for group in preview["outbound"] for arm in group.values() for p in arm]
    assert all(p in outbound and p["model"] == "fictional-model-v3" for p in sent)
    assert all(word not in json.dumps(outbound) for word in ("EXAMPLE", "issuer", "refs"))
    for payload in outbound:
        question = json.loads(payload["question"])
        assert question.keys() <= {"evidence", "task", "actor", "kind", "parent_claim"}
        assert question["evidence"].keys() == {"decision_at", "margins_pct_A_B_C", "disputed_A_change_pp"}
    trials = review["trials"]
    assert len({t["run_id"] for t in trials}) == 16
    assert [t["protocol"] for t in trials[::4]] == ["single", "parallel", "parallel", "targeted"]
    assert all(t["budget"] == {"calls": 8, "seconds": 90, "repairs": 2} for t in trials)
    assert review["covered"] == 12 and review["regressions"] == 4
    challenger = review["protocols"]["challenger"]
    assert challenger["introduced_errors"] == challenger["regressions"] == 4
    assert challenger["unsupported"] == 2
    assert review["protocols"]["targeted"]["resolved_disputes"] == 2
    for row in trials:
        base = next(t for t in trials if t["run_id"] == row["baseline_id"])
        assert (base["protocol"], base["case"], base["repetition"]) == ("single", row["case"], row["repetition"])
        assert base["snapshot_digest"] == row["snapshot_digest"]
        if row["protocol"] == "challenger":
            assert row["grade"]["cause"] == "reasoning" and row["regression"]
            assert row["grade"]["unsupported"] == (row["case"] == 1)
            assert row["grade"]["missing"] == ["disputed"]
            assert row["difference"]["covered"] == -1
            assert row["difference"]["calls"] == 4


def test_ineligible_input_is_a_data_gap_not_a_model_failure(client):
    parent = case(client, cutoff="2025-02-15T04:59:59Z")
    draft = {"comparison_id": parent["study_id"], "mode": "copilot", "repetitions": 1}
    preview = post(client, URL + "/preview", draft, 200)
    assert preview["outbound"] is None
    study = post(client, URL, confirm(client, draft))
    assert study["status"] == "blocked"
    result = study["result"]
    assert result["blocked"] == 4 and result["calls"] == result["covered"] == 0
    assert result["failures"] == 0 and result["coverage"] == "0"
    assert all(t["grade"]["cause"] == "data" and "verified margins" in t["grade"]["finding"]
               for t in result["trials"])


def test_recent_cases_and_lucky_history_do_not_contaminate_forward_or_saved_grades(client, tmp_path):
    url = URL + "/context"
    assert client.get(url).json()["comparisons"] == []
    parent = case(client)
    request = {"comparison_id": parent["study_id"], "mode": "local"}
    study = post(client, URL, confirm(client, request))
    assert study["result"]["calls"] == 0 and study["result"]["outbound"] is None
    assert study["result"]["covered"] == 8 and study["result"]["model"] is None
    market.import_feed(Path("fixtures/market/manifest.json"), tmp_path / "archive")
    registration = {
        "action": "register", "mode": "historical", "feed_id": "example-eod",
        "symbol": "EXAMPLE-02", "benchmark": "EXAMPLE-INDEX", "probability": "0.8",
        "target_usd": "115", "cost_bps": "10", "start_session": "2025-05-07",
        "horizon_session": "2025-05-09", "deadline": "2025-05-09T22:00:00Z",
        "process": "failed", "rule": "open-close-v1", "tie_policy": "hit", "missing_policy": "expire",
    }
    endpoint = "/desk/outcomes"
    pending = post(client, endpoint, confirm(client, registration, endpoint))
    assert client.get(url).json()["outcomes"]["historical"]["pending"] == 1
    resolve = {"action": "resolve", "outcome_id": pending["outcome_id"], "feed_id": "example-eod"}
    post(client, endpoint, confirm(client, resolve, endpoint))
    context = client.get(url).json()
    assert [c["study_id"] for c in context["comparisons"]] == [parent["study_id"]]
    assert context["holdouts"] == [] and context["followups"] == []
    groups = context["outcomes"]
    assert groups["forward"]["total"] == groups["simulated"]["total"] == 0
    assert groups["historical"]["brier"] == "0.04" and groups["historical"]["process_failed"] == 1
    assert pending["outcome_id"] not in json.dumps(context)
    assert client.get("/desk/studies/" + study["study_id"]).json() == study


def test_holdout_requires_a_saved_lab_evaluation_and_never_exposes_feedback_or_approves(client, tmp_path):
    journal = Journal(tmp_path / "journal.db")
    parent = journal.create(Path("fixtures/example-01.json"), datetime(2026, 2, 2, tzinfo=UTC))
    url = "/desk/followups"
    draft = {"run_id": parent["run_id"], "question": "Show the calculation", "mode": "local"}
    follow = post(client, url, confirm(client, draft, url))
    receipt = post(client, "/desk/lab/feedback", {
        "study_id": follow["study_id"], "snapshot_digest": follow["snapshot_digest"],
        "claim_id": "FY2", "category": "omission", "note": "Hidden fictional note",
        "submission_id": str(uuid4())})
    candidate = post(client, "/desk/lab/candidates", {
        "receipt_id": receipt["receipt_id"], "strategy": "attribution", "submission_id": str(uuid4())})
    context = client.get(URL + "/context").json()
    assert context["followups"][0]["parent_id"] == parent["run_id"]
    assert context["holdouts"][0]["scores"] is None
    lock = {"candidate_id": candidate["candidate_id"], "mode": "replay"}
    result = post(client, "/desk/lab/evaluations", confirm(client, lock, "/desk/lab"))
    context = client.get(URL + "/context").json()
    holdout, = context["holdouts"]
    assert holdout["scores"] == result["summary"]["holdout"]
    assert holdout["mode"] == "replay" and holdout["study_id"] == follow["study_id"]
    assert holdout["status"] == "pending"
    assert all(key not in json.dumps(context) for key in ("Hidden fictional note", "statement", "expected"))
    assert client.post(URL + "/candidates", json=lock).status_code == 404
    assert lab.active_prompt(journal) == followup.BASE_PROMPT


def test_preview_binds_exposures_budget_model_and_distinct_cases(client, monkeypatch):
    parent = case(client)
    draft = {"comparison_id": parent["study_id"], "mode": "copilot"}
    for patch in ({"calls": 9}, {"repetitions": 0}, {"model": "client"},
                  {"calls": True}, {"release": True}, {"additional_ids": [parent["study_id"]]}):
        assert client.post(URL + "/preview", json=draft | patch).status_code == 422
    clone = case(client, "-2.000")
    assert client.post(URL + "/preview", json=draft | {"additional_ids": [clone["study_id"]]}).status_code == 409
    request = confirm(client, draft)
    for change in ({"calls": 3}, {"mode": "local"}, {"repetitions": 3}):
        assert client.post(URL, json=request | change).status_code == 409
    monkeypatch.setenv("RESEARCH_MODEL", "new-version")
    assert client.post(URL, json=request).status_code == 409


def test_missing_trial_log_can_never_turn_a_read_into_a_live_run(client, tmp_path, monkeypatch):
    draft = {"comparison_id": case(client)["study_id"], "mode": "copilot", "repetitions": 1}
    monkeypatch.setattr(provider, "call_tool", lambda **_: selection("both"))
    study = post(client, URL, confirm(client, draft))
    # Simulate an incomplete import with an intact outer digest. The public
    # read must refuse it before consulting any provider, even to fill a gap.
    with Journal(tmp_path / "journal.db").connect() as db:
        identity = study["study_id"]
        row = db.execute("SELECT frozen FROM studies WHERE study_id=?", (identity,)).fetchone()
        saved = json.loads(row["frozen"])
        saved["inputs"]["records"] = None
        db.execute("UPDATE studies SET frozen=?, snapshot_digest=? WHERE study_id=?",
                   (canonical(saved), fingerprint(saved), identity))
    monkeypatch.setattr(provider, "call_tool", lambda **_: pytest.fail("live request during read"))
    assert client.get(f"/desk/studies/{identity}").status_code == 409
    assert client.post(f"/desk/studies/{identity}/replay").status_code == 409


def test_call_ceiling_is_a_regression_not_an_invented_claim(client, monkeypatch):
    draft = {"comparison_id": case(client)["study_id"], "mode": "copilot", "repetitions": 1, "calls": 1}
    monkeypatch.setattr(provider, "call_tool", lambda **_: selection("both"))
    result = post(client, URL, confirm(client, draft))["result"]
    assert result["calls"] == 1 and result["coverage"] == "0.25"
    assert result["regressions"] == result["failures"] == 3
    assert result["introduced_errors"] == result["unsupported"] == 0
    assert [t["reason"] for t in result["trials"]] == [None, "call_limit", "call_limit", "call_limit"]


def test_better_aggregate_still_shows_lost_case_uncertain_cause_and_repaired_attempt(client, monkeypatch):
    cases = [case(client, shock)["study_id"] for shock in ("-1", "-2", "-3")]
    draft = {"comparison_id": cases[0], "additional_ids": cases[1:], "mode": "copilot", "repetitions": 1}
    invalid = True

    def choose(**payload):
        nonlocal invalid
        q = json.loads(payload["question"])
        shock = q["evidence"]["disputed_A_change_pp"]
        if "unique leader" in q["task"]:
            if invalid:
                invalid = False
                raise provider.ProviderError("Invalid provider arguments.")
            return selection({"-1": "both", "-2": "insufficient", "-3": "base"}[shock])
        if q["kind"] == "revision" and shock == "-1":
            return selection("insufficient")
        return selection("both")

    monkeypatch.setattr(provider, "call_tool", choose)
    result = post(client, URL, confirm(client, draft))["result"]
    assert result["repairs"] == 1 and result["tokens"] is None
    single, challenger = result["protocols"]["single"], result["protocols"]["challenger"]
    assert single["covered"] == 1 and challenger["covered"] == 2 and challenger["regressions"] == 1
    assert single["abstentions"] == 1 and single["unsupported"] == 1
    rows = result["trials"]
    assert [r["grade"]["cause"] for r in rows if r["protocol"] == "single"] == [None, "unresolved", "retrieval"]
    assert [r["case"] for r in rows if r["protocol"] == "challenger" and r["regression"]] == [1]
    assert challenger["resolved_disputes"] == 2
    assert challenger["gained_disputes"] == 2 and challenger["lost_disputes"] == 1
