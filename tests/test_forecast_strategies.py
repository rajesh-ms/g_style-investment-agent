import hashlib
import json
import os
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
    for symbol in [*basket, "INDEX"]:
        quote = dict(open=[10.] * len(dates), close=[12.] * len(dates))
        bars = dict(meta=dict(symbol=symbol, currency="USD"),
                    timestamp=[int(datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp()) for d in dates],
                    indicators=dict(quote=[quote]))
        raw = json.dumps({"chart": {"result": [bars]}}).encode()
        (tmp_path / f"{symbol}.json").write_bytes(raw)
        data["sources"].append(dict(id=f"yahoo/{symbol}.json", raw_sha256=hashlib.sha256(raw).hexdigest()))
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
    for row in data["rows"]:
        if row["cut"] in record["request"]["cuts"]:
            row["price"] = 12.
    for outcome in data["outcomes"]:
        if outcome["cut"] in record["request"]["cuts"]:
            outcome["actual"] = 12.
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
    for key, field in [("rows", "price"), ("outcomes", "actual")]:
        for row in data[key]:
            if row["cut"] in record["request"]["cuts"]:
                row[field] = 12.
    draft = dict(record["request"], dataset_id=lab.ingest(data), action="run")
    parent = lab.submit(draft, lab.preview(draft)["preview_digest"], str(uuid4()))
    monkeypatch.delenv("RESEARCH_VECTORBT_PYTHON", raising=False)
    assert main(["--db", str(db), "vectorbt", parent["id"], "--quotes", str(tmp_path),
                 "--symbols", *symbols, "--benchmark", "INDEX"]) == 1
    assert main(["--db", str(db), "trials", parent["id"]]) == 0
    [trial] = json.loads(capsys.readouterr().out)
    assert trial["status"] == "failed"
    assert lab.read(trial["id"])["status"] == "failed"
