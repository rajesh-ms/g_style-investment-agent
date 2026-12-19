"""Fictional, hand-calculated checks at the isolated worker's JSON boundary."""

import json
import os
import subprocess
from pathlib import Path

import pytest


PYTHON = os.environ.get("RESEARCH_VECTORBT_PYTHON")
WORKER = Path(__file__).resolve().parents[1] / "research/forecast/vectorbt_worker.py"
pytestmark = pytest.mark.skipif(not PYTHON, reason="Set RESEARCH_VECTORBT_PYTHON to opt in")


def run_worker(request):
    result = subprocess.run(
        [PYTHON, "-I", "-B", str(WORKER)],
        input=json.dumps(request),
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    response = json.loads(result.stdout)
    assert response["engine"] == "VectorBT 1.2.2"
    return response["models"]


def fill(day, symbol, side, quantity, price, fee):
    return {
        "day": day,
        "symbol": symbol,
        "side": side,
        "quantity": pytest.approx(quantity, abs=1e-10),
        "price": pytest.approx(price, abs=1e-10),
        "fee": pytest.approx(fee, abs=1e-10),
    }


def test_hold_controls_buy_fractional_units_once_and_mark_each_close():
    models = run_worker({
        "dates": ["2024-01-02", "2024-01-03", "2024-04-01"],
        "symbols": ["ZED", "ALF"],
        "benchmark": "IDX",
        "open": {"ALF": [40, 38, 42], "ZED": [10, 11, 12], "IDX": [100, 102, 111]},
        "close": {"ALF": [36, 44, 46], "ZED": [11, 12, 9], "IDX": [100, 110, 120]},
        "initial_cash": 204.02,
        "fee": 1.01,
        "slippage_bps": 100,
        "starts": [0, 2],
        "signals": {},
    })
    assert set(models) == {"basket_hold", "benchmark_hold"}
    # Each stock has $102.01 less $1.01, buying 10 ZED and 2.5 ALF.
    basket = models["basket_hold"]
    assert basket["equity"] == pytest.approx([200, 230, 205], abs=1e-10)
    assert basket["fills"] == [
        fill("2024-01-02", "ZED", "buy", 10, 10.10, 1.01),
        fill("2024-01-02", "ALF", "buy", 2.5, 40.40, 1.01),
    ]
    # The benchmark gets all $204.02: $203.01 / $101 = 2.01 units.
    benchmark = models["benchmark_hold"]
    assert benchmark["equity"] == pytest.approx([201, 221.10, 241.20], abs=1e-10)
    assert benchmark["fills"] == [
        fill("2024-01-02", "IDX", "buy", 2.01, 101, 1.01),
    ]


def test_only_changes_trade_at_open_and_reentry_uses_that_stocks_sale_proceeds():
    models = run_worker({
        "dates": [
            "2024-01-02", "2024-01-09", "2024-04-01", "2024-07-01",
            "2024-07-08", "2024-10-01", "2025-01-02", "2025-01-09",
        ],
        "symbols": ["ZED", "ALF"],
        "benchmark": "IDX",
        "open": {
            "ALF": [10, 11, 12, 20.20, 30, 25, 20, 21],
            "ZED": [30, 31, 32, 40, 41, 42, 43, 44],
            "IDX": [100] * 8,
        },
        "close": {
            "ALF": [11, 12, 14, 30, 25, 20, 21, 19],
            "ZED": [31, 32, 33, 42, 40, 44, 46, 48],
            "IDX": [100] * 8,
        },
        "initial_cash": 204.02,
        "fee": 1.01,
        "slippage_bps": 100,
        "starts": [0, 2, 3, 5, 6],
        "signals": {
            "rotate": [[False, True], [False, True], [True, False], [True, False], [True, True]],
            "cash": [[False, False]] * 5,
        },
    })
    assert models["cash"] == {"equity": pytest.approx([204.02] * 8), "fills": []}
    # ALF sells for 10 * $19.998 - $1.01 = $198.97. ZED still has just $102.01.
    # Re-entry buys ($198.97 - $1.01) / $20.20 = 9.8 ALF, leaving ZED untouched.
    rotate = models["rotate"]
    assert rotate["equity"] == pytest.approx(
        [212.01, 222.01, 242.01, 303.97, 298.97, 308.97, 320.80, 306.20], abs=1e-10
    )
    assert rotate["fills"] == [
        fill("2024-01-02", "ALF", "buy", 10, 10.10, 1.01),
        fill("2024-07-01", "ZED", "buy", 2.5, 40.40, 1.01),
        fill("2024-07-01", "ALF", "sell", 10, 19.998, 1.01),
        fill("2025-01-02", "ALF", "buy", 9.8, 20.20, 1.01),
    ]
