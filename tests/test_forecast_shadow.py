from datetime import datetime, timedelta

import pytest

from research.forecast import example, experiment
from research.forecast.shadow import eligible, intake, resolve
from research.studies import fingerprint


def test_next_open_is_exclusive_and_backdating_refused():
    data = example.dataset()
    cut = "2026-12-18"
    at = datetime.fromisoformat("2026-12-18T22:00:00Z")
    with pytest.raises(ValueError):
        eligible(data, cut, at)
    assert eligible(data, cut, at, simulated=True) == "simulated"
    for stamp in (at-timedelta(seconds=1), datetime.fromisoformat("2026-12-21T14:30:00Z")):
        with pytest.raises(ValueError):
            eligible(data, cut, stamp, simulated=True)
    with pytest.raises(ValueError):
        eligible(data, "2026-03-18", datetime.fromisoformat("2026-03-18T22:00:00Z"), simulated=True)


@pytest.mark.parametrize("mode, simulated", [("fictional", True), ("as_of", False)])
@pytest.mark.parametrize("through", ["2026-12-21", "2027-03-31", "2027-04-01", None])
def test_registration_refuses_future_or_invalid_outcome_horizon(mode, simulated, through):
    data = dict(example.dataset(), mode=mode, through=through)
    at = datetime.fromisoformat("2026-12-18T22:00:00Z")
    with pytest.raises(ValueError):
        eligible(data, "2026-12-18", at, simulated=simulated)


@pytest.mark.parametrize("members", ["absent", "abstained", "invalid_price"])
def test_registration_requires_a_pending_member_at_the_selected_cut(members):
    data = example.dataset()
    cut = "2026-12-18"
    if members == "absent":
        data["rows"] = [r for r in data["rows"] if r["cut"] != cut]
    else:
        for row in data["rows"]:
            if row["cut"] == cut:
                if members == "abstained":
                    row["reason"] = "Missing filing"
                else:
                    row["price"] = None
    with pytest.raises(ValueError):
        eligible(data, cut, datetime.fromisoformat("2026-12-18T22:00:00Z"), simulated=True)


def test_mixed_registration_settles_only_pending_members():
    cut = "2026-12-18"
    data = example.dataset()
    data["through"] = cut
    data["rows"] = [r for r in data["rows"] if r["cut"] == cut][:2]
    data["outcomes"] = []
    data["rows"][1]["reason"] = "Missing filing"
    at = datetime.fromisoformat("2026-12-18T22:00:00Z")
    assert eligible(data, cut, at, simulated=True) == "simulated"
    cases = experiment.evaluate(data, [cut])["cases"]
    experiment.verify_cases(data, [cut], cases)
    assert [c["status"] for c in cases] == ["pending", "abstained"]
    quote = dict(symbol="EXAMPLE-01", close="55", split="2", available_at="2027-03-31T21:00:00Z",
                 session="2027-03-31", basis="as_traded", action="split", source="practice")
    settled = resolve(cases, [quote], datetime.fromisoformat("2027-04-01T10:00:00Z"))
    assert settled[0]["status"] == "resolved" and settled[0]["actual"] == 110
    assert settled[1] == cases[1]


def test_shadow_split_abstention_and_late_expiry():
    cut = "2026-12-18"
    cases = [dict(cut=cut, end="2027-03-31", symbol=s, price=100, status="pending",
                  actual=None, predictions={}, reason=None) for s in ["AAA","BBB","CCC"]]
    actual = dict(symbol="AAA", close="55", split="2", available_at="2027-03-31T21:00:00Z",
                  session="2027-03-31", basis="as_traded", action="split", source="evidence")
    unavailable = dict(actual, symbol="BBB", action="merger")
    expiry = datetime.fromisoformat("2027-04-02T22:00:00Z")
    with pytest.raises(ValueError):
        resolve(cases, [actual], expiry)
    complete = resolve(cases, [actual, unavailable, dict(actual,symbol="CCC")], expiry)
    assert complete[0]["actual"] == 110
    assert complete[1]["status"] == "abstained"
    assert cases[0]["status"] == "pending"
    assert {r["status"] for r in resolve(cases, [], expiry+timedelta(seconds=1))} == {"expired"}
    with pytest.raises(ValueError):
        resolve(cases, [actual], expiry+timedelta(seconds=1))


@pytest.mark.parametrize("operation", [intake, resolve])
def test_forward_quote_is_bound_to_registered_instrument_and_terms(operation):
    now = datetime.fromisoformat("2027-04-01T10:00:00Z")
    cases = [dict(symbol="DEMO", cut="2026-12-18", end="2027-03-31", status="pending")]
    quote = dict(symbol="DEMO", instrument="issuer-A", close="55", split="2",
                 available_at="2027-03-31T21:00:00Z", session="2027-03-31",
                 basis="as_traded", action="split", source="practice", version="1",
                 reviewed=True, use=True, retain=True, locator="practice/close")
    receipt = dict(quote, sha256=fingerprint(quote))
    other = dict(quote, instrument="issuer-B")
    registered = {"DEMO": "issuer-A"}
    operation(cases, [receipt], now, instruments=registered)
    for invalid in (dict(other, sha256=fingerprint(other)), dict(receipt, close="85"),
                    dict(receipt, split="3"), dict(receipt, instrument=None)):
        with pytest.raises(ValueError):
            operation(cases, [invalid], now, instruments=registered)


def test_confirm_full_cohort_and_preserve_prior_score(tmp_path):
    from uuid import uuid4
    from research.forecast.service import Lab
    from research.journal import Journal
    now = datetime.fromisoformat("2026-12-18T22:00:00Z")
    lab = Lab(Journal(tmp_path/"lab.db"),clock=lambda:now)
    def submit(draft):
        preview=lab.preview(draft)
        assert "summary" not in preview and "actual" not in preview
        return lab.submit(draft,preview["preview_digest"],str(uuid4()))
    saved=submit(dict(action="shadow",dataset_id="example",cuts=["2026-12-18"]))
    assert saved["mode"]=="simulated"
    quotes=[dict(symbol=c["symbol"],close="55",split="2",available_at="2027-03-31T21:00:00Z",
                 session="2027-03-31",basis="as_traded",action="split",source="practice")
            for c in saved["result"]["cases"]]
    now=datetime.fromisoformat("2027-03-31T22:30:00Z")
    request=dict(action="resolve",parent_id=saved["id"],observations=quotes)
    first=submit(request)
    assert first["result"]["summary"]["models"]["combined"]["scored"]==8
    with pytest.raises(ValueError):
        submit(request)
    now=datetime.fromisoformat("2027-05-01T21:00:00Z")
    corrected=submit(dict(action="correct",parent_id=first["id"],reason="Issuer correction",
                          observations=[dict(q,close="60",source="revised") for q in quotes]))
    assert corrected["result"]["cases"][0]["actual"]==120
    assert lab.read(first["id"])["result"]["cases"][0]["actual"]==110
    assert lab.read(saved["id"])["result"]["cases"][0]["actual"] is None


def test_timely_partial_intake_is_graded_together_after_deadline(tmp_path):
    from uuid import uuid4
    from research.forecast.service import Lab
    from research.journal import Journal
    now=datetime.fromisoformat("2026-12-18T22:00:00Z")
    lab=Lab(Journal(tmp_path/"lab.db"), clock=lambda:now)
    def submit(draft):
        preview=lab.preview(draft)
        assert "scores" not in preview and "cases" not in preview
        return lab.submit(draft,preview["preview_digest"],str(uuid4()))
    saved=submit(dict(action="shadow",dataset_id="example",cuts=["2026-12-18"]))
    now=datetime.fromisoformat("2027-04-01T10:00:00Z")
    quote=dict(symbol="EXAMPLE-01",close="50",split="1",action="none",basis="as_traded",
               session="2027-03-31",available_at="2027-03-31T22:00:00Z",source="practice")
    request=dict(action="intake",parent_id=saved["id"],observations=[quote])
    posted=submit(request)
    assert posted["result"]["count"] == 1 and "cases" not in posted["result"]
    with pytest.raises(ValueError):
        submit(request)
    now=datetime.fromisoformat("2027-04-03T10:00:00Z")
    final=submit(dict(action="resolve",parent_id=saved["id"],observations=[]))
    score=final["result"]["summary"]["models"]["combined"]
    assert score["scored"]==1 and score["expired"]==7
    cases = lab.read(final["id"], report_only=True)["result"]["cases"]
    assert [(c["symbol"], e["source"], e["value"]) for c in cases for e in c["evidence"]
            if e["label"] == "Actual close"] == [("EXAMPLE-01", "practice", 50)]
    assert lab.read(final["id"])==final


def test_other_dataset_with_target_blocks_registration(tmp_path):
    from research.forecast.service import Lab
    from research.forecast.archive import save
    from research.journal import Journal
    from uuid import uuid4
    now=datetime.fromisoformat("2026-12-18T22:00:00Z")
    lab=Lab(Journal(tmp_path/"lab.db"), clock=lambda:now)
    data = example.dataset()
    data["outcomes"].append(dict(symbol="EXAMPLE-01", cut="2026-12-18",end="2027-03-31",
                                 actual=110,available_at="2027-03-31T22:00:00Z"))
    save(lab.root,data)
    draft=dict(action="shadow",dataset_id="example",cuts=["2026-12-18"])
    with pytest.raises(ValueError):
        lab.submit(draft,lab.preview(draft)["preview_digest"],str(uuid4()))
