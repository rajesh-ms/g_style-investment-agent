"""Isolated, one-request VectorBT simulation on split-adjusted prices."""

import json
import sys

import numpy as np
import vectorbt as vbt
from vectorbt.portfolio.enums import OrderSide


def simulate(request, symbols, targets=None):
    opens = np.array([request["open"][s] for s in symbols], dtype=float).T
    closes = np.array([request["close"][s] for s in symbols], dtype=float).T
    # Long-only orders: +inf spends available cash, -inf closes, NaN does nothing.
    sizes = np.full(closes.shape, np.nan)
    if targets is None:
        sizes[0] = np.inf
    else:
        changes = np.diff(np.asarray(targets, dtype=int), axis=0, prepend=0)
        sizes[request["starts"]] = np.select(
            [changes > 0, changes < 0], [np.inf, -np.inf], default=np.nan
        )
    portfolio = vbt.Portfolio.from_orders(
        close=closes,
        price=opens,
        size=sizes,
        direction="longonly",
        init_cash=request["initial_cash"] / len(symbols),
        cash_sharing=False,
        fixed_fees=request["fee"],
        slippage=request["slippage_bps"] / 10_000,
        raise_reject=True,
    )
    fills = [
        {
            "day": request["dates"][order["idx"]],
            "symbol": symbols[order["col"]],
            "side": "buy" if order["side"] == OrderSide.Buy else "sell",
            "quantity": float(order["size"]),
            "price": float(order["price"]),
            "fee": float(order["fees"]),
        }
        for order in np.sort(portfolio.order_records, order=["idx", "col"])
    ]
    return {"equity": portfolio.value(group_by=True).tolist(), "fills": fills}


def main():
    request = json.load(sys.stdin)
    stocks = request["symbols"]
    models = {name: simulate(request, stocks, targets) for name, targets in request["signals"].items()}
    models["basket_hold"] = simulate(request, stocks)
    models["benchmark_hold"] = simulate(request, [request["benchmark"]])
    response = {"engine": f"VectorBT {vbt.__version__}", "models": models}
    print(json.dumps(response, allow_nan=False))


if __name__ == "__main__":
    main()
