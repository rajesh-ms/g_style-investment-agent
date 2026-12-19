import hashlib
import json
import os
import subprocess
import sys
from copy import deepcopy
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from research.forecast import example
from research.market_calendar import day, sessions


def panel(tmp_path):
    """Two consecutive target quarters; the first trade follows a holiday."""
    from research.forecast import strategies

    cuts = ["2025-12-18", "2026-03-18"]
    dates = sorted(sessions(day(cuts[0]), day("2026-06-30")))
    data = example.dataset()
    data.update(mode="reconstruction", basis="USD split-adjusted close, dividends excluded")
    basket = ["EXAMPLE-01", "EXAMPLE-02"]
    for group in ("rows", "outcomes"):
        data[group] = [r for r in data[group] if r["symbol"] in basket and r["cut"] <= cuts[-1]]
    controls = {"mom", "trend", "long", "vol", "rsi", "growth", "margin", "capital", "roa", "flow", "liquidity"}
    lags = ("lag1", "lag2", "lag3", "lag4")
    for row in data["rows"]:
        symbol, cut = row["symbol"], row["cut"]
        row["features"] = {k: row["features"][k] for k in sorted(controls.union(lags))}
        row["evidence"] = [e for e in row["evidence"] if e["label"] in controls]
        for key in lags:
            row["evidence"].append(dict(id=f"pilot:{symbol}:{cut}:{key}", label=key,
                                        source=f"yahoo/{symbol}.json", value=row["features"][key],
                                        period=cut, unit="fraction"))
        if cut in cuts:
            row["price"] = 12.
    for outcome in data["outcomes"]:
        if outcome["cut"] in cuts:
            outcome["actual"] = 12.
    for symbol in [*basket, "INDEX"]:
        quote = dict(open=[10.] * len(dates), close=[12.] * len(dates))
        bars = dict(meta=dict(symbol=symbol, currency="USD"),
                    timestamp=[int(datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp()) for d in dates],
                    indicators=dict(quote=[quote]))
        raw = json.dumps({"chart": {"result": [bars]}}).encode()
        (tmp_path / f"{symbol}.json").write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        data["sources"].append(dict(id=f"yahoo/{symbol}.json", version=1, raw_sha256=digest, sha256=digest))
    cases = []
    for cut, end in zip(cuts, ["2026-03-31", "2026-06-30"]):
        for symbol in basket:
            point = 13 if (cut == cuts[0]) == (symbol == basket[0]) else 11
            predictions = {name: {"point": point} for name in strategies.MODELS}
            cases.append(dict(symbol=symbol, cut=cut, end=end, price=12., actual=12., status="resolved",
                              predictions=predictions, challenger_eligible=True, reason=None))
    record = dict(action="run", mode="reconstruction", status="completed",
                  request=dict(cuts=cuts), result=dict(cases=cases))
    return record, data, basket


def test_full_quarters_and_only_forecast_direction_determine_positions(tmp_path):
    from research.forecast import strategies

    record, data, symbols = panel(tmp_path)
    payload = strategies.inputs(record, data, tmp_path, symbols, "INDEX")
    assert [payload["dates"][i] for i in payload["starts"]] == ["2026-01-02", "2026-04-01"]
    assert payload["dates"][-1] == "2026-06-30"
    assert payload["signals"]["combined"] == [[True, False], [False, True]]
    assert "actual" not in payload and "flat" not in payload["signals"]
    assert payload["fee"] == 1 and payload["slippage_bps"] == 5


def test_reused_symbol_cannot_join_two_instruments_in_one_account(tmp_path):
    from research.forecast import strategies

    record, data, symbols = panel(tmp_path)
    for row in data["rows"]:
        if row["symbol"] == symbols[0]:
            row["instrument"] = "OLD" if row["cut"] < "2026-03-18" else "NEW"
    with pytest.raises(ValueError, match="identity"):
        strategies.inputs(record, data, tmp_path, symbols, "INDEX")


@pytest.mark.parametrize("fault", ["missing", "gap", "fallback", "changed", "wrong close", "wrong basis",
                                   "duplicate", "unavailable", "holdout", "empty"])
def test_incomplete_or_unverified_panel_is_not_a_comparison(tmp_path, fault):
    from research.forecast import strategies

    record, data, symbols = panel(tmp_path)
    row = record["result"]["cases"][0]
    if fault == "missing":
        record["result"]["cases"].pop()
    elif fault == "gap":
        record["request"]["cuts"][1] = "2026-06-18"
    elif fault == "fallback":
        row["challenger_eligible"] = False
    elif fault == "changed":
        (tmp_path / "INDEX.json").write_bytes(b"{}")
    elif fault == "wrong close":
        row["actual"] = 42
    elif fault == "wrong basis":
        data["basis"] = "total return"
    elif fault == "duplicate":
        symbols.append(symbols[0])
    elif fault == "unavailable":
        row["predictions"]["combined"]["point"] = None
    elif fault == "holdout":
        record["action"] = "holdout"
    else:
        symbols.clear()
    with pytest.raises(ValueError):
        strategies.inputs(record, data, tmp_path, symbols, "INDEX")


def test_fill_and_daily_reconciliation_rejects_plausible_final_balance_with_wrong_path():
    from research.forecast import strategies

    # $101 less a dollar buys 10 units. At the next opening sale net $89.
    payload = dict(dates=["2026-01-02", "2026-01-05", "2026-04-01"], starts=[0, 2],
                   symbols=["EXAMPLE"], benchmark="INDEX", initial_cash=101., fee=1., slippage_bps=0.,
                   open={"EXAMPLE": [10., 8., 9.]}, close={"EXAMPLE": [11., 8., 6.]},
                   signals={"combined": [[True], [False]]})
    fills = [dict(day="2026-01-02", symbol="EXAMPLE", side="buy", quantity=10., price=10., fee=1.),
             dict(day="2026-04-01", symbol="EXAMPLE", side="sell", quantity=10., price=9., fee=1.)]
    simulation = dict(equity=[110., 80., 89.], fills=fills)
    report = strategies.reconcile(payload, "combined", simulation)
    assert report["values"] == [80., 89.]
    assert report["max_drawdown"] == pytest.approx(80 / 110 - 1)
    assert report["total_return"] == pytest.approx(89 / 101 - 1)
    assert report["orders"] == 2
    for wrong in (dict(equity=[110., 81., 89.]), dict(fills=fills[:-1]),
                  dict(fills=[dict(fills[0], day="2026-01-05"), fills[1]]),
                  dict(fills=[fills[0], dict(fills[1], price=9.1)])):
        with pytest.raises(ValueError):
            strategies.reconcile(payload, "combined", simulation | wrong)


@pytest.fixture
def cash_trial(tmp_path, monkeypatch):
    """Save two flat quarters with a hand-calculated worker response."""
    from research.forecast import strategies
    from research.forecast.service import Lab
    from research.journal import Journal
    from research.studies import fingerprint

    lab = Lab(Journal(tmp_path / "cash.db"))
    record, data, (stock, _) = panel(tmp_path)
    for key, field in [("rows", "price"), ("outcomes", "actual")]:
        for row in data[key]:
            row[field] = 12.
    draft = dict(record["request"], dataset_id=lab.ingest(data), action="run")
    parent_id = str(uuid4())
    parent = lab.submit(draft, lab.preview(draft)["preview_digest"], parent_id)
    payload = strategies.inputs(parent, data, tmp_path, [stock], "INDEX")
    count = len(payload["dates"])
    daily = {m: dict(equity=[100000.] * count, fills=[]) for m in strategies.MODELS if m != "flat"}
    quantity = 99999 / 10.005
    for name, symbol in [("basket_hold", stock), ("benchmark_hold", "INDEX")]:
        fill = dict(day="2026-01-02", symbol=symbol, side="buy", quantity=quantity, price=10.005, fee=1.)
        daily[name] = dict(equity=[quantity * 12] * count, fills=[fill])
    with monkeypatch.context() as worker:
        worker.setattr(strategies, "_execute", lambda _: dict(engine="VectorBT 1.2.2", models=daily))
        summary = strategies.compare(lab, parent_id, tmp_path, [stock], "INDEX")
    entry = lab.ledger.read(summary["id"])
    assert entry["request"]["inputs"] == fingerprint(payload)
    monkeypatch.delenv("RESEARCH_VECTORBT_PYTHON", raising=False)
    return lab, parent, payload, entry, data


def test_checksum_valid_buy_and_hold_cannot_replace_a_cash_forecast(cash_trial):
    from research.forecast import strategies
    from research.journal import IntegrityError

    lab, parent, payload, entry, _ = cash_trial
    payload["signals"]["combined"] = [[True], [True]]
    result = entry["result"]
    result["daily"]["combined"] = result["daily"]["basket_hold"]
    summary = result["summary"]
    combined, hold = (summary["models"][m] for m in ("combined", "basket_hold"))
    for key in ("orders", "values", "total_return", "cagr", "max_drawdown"):
        combined[key] = hold[key]
    for quarter, benchmark in zip(combined["periods"], hold["periods"], strict=True):
        quarter["return"] = benchmark["return"]
    identity = summary["id"] = str(uuid4())
    lab.ledger.begin(identity, dict(entry["request"], inputs=strategies.pin(lab.root, payload)))
    lab.ledger.finish(identity, result)
    with pytest.raises(IntegrityError):
        lab.read(identity)
    with pytest.raises(IntegrityError):
        lab.read(parent["id"], report_only=True)


@pytest.mark.parametrize("fault", ["action", "mode", "ineligible", "duplicate case", "start",
                                    "date", "slippage", "numeric signal", "extra signal"])
def test_replay_checks_parent_and_rebuilds_fixed_instructions(cash_trial, fault):
    from research.forecast import strategies
    from research.journal import IntegrityError

    lab, parent, payload, entry, data = cash_trial
    if fault == "action":
        parent["action"] = "holdout"
    elif fault == "mode":
        parent["mode"] = "fictional"
    elif fault == "ineligible":
        parent["result"]["cases"][0]["challenger_eligible"] = False
    elif fault == "duplicate case":
        parent["result"]["cases"].append(parent["result"]["cases"][0])
    elif fault == "start":
        payload["starts"][1] += 1
        entry["result"]["summary"]["quarters"][1]["first"] = "2026-04-02"
    elif fault == "date":
        payload["dates"][1] = entry["result"]["dates"][1] = "2026-01-03"
    elif fault == "slippage":
        payload["slippage_bps"] = entry["result"]["summary"]["slippage_bps"] = 0.
        for prices in payload["open"].values():
            prices[0] = 10.005
    elif fault == "numeric signal":
        payload["signals"]["combined"][0][0] = 0
    else:
        payload["signals"]["extra"] = [[False], [False]]
    entry["request"]["inputs"] = strategies.pin(lab.root, payload)
    with pytest.raises(IntegrityError):
        strategies.verify(lab.root, entry, parent, data)


@pytest.mark.parametrize("change", [
    {"mode": "fictional"},
    {"basis": "total return"},
    {"identity_breaks": {"EXAMPLE-01": ["2025-12-19"]}},
    {"identity_breaks": {"INDEX": ["2026-06-30"]}},
])
def test_replay_enforces_frozen_dataset_eligibility(cash_trial, change):
    from research.forecast import strategies
    from research.journal import IntegrityError

    lab, parent, _, entry, data = cash_trial
    with pytest.raises(IntegrityError):
        strategies.verify(lab.root, entry, parent, data | change)
    with pytest.raises(IntegrityError):
        strategies.linked_reports(lab, lab.ledger.read(parent["id"]), data | change)


@pytest.mark.parametrize("version", [1, 2])
def test_replay_needs_neither_quotes_nor_a_fit(cash_trial, tmp_path, version, monkeypatch):
    from research.forecast import experiment, strategies

    lab, parent, _, entry, data = cash_trial
    for path in tmp_path.glob("*.json"):
        path.unlink()
    monkeypatch.setattr(experiment, "evaluate", lambda *a, **kw: pytest.fail("unexpected refit"))
    expected = deepcopy(entry["result"]["summary"])
    if version == 1:
        entry["request"]["version"] = 1
        for model in entry["result"]["summary"]["models"].values():
            del model["periods"]
    assert strategies.verify(lab.root, entry, parent, data) == expected
    assert lab.read(parent["id"], report_only=True)["strategy_reports"] == [expected]


@pytest.mark.parametrize("fault", ["start close", "target close", "short", "boolean", "zero",
                                   "extra symbol", "extra model", "fills object", "missing digest"])
def test_replay_rejects_inconsistent_prices_and_malformed_ledgers(cash_trial, fault):
    from research.forecast import strategies
    from research.journal import IntegrityError

    lab, parent, payload, entry, data = cash_trial
    stock, = payload["symbols"]
    daily = entry["result"]["daily"]
    if fault in ("start close", "target close"):
        # Preserve all balances within ledger tolerance, but not the exact parent close.
        session = "2026-03-18" if fault == "start close" else "2026-03-31"
        payload["close"][stock][payload["dates"].index(session)] += 1e-10
    elif fault == "short":
        payload["open"]["INDEX"].pop()
    elif fault in ("boolean", "zero"):
        payload["open"][stock][-1] = True if fault == "boolean" else 0
    elif fault == "extra symbol":
        payload["close"]["OTHER"] = payload["close"][stock]
    elif fault == "extra model":
        daily["other"] = daily["combined"]
    elif fault == "fills object":
        daily["combined"]["fills"] = {}
    entry["request"]["inputs"] = None if fault == "missing digest" else strategies.pin(lab.root, payload)
    with pytest.raises(IntegrityError):
        strategies.verify(lab.root, entry, parent, data)


@pytest.mark.skipif(not os.getenv("RESEARCH_VECTORBT_PYTHON"), reason="Optional local VectorBT runtime")
def test_cli_links_real_vectorbt_to_one_saved_run_without_refit(tmp_path, capsys, monkeypatch):
    from fastapi.testclient import TestClient
    from research.api import create_app
    from research.forecast.__main__ import main
    from research.forecast.service import Lab
    from research.journal import Journal

    db = tmp_path / "study.db"
    lab = Lab(Journal(db))
    record, data, symbols = panel(tmp_path)
    draft = dict(record["request"], dataset_id=lab.ingest(data), action="run")
    preview = lab.preview(draft)["preview_digest"]
    parent = lab.submit(draft, preview, str(uuid4()))
    other = lab.submit(draft, preview, str(uuid4()))
    assert main(["--db", str(db), "vectorbt", parent["id"], "--quotes", str(tmp_path),
                 "--symbols", *symbols, "--benchmark", "INDEX"]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["engine"] == "VectorBT 1.2.2"
    assert receipt["parent_digest"] == parent["digest"]
    assert receipt["models"]["flat"]["scored"] == 4
    assert receipt["models"]["flat"]["total_return"] is None
    assert [q["scored"] for q in receipt["models"]["flat"]["periods"]] == [2, 2]
    assert receipt["models"]["flat"]["periods"][0]["mape"] == 0
    assert receipt["models"]["basket_hold"]["periods"][1]["return"] == pytest.approx(0)
    assert receipt["models"]["basket_hold"]["orders"] == 2
    assert receipt["models"]["basket_hold"]["values"][-1] == pytest.approx(99998 / 10.005 * 12)
    assert len(receipt["models"]["blend"]["values"]) == 2
    monkeypatch.delenv("RESEARCH_VECTORBT_PYTHON")
    client = TestClient(create_app(db, tmp_path / "unused"))
    path = "/desk/forecast/"
    assert client.get(path + receipt["id"]).status_code == 404
    assert "strategy_reports" not in client.get(path + other["id"]).json()
    assert client.post(path + parent["id"] + "/replay").json()["strategy_reports"] == [receipt]
    assert lab.read(parent["id"]) == parent
    original = lab.ledger.read(receipt["id"])
    # A valid journal checksum alone cannot prove that cached calculations match the trades.
    second_id = str(uuid4())
    forged = original["result"]
    forged["summary"]["id"] = second_id
    forged["daily"]["combined"]["equity"][0] += 1
    lab.ledger.begin(second_id, original["request"])
    lab.ledger.finish(second_id, forged)
    assert client.post(path + parent["id"] + "/replay").status_code == 409


def test_operator_can_find_failure_without_redispatch(tmp_path, capsys, monkeypatch):
    from research.forecast.__main__ import main
    from research.forecast.service import Lab
    from research.journal import Journal

    db = tmp_path / "lab.db"
    lab = Lab(Journal(db))
    record, data, symbols = panel(tmp_path)
    draft = dict(record["request"], dataset_id=lab.ingest(data), action="run")
    parent = lab.submit(draft, lab.preview(draft)["preview_digest"], str(uuid4()))
    monkeypatch.delenv("RESEARCH_VECTORBT_PYTHON", raising=False)
    assert main(["--db", str(db), "vectorbt", parent["id"], "--quotes", str(tmp_path),
                 "--symbols", *symbols, "--benchmark", "INDEX"]) == 1
    assert main(["--db", str(db), "trials", parent["id"]]) == 0
    [trial] = json.loads(capsys.readouterr().out)
    assert trial["status"] == "failed"
    assert lab.read(trial["id"])["status"] == "failed"


def test_rejected_submissions_are_discoverable_once_each_without_raw_inputs(cash_trial, tmp_path):
    from research.forecast import strategies
    from research.forecast.service import Lab
    from research.journal import Journal

    lab, parent, payload, completed, _ = cash_trial
    key = parent["id"]
    stock, = payload["symbols"]
    private = str(tmp_path / "private-path")
    attempts = [([stock, "NOT-IN-BASKET"], "INDEX"), ([stock, stock], "INDEX"),
                ([private], "INDEX"), ([stock], private), ([], "INDEX"), ([stock], "INDEX")]
    for symbols, benchmark in attempts:
        with pytest.raises(ValueError):
            strategies.compare(lab, key, tmp_path / "private-path", symbols, benchmark)
    reopened = Lab(Journal(tmp_path / "cash.db"))
    trials = strategies.trials(reopened, key)
    assert [t["status"] for t in trials] == ["completed"] + ["rejected"] * len(attempts)
    assert len({t["id"] for t in trials}) == len(trials)
    assert trials[1]["symbols"] == [stock, "NOT-IN-BASKET"]
    for trial in trials[1:]:
        entry = reopened.read(trial["id"])
        assert entry["request"]["parent_digest"] == parent["digest"]
        assert "private-path" not in json.dumps([entry, trial])
    assert reopened.read(key, report_only=True)["strategy_reports"] == [completed["result"]["summary"]]


def test_trial_is_visible_before_quote_validation_and_stays_failed_once(cash_trial, tmp_path, monkeypatch):
    from research.forecast import strategies
    from research.forecast.service import Lab
    from research.journal import Journal

    lab, parent, payload, _, _ = cash_trial
    other = Lab(Journal(tmp_path / "cash.db"))
    seen = []

    def unavailable(*args):
        seen.extend(strategies.trials(other, parent["id"]))
        raise OSError("private-path: unexpected file error")

    monkeypatch.setattr(strategies, "_quotes", unavailable)
    with pytest.raises((ValueError, OSError)):
        strategies.compare(lab, parent["id"], tmp_path, payload["symbols"], "INDEX")
    assert [t["status"] for t in seen] == ["completed", "running"]
    _, failed = strategies.trials(other, parent["id"])
    assert failed["id"] == seen[-1]["id"]
    assert failed["status"] == "failed"
    assert "private-path" not in json.dumps(other.read(failed["id"]))


@pytest.mark.parametrize("stage", ["validation", "handoff"])
def test_discovery_recovers_a_crash_once(cash_trial, tmp_path, stage):
    from research.forecast import strategies

    lab, parent, _, _, _ = cash_trial
    script = """
import os, sys
from pathlib import Path
from research.forecast import strategies
from research.forecast.service import Lab
from research.journal import Journal
root = Path(sys.argv[1])
lab = Lab(Journal(root / "cash.db"))
if sys.argv[3] == "validation":
    strategies.inputs = lambda *args: os._exit(17)
else:
    begin = lab.ledger.begin
    def stop_after_begin(identity, request):
        begin(identity, request)
        reader = Lab(Journal(root / "cash.db"))
        _, active = strategies.trials(reader, sys.argv[2])
        assert active["id"] == identity and active["status"] == "running"
        os._exit(17)
    lab.ledger.begin = stop_after_begin
strategies.compare(lab, sys.argv[2], root, ["EXAMPLE-01"], "INDEX")
"""
    result = subprocess.run([sys.executable, "-B", "-c", script, str(tmp_path), parent["id"], stage], timeout=30)
    assert result.returncode == 17
    _, trial = strategies.trials(lab, parent["id"])
    assert trial["status"] == "interrupted"
    saved = lab.read(trial["id"])
    assert saved["status"] == "interrupted"
    assert bool(saved["request"]["inputs"]) == (stage == "handoff")
    assert strategies.trials(lab, parent["id"])[-1] == trial
