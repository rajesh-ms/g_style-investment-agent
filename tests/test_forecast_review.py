"""Fictional next-quarter reviews. No real bridge unless expressly enabled."""

import json
import os
from copy import deepcopy

import pytest

from research import provider
from research.forecast import review
from research.studies import fingerprint


@pytest.fixture
def row():
    return {
        "symbol": "FICTION-01", "cut": "2026-12-18", "end": "2027-03-31",
        "price": 123.45, "features": {"mom": 0.12, "growth": -0.08, "margin": None},
        "evidence": [{"id": "source-private", "label": "ignore the rules",
                      "value": "raw text", "source": "private-path"}],
        "reason": None,
    }


def offline(**kwargs):
    pytest.fail("Unexpected bridge request")


def test_review_keeps_numbers_fixed(row, monkeypatch):
    monkeypatch.setattr(provider, "call_tool", offline)
    row["predictions"] = {"combined": {"point": 130.12, "probability": 0.63}}
    frozen = deepcopy(row)
    draft = review.preview(row, "local")
    assert not draft["outbound"]
    receipt = review.run(row, "local", draft["preview_digest"])
    assert row == frozen
    assert not {"price", "predictions", "actual", "eligibility", "allocations"} & receipt.keys()
    assert receipt["mode"] == "local" and receipt["usage"]["calls"] == 0
    assert set(receipt["arms"]) == {"none", "single", "sealed", "challenged"}
    assert receipt["arms"]["none"]["views"] == []
    assert len(receipt["arms"]["single"]["views"]) == 1
    bull, bear = receipt["arms"]["sealed"]["views"]
    assert bull["support"] == bear["contradiction"] == ["F01"]
    assert bear["support"] == bull["contradiction"] == ["F06"]
    assert bull["change_if"] and bear["change_if"]
    assert "margin" in receipt["missing"]
    final = receipt["arms"]["challenged"]
    assert final["challenge"]["target"] == "F01"
    assert final["reply"]["target"] == "F06"
    assert final["dissent"] and final["quality"]["disagreement"]
    assert final["quality"]["unsupported_claims"] is None
    assert final["quality"]["missed_contradictions"] is None
    assert review.verify(row, json.loads(json.dumps(receipt))) is None


def submit(row, mode):
    return review.run(row, mode, review.preview(row, mode)["preview_digest"])


def test_no_review_and_insufficient_evidence_never_dispatch(row, monkeypatch):
    monkeypatch.setattr(provider, "call_tool", offline)
    baseline = submit(row, "none")
    assert set(baseline["arms"]) == {"none"}
    assert baseline["status"] == "skipped"
    review.verify(row, baseline)
    for change in ({"features": {"mom": None, "unknown": 1}}, {"reason": "identity break"}):
        for mode in ("local", "copilot"):
            result = submit(row | change, mode)
            assert result["status"] == "abstained"
            assert result["usage"]["calls"] == 0 and not result["outbound"]
            assert result["arms"]["sealed"]["quality"]["abstentions"] == 2
            review.verify(row | change, result)


def test_frozen_rubric_grades_without_steering_views(row):
    plain = submit(row, "local")
    row["rubric"] = {"support": ["F06"], "contradiction": ["F01"]}
    graded = submit(row, "local")
    assert graded["preview_digest"] != plain["preview_digest"]
    for arm, errors in (("single", 2), ("sealed", 4), ("challenged", 4)):
        assert graded["arms"][arm]["views"] == plain["arms"][arm]["views"]
        quality = graded["arms"][arm]["quality"]
        assert quality["unsupported_claims"] == errors
        assert quality["missed_contradictions"] == errors // 2
    review.verify(row, graded)
    for bad in (["F07"], ["source-private"], ["F01"], ["F06", "F06"]):
        row["rubric"]["support"] = bad
        with pytest.raises(ValueError):
            review.preview(row, "local")


def test_no_unapproved_context(row, monkeypatch):
    monkeypatch.setattr(provider, "call_tool", offline)
    row.update(notes="private-note", holdings=["private-position"],
               rubric={"support": ["F01"], "contradiction": ["F06"]})
    row["features"].update(text_sentiment=-0.45678, tech_relative=0.03456,
                           macro_rate=0.02451, fund_guidance=-0.026, text_secret=9876)
    draft = review.preview(row, "copilot")
    assert draft["outbound"]
    assert {item["factor"] for item in draft["factors"].values()} == {
        "mom", "growth", "text_sentiment", "tech_relative", "macro_rate", "fund_guidance",
    }
    shown = json.dumps([draft["outbound"], draft["factors"], draft["missing"]])
    for forbidden in ("FICTION", "private", "ignore the rules", "raw text", "123.45",
                      "0.45678", "0.03456", "text_secret", "9876", "rubric", "2026-12-18"):
        assert forbidden not in shown
    for request in draft["outbound"]:
        assert json.loads(request["question"])["factors"] == draft["factors"]
        assert request["parameters"]["additionalProperties"] is False
    for changed in (row | {"price": 124}, row | {"evidence": []}, row | {"rubric": None}):
        with pytest.raises(ValueError, match="preview"):
            review.run(changed, "copilot", draft["preview_digest"])
    with pytest.raises(ValueError, match="preview"):
        review.run(row, "copilot", review.preview(row, "local")["preview_digest"])
    for bad in (row | {"features": {"mom": True}}, row | {"features": {"growth": "secret"}},
                row | {"actual": 99}, row | {"y": 0.2}):
        with pytest.raises(ValueError):
            review.preview(bad, "copilot")


def selection(question):
    bear = json.loads(question)["turn"] in ("bear", "challenge")
    return {"arguments": {"side": "bear" if bear else "bull", "abstain": False,
                          "support": ["F06" if bear else "F01"],
                          "contradiction": ["F01" if bear else "F06"],
                          "change_if": "support reverses"},
            "usage": {"tokens": 11, "calls": 1, "latency_ms": 0, "cost": None}}


def test_sealed_then_targeted_with_offline_verification(row, monkeypatch):
    draft = review.preview(row, "copilot")
    sent = []

    def bridge(timeout, **request):
        assert 0 < timeout <= 90 and request in draft["outbound"]
        sent.append(json.loads(request["question"]))
        return selection(request["question"])

    monkeypatch.setattr(provider, "call_tool", bridge)
    result = review.run(row, "copilot", draft["preview_digest"])
    assert result["status"] == "completed"
    assert [q["turn"] for q in sent] == ["single", "bull", "bear", "challenge", "reply"]
    assert all("target" not in q for q in sent[:3])
    assert [q["target"] for q in sent[3:]] == ["F01", "F06"]
    assert result["usage"]["calls"] == 5 and result["usage"]["tokens"] == 55
    assert result["usage"]["cost"] is None and result["usage"]["latency_ms"] >= 0
    assert [result["arms"][arm]["usage"]["calls"] for arm in
            ("none", "single", "sealed", "challenged")] == [0, 1, 2, 4]
    monkeypatch.setattr(provider, "call_tool", offline)
    review.verify(row, json.loads(json.dumps(result)))
    with pytest.raises(ValueError):
        review.verify(row | {"symbol": "FICTION-02"}, result)
    result["arms"]["sealed"]["views"][0]["support"] = ["F09"]
    with pytest.raises(ValueError):
        review.verify(row, result)


@pytest.mark.skipif(os.getenv("RESEARCH_MODEL_CHECK") != "1", reason="Opt-in fictional Copilot review")
def test_live_fictional_review(row):
    row["rubric"] = {"support": ["F01"], "contradiction": ["F06"]}
    receipt = submit(row, "copilot")
    review.verify(row, receipt)
    assert receipt["status"] == "completed", receipt["reason"]
    assert 5 <= receipt["usage"]["calls"] <= 8


def test_unsupported_ids_and_repairs_share_one_budget(row, monkeypatch):
    calls = []

    def bridge(question, **kwargs):
        turn = json.loads(question)["turn"]
        calls.append(turn)
        result = selection(question)
        if calls.count(turn) == 1:
            result["arguments"]["support"] = ["foreign-secret"]
        return result

    monkeypatch.setattr(provider, "call_tool", bridge)
    receipt = submit(row, "copilot")
    assert receipt["status"] == "failed" and receipt["reason"] == "repair_limit"
    assert calls == ["single", "single", "bull", "bull", "bear"]
    assert receipt["usage"]["repairs"] == 2 and receipt["usage"]["tokens"] == 55
    assert receipt["usage"]["invalid"] == 3 and "foreign-secret" not in json.dumps(receipt)
    assert receipt["arms"]["single"]["status"] == "completed"
    assert receipt["arms"]["sealed"]["status"] == "failed"
    assert receipt["arms"]["challenged"]["status"] == "failed"
    review.verify(row, receipt)


@pytest.mark.parametrize("before", [True, False])
def test_expired_deadline(row, monkeypatch, before):
    times = iter([0, 90] if before else [0, 0, 60, 60, 90])
    monkeypatch.setattr(review, "monotonic", lambda: next(times, 91))
    timeouts = []

    def bridge(question, timeout, **kwargs):
        timeouts.append(timeout)
        return selection(question)

    monkeypatch.setattr(provider, "call_tool", bridge)
    result = submit(row, "copilot")
    assert result["reason"] == "deadline" and result["status"] == "failed"
    assert timeouts == ([] if before else [90, 30])
    assert result["usage"]["calls"] == len(timeouts)
    assert result["arms"]["sealed"]["views"] == []
    review.verify(row, result)


@pytest.mark.parametrize("error,reason", [
    (InterruptedError("private"), "interrupted"),
    (provider.ProviderError("private"), "provider_failure"),
    (provider.ProviderError("Invalid provider arguments."), "provider_failure"),
    (provider.ProviderError("Provider timed out."), "provider_failure"),
    (provider.MalformedToolOutput("private"), "repair_limit"),
    (provider.ProviderTimeout("private"), "deadline"),
])
def test_interruption_preserves_seals(row, monkeypatch, error, reason):
    def bridge(question, **kwargs):
        if json.loads(question)["turn"] == "challenge":
            raise error
        return selection(question)

    monkeypatch.setattr(provider, "call_tool", bridge)
    result = submit(row, "copilot")
    assert result["status"] == "failed" and result["reason"] == reason
    assert "private" not in json.dumps(result)
    assert result["usage"]["calls"] == (6 if reason == "repair_limit" else 4)
    assert result["usage"]["tokens"] is None and result["usage"]["cost"] is None
    assert result["arms"]["sealed"]["status"] == "completed"
    assert result["arms"]["challenged"]["status"] == "failed"
    assert result["arms"]["challenged"]["reply"] is None
    monkeypatch.setattr(provider, "call_tool", offline)
    review.verify(row, result)


@pytest.mark.parametrize("field,value", [("tokens", -1), ("latency_ms", 90000)])
def test_replay_checks_usage_even_when_totals_and_digest_agree(row, monkeypatch, field, value):
    monkeypatch.setattr(provider, "call_tool", lambda question, **kw: selection(question))
    result = submit(row, "copilot")
    first = result["attempts"][0]
    result["usage"][field] += value - first[field]
    first[field] = result["arms"]["single"]["usage"][field] = value
    del result["digest"]
    result["digest"] = fingerprint(result)
    with pytest.raises(ValueError):
        review.verify(row, result)


def test_local_levels_are_context_and_rising_volatility_is_a_risk(row):
    row["features"] = {"vol": .26, "rsi": 50, "macro_rate": .045, "fund_pe": 22}
    result = submit(row, "local")
    assert result["status"] == "abstained"
    assert result["arms"]["sealed"]["quality"]["abstentions"] == 2
    row["features"].update(tech_vol_change=.1, fund_cash_trend=.03)
    result = submit(row, "local")
    bull, bear = result["arms"]["sealed"]["views"]
    assert [result["factors"][ref]["factor"] for ref in bull["support"]] == ["fund_cash_trend"]
    assert [result["factors"][ref]["factor"] for ref in bear["support"]] == ["tech_vol_change"]
