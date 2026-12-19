import json
from copy import deepcopy
from dataclasses import replace
from threading import Barrier, Event
from time import monotonic
from uuid import uuid4

import pytest


def case():
    from research.peers import Evidence

    return Evidence(decision_at="2025-05-03T05:00:00Z", snapshot_digest="a" * 64,
                    refs=("first#income", "second#income", "third#income"),
                    margins_pct=("12.0", "11.0", "9.0"), shock_pp="-2.0")


@pytest.mark.parametrize("protocol, kinds", [
    ("single", ["initial"]),
    ("parallel", ["initial", "initial"]),
    ("targeted", ["initial", "initial", "question", "reply", "revision"]),
    ("challenger", ["initial", "initial", "challenge", "reply", "revision"]),
])
def test_local_protocol_preserves_originals_without_model(protocol, kinds):
    from research.peers import replay_protocol, run_protocol

    run_id = str(uuid4())
    trial = run_protocol(case(), run_id=run_id, protocol=protocol, model=None)
    assert trial["model"] is None and trial["status"] == "completed"
    assert trial["usage"] == {"calls": 0, "repairs": 0, "latency_ms": 0, "tokens": 0, "cost": "0"}
    assert [m["kind"] for m in trial["exchange"]] == kinds
    seen = set()
    for msg in trial["exchange"]:
        assert msg["run_id"] == run_id and msg["snapshot_digest"] == "a" * 64
        assert msg["refs"] == list(case().refs)
        assert msg["parent_id"] in seen if msg["round"] else msg["parent_id"] is None
        seen.add(msg["id"])
    assert len(seen) == len(kinds)
    assert replay_protocol(case(), trial, run_id=run_id) == trial


def selection(claim="both"):
    return {"arguments": {"claim": claim},
            "usage": {"calls": 1, "latency_ms": 1, "tokens": 12, "cost": None}}


def test_sealed_roles_receive_only_previewed_inputs_before_exchange():
    from research.peers import preview_protocol, replay_protocol, run_protocol

    barrier = Barrier(2, timeout=2)
    outbound = []
    run_id = str(uuid4())
    options = {"protocol": "challenger", "model": "test-model"}
    preview = preview_protocol(case(), **options)

    def choose(*, timeout, **request):
        outbound.append(request)
        if len(outbound) <= 2:
            barrier.wait()
        return selection("disputed")

    trial = run_protocol(case(), run_id=run_id, **options, call_tool=choose)
    assert trial["status"] == "completed"
    assert all(req in preview for req in outbound)
    questions = [json.loads(req["question"]) for req in outbound]
    assert questions[0]["evidence"] == questions[1]["evidence"] == questions[-1]["evidence"]
    assert questions[0]["task"] != questions[1]["task"]
    assert all("parent_claim" not in q for q in questions[:2])
    assert all(q["parent_claim"] == "disputed" for q in questions[2:])
    assert trial["usage"]["calls"] == 5 and trial["usage"]["tokens"] == 60
    assert trial["usage"]["cost"] is None
    assert replay_protocol(case(), trial, run_id=run_id) == trial


@pytest.mark.parametrize("limit,calls,repairs,reason", [
    (8, 4, 2, "repair_limit"), (3, 3, 1, "call_limit"), (1, 0, 0, "call_limit"),
])
def test_invalid_arguments_share_one_repair_and_call_budget(limit, calls, repairs, reason):
    from research.peers import Budget, replay_protocol, run_protocol

    def invented_reference(**kwargs):
        response = selection()
        response["arguments"]["refs"] = ["unreviewed"]
        return response

    identity = str(uuid4())
    result = run_protocol(case(), protocol="challenger", model="test", run_id=identity,
                          budget=Budget(calls=limit), call_tool=invented_reference)
    assert result["status"] == "failed" and result["reason"] == reason
    assert result["usage"]["calls"] == calls and result["usage"]["repairs"] == repairs
    assert len(result["attempts"]) == calls
    assert not result["exchange"] and "unreviewed" not in json.dumps(result)
    assert replay_protocol(case(), result, run_id=identity) == result


def test_total_deadline_does_not_wait_for_a_stuck_role_or_publish_its_peer():
    from research.peers import Budget, replay_protocol, run_protocol

    release = Event()

    def stuck(*, question, **other):
        if json.loads(question)["actor"] == "reviewer":
            release.wait(1)
        return selection()

    identity = str(uuid4())
    start = monotonic()
    try:
        result = run_protocol(case(), protocol="targeted", run_id=identity, model="test",
                              budget=Budget(seconds=0.1), call_tool=stuck)
        assert monotonic() - start < 0.8
    finally:
        release.set()
    assert result["reason"] == "deadline" and result["status"] == "failed"
    assert result["usage"]["calls"] == 2 and result["usage"]["tokens"] is None
    assert not result["exchange"]
    assert replay_protocol(case(), result, run_id=identity) == result


@pytest.mark.parametrize("changes", [
    {"margins_pct": ("12", "11", "unreviewed prose")},
    {"decision_at": "2025-05-03T05:00:00Z extra"},
    {"shock_pp": "NaN"},
    {"refs": ()},
])
def test_trial_evidence_cannot_smuggle_unreviewed_content(changes):
    from research.peers import preview_protocol

    with pytest.raises(ValueError):
        preview_protocol(replace(case(), **changes), model="test", protocol="single")


def test_replay_rejects_foreign_links_and_inconsistent_attempts():
    from research.journal import IntegrityError
    from research.peers import replay_protocol, run_protocol

    identity = str(uuid4())
    trial = run_protocol(case(), protocol="challenger", run_id=identity, model="test",
                         call_tool=lambda **request: selection())
    with pytest.raises(IntegrityError):
        replay_protocol(case(), trial, run_id=str(uuid4()))
    for key, value in (("parent_id", "other"), ("snapshot_digest", "b" * 64),
                       ("refs", ["other#income"]), ("retry_id", trial["exchange"][0]["retry_id"])):
        changed = deepcopy(trial)
        changed["exchange"][-1][key] = value
        with pytest.raises(IntegrityError):
            replay_protocol(case(), changed, run_id=identity)
    for key, value in (("outcome", "invalid"), ("tokens", -1), ("claim", "unknown")):
        changed = deepcopy(trial)
        changed["attempts"][0][key] = value
        with pytest.raises(IntegrityError):
            replay_protocol(case(), changed, run_id=identity)


def test_matched_trials_keep_failed_selections_and_deduplicate_repaired_claims():
    from research.peers import Budget, run_protocol
    from research.provider import ProviderError

    requests = []
    trials = []
    budget = Budget(calls=6)
    for protocol in ("single", "parallel", "targeted", "challenger"):
        first = True

        def choose(*, timeout, **request):
            nonlocal first
            requests.append(request)
            question = json.loads(request["question"])
            if first and question["actor"] == "analyst":
                first = False
                raise ProviderError("Invalid provider arguments.")
            return selection()

        trial = run_protocol(case(), protocol=protocol, model="test", run_id=str(uuid4()),
                             budget=budget, call_tool=choose)
        trials.append(trial)
        assert trial["status"] == "completed"
        assert trial["usage"]["repairs"] == 1 and trial["usage"]["tokens"] is None
        analyst = trial["exchange"][0]
        attempts = [a for a in trial["attempts"] if a["retry_id"] == analyst["retry_id"]]
        assert [a["outcome"] for a in attempts] == ["invalid", "selected"]
    assert [t["usage"]["calls"] for t in trials] == [2, 3, 6, 6]
    assert len({json.dumps(json.loads(r["question"])["evidence"]) for r in requests}) == 1
    assert len({json.dumps(r["parameters"]) for r in requests}) == 1
    assert {r["name"] for r in requests} == {"read_margin_scenarios"}
