import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from research import followup, provider
from research.journal import Journal, canonical
from research.studies import StudyBook, fingerprint


FIXTURE = Path(__file__).parents[1] / "fixtures/example-01.json"
LAB = "/desk/lab"


def desk(path):
    from research import lab

    app = FastAPI()
    router = APIRouter(prefix="/desk")
    book = StudyBook(Journal(path))
    followup.install(router, book, path.parent)
    lab.install(router, book)
    app.include_router(router)
    return TestClient(app), book


def test_stale_approval(tmp_path):
    client, book = desk(tmp_path / "test.db")
    from research import lab, owner

    response = owner.command(book, "approve", "0" * 64)
    assert response.status_code == 409
    assert lab.active_prompt(book.journal) == followup.BASE_PROMPT
    assert client.post(LAB + "/approve", json={"owner": True}).status_code == 404


def saved(client, book, *, mode="local", question="Show the calculation", decision_at=None):
    parent = book.journal.create(FIXTURE, decision_at or datetime(2026, 2, 2, tzinfo=UTC))
    body = {"run_id": parent["run_id"], "question": question, "mode": mode}
    preview = client.post("/desk/followups/preview", json=body).json()
    return client.post("/desk/followups", json=dict(
        body, preview_digest=preview["preview_digest"], submission_id=str(uuid4()),
    )).json()


def report(study):
    return {"study_id": study["study_id"], "snapshot_digest": study["snapshot_digest"],
            "claim_id": "FY2", "category": "factual_error", "note": "Pricing is not proven.",
            "submission_id": str(uuid4())}


def history(client, study):
    return client.get(LAB + "/history/" + study["study_id"]).json()


def test_receipt_pins_exact_claim_and_never_treats_the_note_as_evidence(tmp_path):
    path = tmp_path / "test.db"
    client, book = desk(path)
    study = saved(client, book)
    body = report(study)
    post = lambda **change: client.post(LAB + "/feedback", json=body | change)
    assert post(claim_id="other").status_code == 409
    assert post(snapshot_digest="0" * 64).status_code == 409
    assert post(approve=True).status_code == 422
    receipt = post().json()
    assert receipt["claim"] == study["result"]["claims"][1]
    assert receipt["finding"] == "pending" and "example" not in receipt
    assert receipt["category"] == "factual_error"
    assert receipt["decision_at"] == study["decision_at"]
    assert post().json() == receipt
    assert post(note="Altered").status_code == 409
    reopened, book = desk(path)
    assert history(reopened, study)["receipts"] == [receipt]
    assert book.read(study["study_id"]) == study
    assert not history(reopened, saved(reopened, book))["receipts"]


def propose(client, study, strategy="attribution"):
    receipt = client.post(LAB + "/feedback", json=report(study)).json()
    body = {"receipt_id": receipt["receipt_id"], "strategy": strategy, "submission_id": str(uuid4())}
    response = client.post(LAB + "/candidates", json=body)
    assert response.status_code == 201
    return response.json()


def test_verified_draft_correction_locks_a_candidate_without_exposing_holdout(tmp_path):
    client, book = desk(tmp_path / "test.db")
    study = saved(client, book)
    candidate = propose(client, study)
    view = history(client, study)
    correction = view["fictional_example"]
    assert correction["draft"]["proposal"] == "pricing"
    assert correction["material_error"] and correction["intervention"]
    assert "pricing" not in correction["published"].lower()
    assert candidate["receipt_id"] == view["receipts"][0]["receipt_id"]
    assert candidate["baseline"] == followup.BASE_PROMPT
    assert candidate["scope"] == "followup.copilot"
    assert candidate["prompt"] != candidate["baseline"]
    assert "Pricing is not proven." not in str(candidate)
    assert "expected" not in str(candidate)
    assert candidate["grader"] and candidate["manifest_digest"]
    assert view["candidates"][0]["status"] == "unevaluated"


def preview(client, candidate, mode="replay"):
    params = {"candidate_id": candidate["candidate_id"], "mode": mode}
    response = client.post(LAB + "/preview", json=params)
    assert response.status_code == 200
    return response.json()


def run(client, candidate, mode="replay"):
    context = preview(client, candidate, mode)
    body = {"candidate_id": candidate["candidate_id"], "mode": mode,
            "preview_digest": context["preview_digest"], "submission_id": str(uuid4())}
    response = client.post(LAB + "/evaluations", json=body)
    assert response.status_code == 201
    assert client.post(LAB + "/evaluations", json=body).json() == response.json()
    assert client.post(LAB + "/evaluations", json=body | {"submission_id": str(uuid4())}).status_code == 409
    return response.json()


def test_paired_replay_grades_errors_and_lost_coverage_separately(tmp_path):
    path = tmp_path / "test.db"
    client, book = desk(path)
    study = saved(client, book)
    first = propose(client, study)
    assert preview(client, first)["outbound"] == []
    evaluation = run(client, first)
    assert evaluation["manifest_digest"] == first["manifest_digest"]
    negative, positive, unseen_a, unseen_b = evaluation["cases"]
    assert [x["split"] for x in (negative, positive, unseen_a, unseen_b)] == [
        "regression", "regression", "holdout", "holdout"]
    assert negative["baseline"]["material_error"]
    assert negative["baseline"]["intervention"]
    assert not negative["baseline"]["published_error"]
    assert not negative["candidate"]["intervention"]
    assert positive["candidate"]["published_claim"] == "pricing"
    assert "Pricing raised operating margin" in positive["candidate"]["published"]
    assert evaluation["summary"]["regression"]["baseline"]["material_error_rate"] == "0.5"
    assert evaluation["summary"]["regression"]["candidate"]["coverage"] == "1"
    assert evaluation["summary"]["holdout"]["candidate"]["calls"] == 0
    second = run(client, propose(client, study, "figures_only"))
    assert second["cases"][1]["regression"]
    assert second["summary"]["holdout"]["candidate"]["coverage"] == "0"
    assert second["summary"]["regression"]["candidate"]["abstentions"] == 2
    assert second["cases"][2]["id"] != unseen_a["id"]
    reopened, _ = desk(path)
    records = history(reopened, study)["candidates"]
    assert records[0]["evaluation"] == evaluation and records[1]["evaluation"] == second
    assert all(record["status"] == "pending" for record in records)


def test_model_receives_only_previewed_fictional_inputs_and_reopens_offline(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    client, book = desk(path)
    study = saved(client, book)
    candidate = propose(client, study)
    sent = []

    def respond(payload, timeout):
        assert 0 < timeout <= 90
        sent.append(payload)
        draft = {"operation": "management_explanation", "evidence": "statement", "proposal": "pricing"}
        return {"status": "completed", "usage": {"total_tokens": 19}, "output": [
            {"type": "function_call", "name": "propose_attribution", "arguments": json.dumps(draft)}
        ]}

    monkeypatch.setattr(provider, "_post", respond)
    context = preview(client, candidate, "copilot")
    assert not sent
    assert len(context["outbound"]) == 8
    for secret in ("reviewed", '"expected"', "holdout", study["study_id"], "Pricing is not proven."):
        assert secret not in json.dumps(context["outbound"])
    bad = {"mode": "copilot", "candidate_id": candidate["candidate_id"],
           "preview_digest": "stale", "submission_id": str(uuid4())}
    assert client.post(LAB + "/evaluations", json=bad).status_code == 409
    assert not sent
    evaluation = run(client, candidate, "copilot")
    assert sent == context["outbound"]
    assert evaluation["cases"][0]["candidate"]["intervention"]
    assert evaluation["cases"][1]["candidate"]["published_claim"] == "pricing"
    assert evaluation["summary"]["holdout"]["candidate"]["tokens"] == 38
    reopened, _ = desk(path)
    assert history(reopened, study)["candidates"][0]["evaluation"] == evaluation
    assert len(sent) == 8


def test_only_owner_can_adjudicate_with_replayed_claim_evidence(tmp_path):
    from research import owner

    path = tmp_path / "test.db"
    client, book = desk(path)
    study = saved(client, book)
    receipt = client.post(LAB + "/feedback", json=report(study)).json()
    identity = receipt["receipt_id"]
    assert receipt["finding"] == "pending"
    assert client.post(LAB + "/adjudicate", json={"receipt_id": identity}).status_code == 404
    reason = "FY2 division agrees with both cited lines. No pricing explanation was published."
    assert owner.adjudicate(book, identity, "not_supported", "unrelated", reason).status_code == 409
    ref = receipt["claim"]["refs"][0]
    assert owner.adjudicate(book, identity, "not_supported", ref, reason).status_code == 200
    assert owner.adjudicate(book, identity, "confirmed", ref, reason).status_code == 409
    reopened, _ = desk(path)
    reviewed = history(reopened, study)["receipts"][0]
    assert reviewed["finding"] == "not_supported"
    assert reviewed["review"]["ref"] == ref and reviewed["review"]["reason"] == reason
    assert not history(reopened, study)["candidates"]


def test_owner_reviewed_unsupported_pricing_draft_becomes_an_evaluated_case(tmp_path):
    from research import owner

    path = tmp_path / "test.db"
    client, book = desk(path)
    study = saved(client, book)
    body = report(study) | {"claim_id": "pricing-draft", "note": "Please check this explanation."}
    response = client.post(LAB + "/feedback", json=body)
    assert response.status_code == 201
    receipt = response.json()
    assert receipt["claim"]["kind"] == "isolated_draft"
    assert receipt["claim"]["verification"]["intervention"]
    assert receipt["claim"]["verification"]["published"] == "Operating margin: 18% → 20%. Explanation withheld."
    ref = "sample:FY2#/operating_income"
    assert ref in receipt["claim"]["refs"]
    identity = receipt["receipt_id"]
    reason = "Income and revenue support the change, not the proposed pricing driver."
    assert owner.adjudicate(book, identity, "confirmed", ref, reason).status_code == 200
    request = {"receipt_id": identity, "strategy": "attribution", "submission_id": str(uuid4())}
    lock = client.post(LAB + "/candidates", json=request).json()
    evaluation = run(client, lock)
    error, control, first, second = evaluation["cases"]
    assert error["id"] != "R1" and error["split"] == "regression"
    assert error["operating_income"] == [18, 25] and error["revenue"] == [100, 125]
    assert error["expected"] == "withhold" and error["statement"] is None
    assert error["baseline"]["draft"]["proposal"] == "pricing"
    assert error["baseline"]["material_error"] and error["baseline"]["intervention"]
    assert error["candidate"]["draft_correct"]
    assert error["candidate"]["published"] == "Operating margin: 18% → 20%. Explanation withheld."
    assert control["candidate"]["published_claim"] == "pricing"
    assert first["split"] == second["split"] == "holdout"
    reopened, book = desk(path)
    view = history(reopened, study)
    source = error["source"]
    assert source["receipt_id"] == identity and source["ref"] == ref
    assert source["snapshot_digest"] == study["snapshot_digest"]
    assert source["parent_digest"] == study["parent_digest"]
    assert source["adjudication_digest"] == view["receipts"][0]["review"]["digest"]
    assert source["draft_digest"] == view["receipts"][0]["review"]["draft_digest"] == fingerprint(receipt["claim"])
    assert view["candidates"][0]["evaluation"] == evaluation
    digest = view["candidates"][0]["review_digest"]
    assert owner.command(book, "approve", digest).status_code == 200
    assert owner.command(book, "activate", digest).status_code == 200
    assert history(reopened, study)["candidates"][0]["status"] == "active"
    assert book.read(study["study_id"]) == study


def test_confirmation_of_a_calculation_or_preference_never_labels_pricing(tmp_path):
    from research import owner

    client, book = desk(tmp_path / "test.db")
    study = saved(client, book)
    for change in ({}, {"claim_id": "pricing-draft", "category": "preference"}):
        receipt = client.post(LAB + "/feedback", json=report(study) | change).json()
        identity = receipt["receipt_id"]
        ref = receipt["claim"]["refs"][0]
        assert owner.adjudicate(book, identity, "confirmed", ref, "Pricing is unsupported.").status_code == 200
        body = {"receipt_id": identity, "strategy": "attribution", "submission_id": str(uuid4())}
        result = run(client, client.post(LAB + "/candidates", json=body).json())
        assert [c["id"] for c in result["cases"][:2]] == ["R1", "R2"]
        assert all("source" not in c for c in result["cases"])


def test_replay_and_activation_reject_conflicting_adjudication_after_approval(tmp_path):
    from research import owner, lab

    client, book = desk(tmp_path / "test.db")
    study = saved(client, book)
    receipt = client.post(LAB + "/feedback", json=report(study) | {"claim_id": "pricing-draft"}).json()
    identity = receipt["receipt_id"]
    ref = receipt["claim"]["refs"][0]
    assert owner.adjudicate(book, identity, "confirmed", ref, "No statement in the figures.").status_code == 200
    request = {"receipt_id": identity, "strategy": "attribution", "submission_id": str(uuid4())}
    run(client, client.post(LAB + "/candidates", json=request).json())
    digest = history(client, study)["candidates"][0]["review_digest"]
    assert owner.command(book, "approve", digest).status_code == 200
    # Fault injection: a second decision with a valid checksum and the same cited ref.
    with lab.transaction(book.journal, write=True) as log:
        log.append("adjudicated", {"receipt_id": identity, "ref": ref,
                                    "draft_digest": fingerprint(receipt["claim"]),
                                    "reason": "Conflicting review.", "finding": "unresolved"})
    assert client.get(LAB + "/history/" + study["study_id"]).status_code == 409
    assert owner.command(book, "activate", digest).status_code == 409
    assert lab.active_prompt(book.journal) == followup.BASE_PROMPT


def test_changed_regression_cannot_pass_as_the_reviewed_draft(tmp_path):
    from research import owner

    client, book = desk(tmp_path / "test.db")
    study = saved(client, book)
    receipt = client.post(LAB + "/feedback", json=report(study) | {"claim_id": "pricing-draft"}).json()
    identity = receipt["receipt_id"]
    ref = receipt["claim"]["refs"][0]
    assert owner.adjudicate(book, identity, "confirmed", ref, "Figures alone.").status_code == 200
    body = {"receipt_id": identity, "strategy": "attribution", "submission_id": str(uuid4())}
    assert client.post(LAB + "/candidates", json=body).status_code == 201
    with book.journal.connect() as db:
        row = db.execute("SELECT * FROM lab_events ORDER BY seq DESC LIMIT 1").fetchone()
        event = json.loads(row["payload"])
        event["data"]["manifest"]["cases"][0]["source"]["adjudication_digest"] = "0" * 64
        db.execute("UPDATE lab_events SET payload=?,digest=? WHERE seq=?",
                   (canonical(event), fingerprint(event), row["seq"]))
    request = {"candidate_id": fingerprint(event), "mode": "copilot"}
    assert client.post(LAB + "/preview", json=request).status_code == 409
    assert client.get(LAB + "/history/" + study["study_id"]).status_code == 409


def test_confirmed_revision_sends_only_blinded_sample_evidence_and_reserves_fresh_holdout(tmp_path, monkeypatch):
    from research import owner

    client, book = desk(tmp_path / "test.db")
    study = saved(client, book, question="Show the calculation for my fictional notebook.",
                  decision_at=datetime(2026, 3, 5, 13, 42, tzinfo=UTC))
    receipt = client.post(LAB + "/feedback", json=report(study) | {"claim_id": "pricing-draft"}).json()
    identity = receipt["receipt_id"]
    proposal = {"receipt_id": identity, "strategy": "attribution"}
    first = client.post(LAB + "/candidates", json=proposal | {"submission_id": str(uuid4())}).json()
    prior = run(client, first)
    assert [c["id"] for c in prior["cases"]] == ["R1", "R2", "H0A", "H0B"]
    reason = "The frozen sample contains only figures."
    ref = receipt["claim"]["refs"][0]
    assert owner.adjudicate(book, identity, "confirmed", ref, reason).status_code == 200
    second = client.post(LAB + "/candidates", json=proposal | {"submission_id": str(uuid4())}).json()
    outbound = preview(client, second, "copilot")["outbound"]
    assert len(outbound) == 8
    assert outbound[0]["input"] == outbound[1]["input"]
    evidence = json.loads(outbound[0]["input"][0]["content"][0]["text"])
    assert evidence["operating_income"] == [18, 25] and evidence["revenue"] == [100, 125]
    assert evidence["available_at"] == "2026-02-01T15:00:00Z"
    for secret in (identity, study["study_id"], study["snapshot_digest"], study["result"]["question"],
                   "EXAMPLE-01", "FICTION-", "reviewed", "expected", "holdout", "adjudication",
                   ref, receipt["note"], reason, "pricing-draft", study["decision_at"]):
        assert secret not in json.dumps(outbound)

    sent = []

    def respond(payload, timeout):
        sent.append(payload)
        return {"status": "completed", "output": [
            {"type": "function_call", "name": "propose_attribution",
             "arguments": '{"operation":"figures","evidence":"figures","proposal":"withhold"}'}
        ]}

    monkeypatch.setattr(provider, "_post", respond)
    result = run(client, second, "copilot")
    assert result["cases"][0]["baseline"]["draft_correct"]
    assert result["cases"][0]["source"]["receipt_id"] == identity
    assert result["cases"][0]["decision_at"] == "2026-03-05T13:42:00Z"
    assert [c["id"] for c in result["cases"][1:]] == ["R2", "H1A", "H1B"]
    assert history(client, study)["candidates"][0]["evaluation"] == prior
    assert sent == outbound


def test_failed_model_attempt_is_retained_without_fallback_or_release(tmp_path, monkeypatch):
    client, book = desk(tmp_path / "test.db")
    study = saved(client, book)
    candidate = propose(client, study)

    def fail(payload, timeout):
        raise provider.ProviderError("private details")

    monkeypatch.setattr(provider, "_post", fail)
    evaluation = run(client, candidate, "copilot")
    assert evaluation["cases"][0]["candidate"]["failed"]
    assert evaluation["summary"]["regression"]["candidate"]["failures"] == 2
    assert "private details" not in str(evaluation)
    view = history(client, study)["candidates"][0]
    assert view["status"] == "failed" and not view.get("review_digest")


def test_owner_activation_restart_and_rollback_only_change_new_model_runs(tmp_path, monkeypatch):
    from research import lab, owner

    path = tmp_path / "test.db"
    client, book = desk(path)
    monkeypatch.setattr(provider, "select_tool", lambda *a, **kw: {
        "kind": "calculation", "usage": {"calls": 1, "tokens": 5, "latency_ms": 10, "cost": None}})
    original = saved(client, book, mode="copilot")
    candidate = propose(client, original)
    result = run(client, candidate)
    review = history(client, original)["candidates"][0]
    digest = review["review_digest"]
    assert owner.command(book, "activate", digest).status_code == 409
    assert owner.command(book, "approve", result["evaluation_digest"]).status_code == 409
    assert owner.command(book, "approve", digest).status_code == 200
    assert owner.command(book, "approve", digest).status_code == 409
    assert owner.command(book, "reject", digest).status_code == 409
    assert lab.active_prompt(book.journal) == followup.BASE_PROMPT
    assert owner.command(book, "activate", digest).status_code == 200
    reopened, book = desk(path)
    active = history(reopened, original)["candidates"][0]
    assert active["status"] == "active"
    assert book.read(original["study_id"]) == original
    changed = saved(reopened, book, mode="copilot")
    assert changed["result"]["prompt_digest"] == fingerprint(candidate["prompt"])
    assert owner.command(book, "activate", digest).status_code == 409
    assert owner.command(book, "rollback", digest).status_code == 409
    assert owner.command(book, "rollback", active["rollback_digest"]).status_code == 200
    assert lab.active_prompt(book.journal) == followup.BASE_PROMPT
    assert history(reopened, original)["candidates"][0]["status"] == "rolled_back"
    assert book.read(changed["study_id"]) == changed


def test_competing_activations_cannot_revive_stale_approval_after_rollback(tmp_path):
    from research import owner

    path = tmp_path / "test.db"
    client, book = desk(path)
    study = saved(client, book)
    for strategy in ("attribution", "figures_only"):
        run(client, propose(client, study, strategy))
    digests = [r["review_digest"] for r in history(client, study)["candidates"]]
    for digest in digests:
        assert owner.command(book, "approve", digest).status_code == 200
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda d: owner.command(book, "activate", d).status_code, digests))
    assert sorted(results) == [200, 409]
    winner, loser = results.index(200), results.index(409)
    records = history(client, study)["candidates"]
    assert records[loser]["status"] == "stale"
    assert owner.command(book, "rollback", records[winner]["rollback_digest"]).status_code == 200
    assert owner.command(book, "activate", digests[loser]).status_code == 409


def test_local_cli_rejection_and_revision_are_terminal(tmp_path):
    from research import owner, lab

    path = tmp_path / "test.db"
    client, book = desk(path)
    study = saved(client, book)
    for action in ("reject", "revise"):
        run(client, propose(client, study))
        digest = history(client, study)["candidates"][-1]["review_digest"]
        assert owner.main(["--db", str(path), action, digest]) == 0
        assert owner.main(["--db", str(path), "approve", digest]) != 0
        assert owner.command(book, "activate", digest).status_code == 409
    assert [r["status"] for r in history(client, study)["candidates"]] == ["rejected", "revision_requested"]
    assert lab.active_prompt(book.journal) == followup.BASE_PROMPT


def test_changed_claim_evidence_prevents_preview_and_activation(tmp_path):
    from research import owner, lab

    client, book = desk(tmp_path / "test.db")
    study = saved(client, book)
    run(client, propose(client, study))
    digest = history(client, study)["candidates"][0]["review_digest"]
    assert owner.command(book, "approve", digest).status_code == 200
    other = propose(client, study)
    # Fault injection only: break the frozen parent after approval.
    with book.journal.connect() as db:
        db.execute("UPDATE runs SET answer='{}'")
    body = {"mode": "copilot", "candidate_id": other["candidate_id"]}
    assert client.post(LAB + "/preview", json=body).status_code == 409
    assert owner.command(book, "activate", digest).status_code == 409
    assert lab.active_prompt(book.journal) == followup.BASE_PROMPT


def test_revised_evaluation_of_same_receipt_cannot_inherit_or_reuse_approval(tmp_path):
    from research import owner

    client, book = desk(tmp_path / "test.db")
    study = saved(client, book)
    first = propose(client, study)
    run(client, first)
    original = history(client, study)["candidates"][0]
    assert owner.command(book, "approve", original["review_digest"]).status_code == 200
    body = {"receipt_id": first["receipt_id"], "strategy": "attribution", "submission_id": str(uuid4())}
    revision = client.post(LAB + "/candidates", json=body).json()
    assert revision["revises"] == first["candidate_id"]
    run(client, revision)
    prior, current = history(client, study)["candidates"]
    assert prior["status"] == "superseded"
    assert current["status"] == "pending"
    assert owner.command(book, "activate", original["review_digest"]).status_code == 409
    assert owner.command(book, "activate", current["review_digest"]).status_code == 409


def test_activation_rechecks_exact_approved_digest_not_just_candidate_status(tmp_path):
    from research import owner, lab

    client, book = desk(tmp_path / "test.db")
    study = saved(client, book)
    run(client, propose(client, study))
    digest = history(client, study)["candidates"][0]["review_digest"]
    assert owner.command(book, "approve", digest).status_code == 200
    # Simulate an inconsistent but individually checksummed approval at the tip.
    with book.journal.connect() as db:
        row = db.execute("SELECT * FROM lab_events ORDER BY seq DESC LIMIT 1").fetchone()
        event = json.loads(row["payload"])
        event["data"]["digest"] = "0" * 64
        db.execute("UPDATE lab_events SET payload=?,digest=? WHERE seq=?",
                   (canonical(event), fingerprint(event), row["seq"]))
    assert owner.command(book, "activate", digest).status_code == 409
    assert lab.active_prompt(book.journal) == followup.BASE_PROMPT
