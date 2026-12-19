"""Fictional, hand-priced examples exercised through the local import and desk."""

import json
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from research import market
from research.journal import Journal
from research.studies import StudyBook


def client(root):
    app = FastAPI()
    router = APIRouter(prefix="/desk")
    from research import backtest
    backtest.install(router, StudyBook(Journal(root / "journal.db")), root)
    app.include_router(router)
    return TestClient(app)


def feed(root, *, actions=(), revise=False, late=False):
    from research.market_calendar import day, sessions
    rows = []
    for symbol, price in [("A", "10"), ("B", "20"), ("INDEX", "25")]:
        for session in sessions(day("2025-01-31"), day("2025-03-05")):
            opening = "5" if actions and symbol == "A" and session >= "2025-02-04" else price
            published = "2025-02-04" if late and session == "2025-02-03" else session
            rows.append(dict(feed_id="fiction", symbol=symbol, currency="USD", basis="as_traded",
                             session=session, available_at=published + "T22:00:00Z", revision=1,
                             open=opening, high="40", low="1", close="12" if symbol == "A" else price,
                             volume=1000))
            if revise and session == "2025-02-03":
                rows.append({**rows[-1], "open": "40", "revision": 2, "available_at": "2025-02-04T18:00:00Z"})
    payload = json.dumps(rows).encode()
    (root / "bars.json").write_bytes(payload)
    file = {"path": "bars.json", "sha256": sha256(payload).hexdigest()}
    manifest = dict(version=1, feed_id="fiction", label="Fictional", provider="Test",
                    mode="as_of", availability_evidence="Test log",
                    license=dict(terms="Fiction", use=True, retain=True, cost="0", expires_at=None),
                    calendar="XNYS", currency="USD", basis="as_traded",
                    first_session="2025-01-31", last_session="2025-03-05",
                    symbols=["A", "B", "INDEX"], bars=file, source=file, actions=actions)
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest))
    market.import_feed(path, root)


def data():
    return dict(feed_id="fiction", start="2025-01-31", holdout="2025-02-28", end="2025-03-05",
                universe="dated", benchmark="INDEX",
                members=[dict(symbol=s, entered="2025-01-31", known_at="2025-01-30T20:00:00Z",
                              source="Fictional membership", exit=None) for s in ["B", "A"]],
                signals=[dict(symbol=s, period="2024-12-31", available_at="2025-01-31T21:00:00Z",
                              change_pp="2", source="Fictional table " + s) for s in ["B", "A"]])


def rule(**updates):
    return {**dict(name="Fictional screen", version=1, comparison="gte", threshold_pp="2",
                   ranking="highest", tie="symbol_asc", allocation="one_winner", funding="cash",
                   calendar="month_end", cutoff="close", fill="next_open", basis="as_traded",
                   cash="100", fee="1", slippage_bps="0", rounding="whole_down",
                   dividends="cash_effective", splits="before_open", delisting="cash_recovery",
                   exit="rotate_or_exit", missing="exclude_signal_block_price", final="mark_close"),
            **updates}


def post(api, path, **body):
    response = api.post("/desk/backtests" + path, json={"submission_id": str(uuid4()), **body})
    assert response.is_success, response.text
    return response.json()


def trial(api, dataset=None, **updates):
    frozen = post(api, "/freeze", dataset=dataset or data())
    preview = post(api, "/preview", experiment_id=frozen["study_id"], interval="training", rule=rule(**updates))
    return post(api, "", preview_id=preview["study_id"], preview_digest=preview["snapshot_digest"])


def test_next_open(tmp_path):
    feed(tmp_path)
    result = trial(client(tmp_path))["result"]
    purchase = result["strategy"]["ledger"][0]
    assert (purchase["session"], purchase["symbol"]) == ("2025-02-03", "A")
    assert purchase["shares"] == 9
    assert purchase["cash"] == "9.00"
    assert result["strategy"]["value"] == "117.00"
    assert result["benchmark"]["value"] == "99.00"


def action(symbol, session, kind, value):
    return dict(symbol=symbol, session=session, type=kind, value=value, available_at="2025-01-30T15:00:00Z")


@pytest.mark.parametrize("kind,amount,ending", [("delist", "4", "85.50"), ("leave", None, "101.60")])
def test_hand_ledger(tmp_path, kind, amount, ending):
    feed(tmp_path, revise=True, actions=[
        action("A", "2025-02-03", "dividend", "2"),
        action("A", "2025-02-04", "dividend", "0.30"),
        action("A", "2025-02-04", "split", "2"),
        action("INDEX", "2025-02-05", "dividend", "1"),
    ])
    dataset = data()
    dataset["members"][1]["exit"] = dict(kind=kind, session="2025-02-05", recovery=amount,
                                        known_at="2025-02-04T23:00:00Z", source="Exit notice")
    result = trial(client(tmp_path), dataset, slippage_bps="100")["result"]
    # No entitlement on purchase day. 9 x $10.10, post-split dividend 18 x 30 cents.
    # Sale: 18 x $4.95 less $1. Delisting: 18 x $4 cash recovery with no fee.
    assert [(e["event"], e["position"], e["cash"]) for e in result["strategy"]["ledger"]] == [
        ("buy", 9, "8.10"), ("split", 18, "8.10"), ("dividend", 18, "13.50"),
        ("delist" if amount else "sell", 0, ending)]
    assert result["strategy"]["value"] == ending
    assert result["benchmark"]["value"] == "101.25"


@pytest.mark.parametrize("fault", ["duplicate", "future_period", "fixed_exit", "late_exit",
                                   "overlap", "non_session", "unknown", "duplicate_signal"])
def test_ambiguous_datasets_cannot_be_frozen(tmp_path, fault):
    feed(tmp_path)
    d = data()
    if fault == "duplicate":
        d["members"].append(d["members"][0])
    elif fault == "future_period":
        d["signals"][0]["period"] = "2025-02-01"
    elif fault in ("fixed_exit", "late_exit"):
        if fault == "fixed_exit":
            d["universe"] = "fixed"
        d["members"][0]["exit"] = dict(kind="leave", recovery=None, session="2025-02-03",
                                       known_at="2025-02-03T15:00:00Z" if fault == "late_exit"
                                       else "2025-02-01T21:00:00Z", source="Notice")
    elif fault == "overlap":
        d["holdout"] = d["start"]
    elif fault == "non_session":
        d["end"] = "2025-03-02"
    elif fault == "unknown":
        d["members"][0]["symbol"] = "C"
    else:
        d["signals"].append({**d["signals"][0], "change_pp": "3"})
    response = client(tmp_path).post("/desk/backtests/freeze", json=dict(submission_id=str(uuid4()), dataset=d))
    assert response.status_code == 422


def test_only_locked_trial_consumes_once_even_concurrently(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    feed(tmp_path)
    api = client(tmp_path)
    frozen = post(api, "/freeze", dataset=data())
    experiment = frozen["study_id"]

    def review(interval, **kwargs):
        return api.post("/desk/backtests/preview", json=dict(
            submission_id=str(uuid4()), experiment_id=experiment, interval=interval, **kwargs))

    assert review("holdout").status_code == 409
    assert review("seen", rule=rule()).status_code == 409
    plan = review("training", rule=rule()).json()
    trial_run = post(api, "", preview_id=plan["study_id"], preview_digest=plan["snapshot_digest"])
    lock = post(api, "/lock", trial_id=trial_run["study_id"])
    assert lock["parent_id"] == trial_run["study_id"]
    assert review("holdout", rule=rule(cash="200")).status_code == 409
    assert review("training", rule=rule(version=2)).status_code == 409
    preview = review("holdout").json()
    assert preview["result"]["rule"] == rule()
    assert "strategy" not in preview["result"]
    assert preview["result"]["schedule"][0]["fill"] == "2025-03-03"

    def confirm(identity):
        return api.post("/desk/backtests", json=dict(submission_id=identity, preview_id=preview["study_id"],
                                                    preview_digest=preview["snapshot_digest"]))

    ids = [str(uuid4()), str(uuid4())]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(confirm, ids))
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(i for i, r in enumerate(responses) if r.status_code == 200)
    saved = responses[winner].json()
    assert confirm(ids[winner]).json() == saved
    assert review("holdout").status_code == 409
    assert review("seen", rule=rule(version=2)).json()["result"]["already_seen"] is True
    # A new name, fixed basket or smaller overlapping window cannot launder exposure.
    recycled = {**data(), "universe": "fixed", "holdout": "2025-02-27"}
    assert api.post("/desk/backtests/freeze", json=dict(submission_id=str(uuid4()), dataset=recycled)).status_code == 409
    reopened = client(tmp_path)
    assert reopened.post(f"/desk/backtests/{saved['study_id']}/replay").json() == saved


def test_rejected_and_invalid_trials_survive_restart(tmp_path):
    feed(tmp_path)
    api = client(tmp_path)
    frozen = post(api, "/freeze", dataset=data())
    base = dict(experiment_id=frozen["study_id"], interval="training")
    preview = post(api, "/preview", **base, rule=rule())
    ref = dict(preview_id=preview["study_id"], preview_digest=preview["snapshot_digest"])
    rejected = post(api, "/reject", **ref, reason="Unrealistic fee")
    assert rejected["status"] == "rejected"
    assert api.post("/desk/backtests", json=dict(**ref, submission_id=str(uuid4()))).status_code == 409
    for change in [dict(fill="same_close"), dict(cash="0"), dict(slippage_bps="10000"),
                   dict(exit=None), dict(version=True), dict(result="profit")]:
        response = api.post("/desk/backtests/preview", json=dict(**base, submission_id=str(uuid4()),
                                                                rule=rule(**change)))
        assert response.status_code == 422
    conflict = api.post("/desk/backtests/preview", json=dict(**base, submission_id=str(uuid4()), rule=rule(fee="2")))
    assert conflict.status_code == 409
    events = client(tmp_path).get("/desk/backtests").json()["events"]
    assert [e["sequence"] for e in events] == list(range(1, 12))
    assert events[2]["result"]["reason"] == "Unrealistic fee"
    assert all(e["status"] == "rejected" and e["result"]["reason"] for e in events[2:])
    assert events[-1]["result"]["experiment_id"] == frozen["study_id"]


def test_unpublished_open_fails_and_is_journaled(tmp_path):
    feed(tmp_path, late=True)
    api = client(tmp_path)
    failed = trial(api)
    assert failed["status"] == "failed"
    assert "publication" in failed["result"]["reason"]
    assert "strategy" not in failed["result"]
    assert api.get("/desk/backtests/" + failed["study_id"]).json() == failed


def test_new_member_cannot_displace_previous_winner_before_publication(tmp_path):
    feed(tmp_path)
    d = data()
    d["members"][0]["entered"] = "2025-02-03"
    d["signals"][0]["change_pp"] = "100"
    d["signals"].append({**d["signals"][1], "change_pp": "-1", "available_at": "2025-01-31T21:00:00.000001Z"})
    result = trial(client(tmp_path), d, calendar="week_end", cash="10")["result"]
    assert [r["winner"] for r in result["decisions"]] == ["A", "B", "B", "B"]
    assert result["decisions"][0]["excluded"] == [{"symbol": "B", "reason": "Not yet a known constituent"}]
    assert result["strategy"]["cash"] == "10.00"
    assert result["strategy"]["ledger"][0]["event"] == "unfunded"
    assert result["benchmark"]["cash"] == "10.00"


def test_exit_is_explained_only_from_the_membership_disclosure_cutoff(tmp_path):
    feed(tmp_path)
    d = data()
    d["members"][0].update(known_at="2025-02-07T21:00:00Z", exit=dict(
        kind="leave", session="2025-02-03", known_at="2025-01-31T20:00:00Z",
        recovery=None, source="Early exit notice"))
    decisions = trial(client(tmp_path), d, calendar="week_end")["result"]["decisions"]
    assert decisions[0]["excluded"] == []
    assert decisions[1]["excluded"] == [{"symbol": "B", "reason": "Known exit before fill"}]


def test_changed_archive_blocks_lock_and_replay(tmp_path):
    feed(tmp_path)
    api = client(tmp_path)
    saved = trial(api)
    (tmp_path / "market" / "fiction" / "source.bin").write_bytes(b"changed")
    assert api.post(f"/desk/backtests/{saved['study_id']}/replay").status_code == 409
    response = api.post("/desk/backtests/lock", json=dict(submission_id=str(uuid4()), trial_id=saved["study_id"]))
    assert response.status_code == 409


def test_truncated_journal_cannot_reopen_holdout(tmp_path):
    feed(tmp_path)
    api = client(tmp_path)
    saved = trial(api)
    post(api, "/lock", trial_id=saved["study_id"])
    preview = post(api, "/preview", experiment_id=saved["result"]["experiment_id"], interval="holdout")
    ref = dict(preview_id=preview["study_id"], preview_digest=preview["snapshot_digest"])
    consumed = post(api, "", **ref)
    # Simulate storage damage, then exercise the public guards after restart.
    with Journal(tmp_path / "journal.db").connect() as db:
        db.execute("DELETE FROM backtest_events WHERE sequence=?", (consumed["sequence"],))
    assert client(tmp_path).post("/desk/backtests", json=dict(**ref, submission_id=str(uuid4()))).status_code == 409


def test_holdout_member_is_absent_from_training_receipts_and_history(tmp_path):
    feed(tmp_path)
    api = client(tmp_path)
    d = data()
    d["members"][0].update(entered=d["holdout"], known_at="2025-02-28T00:00:00Z", source="Sealed roster")
    d["signals"][0].update(change_pp="8", source="Sealed observation")
    frozen = post(api, "/freeze", dataset=d)
    experiment = frozen["study_id"]
    plan = post(api, "/preview", experiment_id=experiment, interval="training", rule=rule(threshold_pp="3"))
    ref = dict(submission_id=str(uuid4()), preview_id=plan["study_id"], preview_digest=plan["snapshot_digest"])
    saved = post(api, "", **ref)
    decision = saved["result"]["decisions"][0]
    assert [(e["symbol"], e["reason"]) for e in decision["excluded"]] == [("A", "Outside threshold")]
    assert decision["winner"] is None

    reopened = client(tmp_path)
    assert post(reopened, "", **ref) == saved
    lock = post(reopened, "/lock", trial_id=saved["study_id"])
    preview = post(reopened, "/preview", experiment_id=experiment, interval="holdout")
    history = reopened.get("/desk/backtests").json()["events"]
    assert len(history) == 5
    for receipt in [frozen, plan, saved, lock, preview]:
        path = "/desk/backtests/" + receipt["study_id"]
        assert reopened.get(path).json() == receipt
        assert reopened.post(path + "/replay").json() == receipt
    for receipt in [frozen, plan, saved, lock, preview, *history]:
        assert '"B"' not in json.dumps(receipt)
        assert "Sealed" not in json.dumps(receipt)
    run = post(reopened, "", preview_id=preview["study_id"], preview_digest=preview["snapshot_digest"])
    assert run["result"]["decisions"][0]["winner"] == "B"


def test_no_holdout_observations_in_training_history(tmp_path):
    feed(tmp_path)
    api = client(tmp_path)
    d = data()
    d["signals"].append({**d["signals"][0], "available_at": "2025-02-28T21:00:00Z",
                         "change_pp": "3", "source": "Sealed revision"})
    saved = trial(api, d)
    experiment = saved["result"]["experiment_id"]
    assert "Sealed revision" not in api.get("/desk/backtests").text
    assert "Sealed revision" not in api.get("/desk/backtests/" + experiment).text
    assert saved["decision_at"] == "2025-01-31T21:00:00Z"
    assert saved["result"]["strategy"]["symbol"] == "A"
    post(api, "/lock", trial_id=saved["study_id"])
    preview = post(api, "/preview", experiment_id=experiment, interval="holdout")
    assert "Sealed revision" not in json.dumps(preview)
    run = post(api, "", preview_id=preview["study_id"], preview_digest=preview["snapshot_digest"])
    assert run["result"]["strategy"]["symbol"] == "B"
    assert run["result"]["decisions"][0]["eligible"][0]["source"] == "Sealed revision"


def test_training_omits_holdout_entries_and_exits_even_when_announced_early(tmp_path):
    feed(tmp_path)
    api = client(tmp_path)
    d = data()
    d["members"][0]["entered"] = d["holdout"]
    d["members"][1]["exit"] = dict(kind="delist", session=d["holdout"], recovery="7",
                                   known_at="2025-02-27T22:00:00Z", source="Sealed recovery")
    saved = trial(api, d)
    history = api.get("/desk/backtests").json()["events"]
    frozen = api.get("/desk/backtests/" + saved["result"]["experiment_id"]).json()
    assert history[0]["result"] == frozen["result"]
    assert frozen["result"]["dataset"]["members"] == [data()["members"][1]]
    assert saved["result"]["decisions"][0]["excluded"] == []
    assert saved["result"]["strategy"]["symbol"] == "A"


@pytest.mark.parametrize("known_at", ["2025-01-31T21:00:00.000001Z", "2025-02-28T00:00:00Z"])
def test_member_unknown_at_every_decision_cannot_block_training(tmp_path, known_at):
    late_action = action("B", "2025-02-03", "dividend", "1")
    late_action["available_at"] = "2025-02-03T18:00:00Z"
    feed(tmp_path, actions=[late_action])
    d = data()
    d["members"][0].update(known_at=known_at, exit=dict(
        kind="leave", session="2025-02-03", known_at="2025-01-31T20:00:00Z",
        recovery=None, source="Early exit notice"))
    saved = trial(client(tmp_path), d)
    assert saved["status"] == "verified", saved["result"].get("reason")
    assert saved["result"]["decisions"][0]["excluded"] == []
    assert saved["result"]["strategy"]["value"] == "117.00"


def test_example_eod_desk_path(tmp_path):
    market.import_feed(Path("fixtures/market/manifest.json"), tmp_path)
    api = client(tmp_path)
    assert api.get("/desk/backtests").json() == {"events": []}
    d = data()
    d.update(feed_id="example-eod", benchmark="EXAMPLE-INDEX", holdout="2025-03-31", end="2025-05-09")
    for i, symbol in enumerate(("EXAMPLE-02", "EXAMPLE-03")):
        d["members"][i]["symbol"] = d["signals"][i]["symbol"] = symbol
    training = trial(api, d, cash="1000")
    assert training["result"]["strategy"]["value"] == "1039.00"  # 10 × $96 + $79
    assert training["result"]["benchmark"]["value"] == "1023.00"  # 4 × $208 + $191
    experiment = training["result"]["experiment_id"]
    post(api, "/lock", trial_id=training["study_id"])
    preview = post(api, "/preview", experiment_id=experiment, interval="holdout")
    run = post(api, "", preview_id=preview["study_id"], preview_digest=preview["snapshot_digest"])
    assert run["result"]["strategy"]["value"] == "1189.00"  # 10 × $115 + $39
    assert run["result"]["benchmark"]["value"] == "1015.00"  # 4 × $212 + $167
    seen = post(api, "/preview", experiment_id=experiment, interval="seen",
                rule=rule(version=2, comparison="lte", threshold_pp="0"))
    rerun = post(api, "", preview_id=seen["study_id"], preview_digest=seen["snapshot_digest"])
    assert rerun["result"]["already_seen"] is True
    assert rerun["result"]["strategy"]["value"] == "100.00"
    assert rerun["result"]["strategy"]["ledger"] == []
