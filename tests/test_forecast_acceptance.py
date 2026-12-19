"""Private acceptance is deliberately separate from model fitting."""

import json
import os
from pathlib import Path

import pytest


def test_changed_oracle_is_not_a_match():
    from research.forecast.acceptance import reconcile
    actual = dict(symbol="AAA",cut="2026-06-18",end="2026-09-30",price=10,actual=11,
                  predictions={m:{"point":10} for m in ("flat","technical","sec","combined")})
    expected = {("AAA","2026-06-18"):dict(price=10,actual=11,forecast=[10,10,10,10.01])}
    with pytest.raises(ValueError):
        reconcile([actual],expected,{})
    expected[("AAA","2026-06-18")]["forecast"][-1]=10
    assert reconcile([actual],expected,{})["matched"] == 1


def test_wrong_abstention_reason_blocks_parity():
    from research.forecast.acceptance import reconcile
    bad=dict(symbol="AAA",cut="2026-03-18",end="2026-06-30",price=100,actual=80,
             status="abstained",reason="Missing close")
    expected={("AAA","2026-03-18"):dict(bad,reason="Fewer than two usable SEC ratios")}
    with pytest.raises(ValueError):
        reconcile([bad],{},expected)


@pytest.mark.skipif(not os.environ.get("RESEARCH_FORECAST_CHECK"), reason="Private pilot inputs")
def test_private_refit(tmp_path):
    from research.forecast.acceptance import verify_pilot
    config=Path(os.environ["RESEARCH_FORECAST_CHECK"])
    manifest=json.loads(config.read_text(encoding="utf-8"))
    report=verify_pilot(config, tmp_path)
    assert report["matched"] == manifest["historical"]+manifest["pending"]
    assert report["pending"] == manifest["pending"]
    assert report["abstained"] == len(manifest["abstentions"])


@pytest.mark.skipif(not os.getenv("RESEARCH_FIVE_YEAR_CHECK"), reason="Private five-year trial")
def test_twenty_completed_nasdaq_quarters():
    """Check the dated experiment, not a minimum size restriction on the reusable CLI."""
    from hashlib import sha256
    from statistics import mean
    from research.forecast import strategies
    from research.forecast.service import Lab
    from research.journal import Journal
    from research.studies import fingerprint

    config = json.loads(Path(os.environ["RESEARCH_FIVE_YEAR_CHECK"]).read_text(encoding="utf-8"))
    lab = Lab(Journal(Path(config["journal"])))
    parent = lab.read(config["run"], report_only=True)
    [report] = [r for r in parent["strategy_reports"] if r["id"] == config["trial"]]
    data = lab.data(parent["dataset_id"])
    root = Path(config["root"])
    mapping = "company_tickers_exchange.json"
    raw = (root / mapping).read_bytes()
    assert [s["raw_sha256"] for s in data["sources"] if s["id"] == mapping] == [sha256(raw).hexdigest()]
    nasdaq = {s for _, _, s, exchange in json.loads(raw)["data"] if exchange == "Nasdaq"}
    symbols = report["symbols"]
    assert len(set(symbols)) == len(symbols) >= 10 and set(symbols) <= nasdaq
    quarters = report["quarters"]
    assert [q["end"] for q in quarters] == [
        "2021-12-31", "2022-03-31", "2022-06-30", "2022-09-30", "2022-12-30",
        "2023-03-31", "2023-06-30", "2023-09-29", "2023-12-29", "2024-03-28",
        "2024-06-28", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30",
        "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30",
    ]
    assert all(w["latest"] < w["cut"] for w in parent["result"]["windows"])
    payload = strategies.inputs(parent, data, root / "yahoo", symbols, report["benchmark"])
    assert fingerprint(payload) == lab.ledger.read(report["id"])["request"]["inputs"]
    for i, quarter in enumerate(quarters):
        rows = [c for c in parent["result"]["cases"] if c["symbol"] in symbols and c["end"] == quarter["end"]]
        assert len(rows) == len(symbols) and {r["symbol"] for r in rows} == set(symbols)
        for model in strategies.MODELS:
            errors = []
            for r in rows:
                delta = r["predictions"][model]["point"] - r["actual"]
                assert r["errors"][model]["dollars"] == pytest.approx(delta)
                errors.append(abs(delta) / r["actual"])
            period = report["models"][model]["periods"][i]
            assert period["scored"] == len(symbols)
            assert period["mape"] == pytest.approx(mean(errors))
