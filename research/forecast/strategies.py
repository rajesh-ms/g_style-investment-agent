"""Frozen quarterly forecasts -> isolated VectorBT comparison, never an order service."""

import math
import os
import re
import subprocess
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from ..journal import IntegrityError, canonical
from ..market_calendar import day, sessions
from ..studies import fingerprint
from . import archive, dates, experiment, metrics

MODELS = ("flat", "technical", "sec", "combined", "expanded", "tree", "ar", "corrected", "blend")


def _positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _quotes(root, data, symbol):
    name = f"yahoo/{symbol}.json"
    path = root / f"{symbol}.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing quote file.")
    raw = path.read_bytes()
    pins = [s["raw_sha256"] for s in data["sources"] if s.get("id") == name]
    if pins != [sha256(raw).hexdigest()]:
        raise ValueError("Quote history does not match the frozen dataset.")
    chart, = archive.decode(raw)["chart"]["result"]
    if chart["meta"]["symbol"] != symbol or chart["meta"]["currency"] != "USD":
        raise ValueError("Wrong security or currency.")
    quotes, = chart["indicators"]["quote"]
    bars = {}
    for ts, opening, close in zip(chart["timestamp"], quotes["open"], quotes["close"], strict=True):
        session = datetime.fromtimestamp(ts, UTC).date().isoformat()
        if session in bars:
            raise ValueError("Duplicate daily bar.")
        bars[session] = opening, close
    return bars


def _quarters(cuts):
    previous = None
    for cut in cuts:
        end = dates.window(cut)["end"]
        target = day(end)
        quarter = target.year * 4 + (target.month - 1) // 3
        if previous is not None and quarter != previous + 1:
            raise ValueError("Expected consecutive target quarters.")
        previous = quarter
        yield list(sessions(target.replace(month=target.month - 2, day=1), target))


def inputs(record, data, root, symbols, benchmark):
    """Require complete price-only cohorts; never send outcomes or filings to the worker."""
    if (record["action"] != "run" or record["status"] != "completed" or
            record["mode"] != "reconstruction" or data["mode"] != "reconstruction" or
            data.get("basis") != "USD split-adjusted close, dividends excluded"):
        raise ValueError("Use a completed split-adjusted pilot reconstruction.")
    names = [*symbols, benchmark]
    if (not symbols or len(names) != len(set(names)) or
            not all(re.fullmatch(r"[A-Z][A-Z0-9.-]{0,47}", s) for s in names)):
        raise ValueError("Select distinct stocks and a separate benchmark.")
    cuts = record["request"]["cuts"]
    days, starts = [], []
    for quarter in _quarters(cuts):
        starts.append(len(days))
        days.extend(quarter)
    if not days:
        raise ValueError("Select at least one quarter.")
    cases = {experiment.case_key(c): c for c in record["result"]["cases"] if c["symbol"] in symbols}
    if set(cases) != {(s, c) for s in symbols for c in cuts}:
        raise ValueError("Every symbol must have every forecast date.")
    opens, closes = {}, {}
    for symbol in names:
        bars = _quotes(root, data, symbol)
        if any(d not in bars or not all(map(_positive, bars[d])) for d in days):
            raise ValueError("Missing or invalid execution price.")
        if any(cuts[0] < d <= days[-1] for d in data.get("identity_breaks", {}).get(symbol, [])):
            raise ValueError("Security identity changed.")
        opens[symbol] = [bars[d][0] for d in days]
        closes[symbol] = [bars[d][1] for d in days]
        if symbol == benchmark:
            continue
        for cut in cuts:
            case = cases[symbol, cut]
            if (case["status"] != "resolved" or not case["challenger_eligible"] or
                    case["end"] != dates.window(cut)["end"] or cut not in bars or
                    case["price"] != bars[cut][1] or case["actual"] != bars[case["end"]][1] or
                    not all(_positive(case["predictions"].get(m, {}).get("point")) for m in MODELS)):
                raise ValueError("Incomplete forecast or mismatched price endpoint.")
    signals = {
        m: [[cases[s, c]["predictions"][m]["point"] > cases[s, c]["price"] for s in symbols] for c in cuts]
        for m in MODELS if m != "flat"
    }
    return dict(dates=days, starts=starts, symbols=symbols, benchmark=benchmark, open=opens,
                close=closes, signals=signals, initial_cash=100000., fee=1., slippage_bps=5.)


def _same(expected, observed):
    if type(observed) not in (int, float) or not math.isclose(expected, observed, rel_tol=1e-10, abs_tol=1e-8):
        raise ValueError("VectorBT and the independent ledger disagree.")


def reconcile(payload, model, simulation):
    """Rebuild the expected trades and every daily mark independently of VectorBT."""
    names = [payload["benchmark"]] if model == "benchmark_hold" else payload["symbols"]
    start, fee, slip = payload["initial_cash"], payload["fee"], payload["slippage_bps"] / 10000
    cash = dict.fromkeys(names, start / len(names))
    held = dict.fromkeys(names, 0.)
    signals = payload["signals"].get(model, [[True] * len(names)] * len(payload["starts"]))
    changes = dict(zip(payload["starts"], signals, strict=True))
    trades = {(f["day"], f["symbol"]): f for f in simulation["fills"]}
    if len(trades) != len(simulation["fills"]):
        raise ValueError("Duplicate fills.")
    equity = simulation["equity"]
    peak, drawdown = start, 0.
    for index, (session, mark) in enumerate(zip(payload["dates"], equity, strict=True)):
        for symbol, invested in zip(names, changes[index], strict=True) if index in changes else ():
            if invested == bool(held[symbol]):
                continue
            opening = payload["open"][symbol][index]
            price = opening * (1 + slip if invested else 1 - slip)
            size = (cash[symbol] - fee) / price if invested else held[symbol]
            if size <= 0:
                raise ValueError("Insufficient cash for a fill.")
            fill = trades.pop((session, symbol), None)
            if not fill or fill["side"] != ("buy" if invested else "sell"):
                raise ValueError("Missing or incorrect order.")
            _same(size, fill["quantity"])
            _same(price, fill["price"])
            _same(fee, fill["fee"])
            cash[symbol] = 0. if invested else size * price - fee
            held[symbol] = size if invested else 0.
        _same(math.fsum(cash[s] + held[s] * payload["close"][s][index] for s in names), mark)
        peak = max(peak, mark)
        drawdown = min(drawdown, mark / peak - 1)
    if trades:
        raise ValueError("Unexpected order.")
    values = [equity[i - 1] for i in payload["starts"][1:]] + [equity[-1]]
    growth = values[-1] / start
    return dict(values=values, total_return=growth - 1, orders=len(simulation["fills"]),
                cagr=growth ** (4 / len(values)) - 1, max_drawdown=drawdown)


def _execute(payload):
    python = Path(os.environ.get("RESEARCH_VECTORBT_PYTHON", ""))
    if not python.is_absolute() or not python.is_file():
        raise ValueError("Configure a local VectorBT interpreter.")
    worker = Path(__file__).with_name("vectorbt_worker.py")
    try:
        run = subprocess.run([str(python), "-I", "-B", str(worker)], input=canonical(payload).encode(),
                             capture_output=True, timeout=180, check=True)
    except subprocess.SubprocessError as exc:
        raise ValueError("Local VectorBT execution failed.") from exc
    result = archive.decode(run.stdout)
    if (result["engine"] != "VectorBT 1.2.2" or
            result["models"].keys() != payload["signals"].keys() | {"basket_hold", "benchmark_hold"}):
        raise ValueError("Wrong VectorBT version or incomplete strategy set.")
    return result


def pin(root, payload):
    """The execution snapshot stays with its journal, separate from the dataset catalog."""
    digest = fingerprint(payload)
    path = root / "strategies" / digest
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(canonical(payload).encode())
    except FileExistsError:
        if path.is_symlink() or sha256(path.read_bytes()).hexdigest() != digest:
            raise IntegrityError from None
    return digest


def _summarize(record, payload, response, identity):
    days = payload["dates"]
    quarters = [dict(cut=cut, first=days[i], end=dates.window(cut)["end"])
                for cut, i in zip(record["request"]["cuts"], payload["starts"], strict=True)]
    selected = [c for c in record["result"]["cases"] if c["symbol"] in payload["symbols"]]
    scores = metrics.summarize(selected)
    summaries = {}
    for name in (*MODELS, "basket_hold", "benchmark_hold"):
        score = scores["models"].get(name, {})
        strategy = (dict(total_return=None, cagr=None, max_drawdown=None, orders=None, values=[])
                    if name == "flat" else reconcile(payload, name, response["models"][name]))
        summaries[name] = dict(strategy, scored=score.get("scored", 0), mape=score.get("mape"),
                               direction=None if name == "flat" else score.get("direction"),
                               within10=score.get("within10"))
        periods = []
        previous = payload["initial_cash"]
        for i, quarter in enumerate(quarters):
            current = scores["periods"][quarter["cut"]].get(name, {})
            end = strategy["values"][i] if strategy["values"] else None
            periods.append({"scored": current.get("scored", 0), "mape": current.get("mape"),
                            "return": end / previous - 1 if end is not None else None})
            previous = end
        summaries[name]["periods"] = periods
    terms = {k: payload[k] for k in ("symbols", "benchmark", "initial_cash", "fee", "slippage_bps")}
    return dict(terms, id=identity, parent_id=record["id"], parent_digest=record["digest"],
                engine=response["engine"], sessions=len(days), first=days[0], last=days[-1],
                quarters=quarters, models=summaries)


def compare(lab, parent_id, root, symbols, benchmark):
    """One explicit operator invocation records one trial, including execution failures."""
    parent = lab.read(parent_id)
    data = lab.data(parent["dataset_id"])
    payload = inputs(parent, data, root, symbols, benchmark)
    identity = str(uuid4())
    request = dict(action="vectorbt", version=2, dataset_id=parent["dataset_id"],
                   parent_id=parent_id, parent_digest=parent["digest"], inputs=pin(lab.root, payload),
                   symbols=symbols, benchmark=benchmark, models=list(MODELS), cuts=parent["request"]["cuts"])
    with lab.ledger.writer(identity):
        lab.ledger.begin(identity, request)
        try:
            response = _execute(payload)
            summary = _summarize(parent, payload, response, identity)
            lab.ledger.finish(identity, dict(summary=summary, daily=response["models"], dates=payload["dates"]))
        except Exception:
            lab.ledger.finish(identity, {"reason": "Strategy comparison failed."}, "failed")
            raise
    return summary


def verify(root, entry, parent):
    """Replay the reference calculation even if the optional runtime is not installed."""
    request, result = entry["request"], entry["result"]
    digest = request["inputs"]
    if (not re.fullmatch("[a-f0-9]{64}", digest) or request["version"] not in (1, 2) or
            request["parent_id"] != parent["id"] or request["parent_digest"] != parent["digest"] or
            entry["dataset_id"] != parent["dataset_id"] or parent["status"] != "completed" or
            request["cuts"] != parent["request"]["cuts"] or request["models"] != list(MODELS)):
        raise IntegrityError
    path = root / "strategies" / digest
    try:
        raw = path.read_bytes()
        if path.is_symlink() or sha256(raw).hexdigest() != digest:
            raise IntegrityError
        payload = archive.decode(raw)
        if (payload["dates"] != result["dates"] or payload["symbols"] != request["symbols"]
                or payload["benchmark"] != request["benchmark"]):
            raise IntegrityError
        response = {"engine": "VectorBT 1.2.2", "models": result["daily"]}
        summary = _summarize(parent, payload, response, entry["id"])
        stored = result["summary"]
        if request["version"] == 1:
            # The first receipt kept the same daily ledger without the quarterly breakdown.
            stored = dict(stored, models={m: dict(row, periods=summary["models"][m]["periods"])
                                          for m, row in stored["models"].items()})
        if summary != stored:
            raise IntegrityError
        return summary
    except (OSError, ValueError, LookupError, TypeError, ArithmeticError) as exc:
        raise IntegrityError from exc


def linked_reports(lab, parent):
    """Only display immutable comparisons for this verified run; never start a worker on read."""
    def linked(entry):
        return entry["action"] == "vectorbt" and entry["request"]["parent_id"] == parent["id"]

    reports = []
    for entry in lab.ledger.records(detail=linked).values():
        if not linked(entry) or entry["status"] != "completed":
            continue
        reports.append(verify(lab.root, entry, parent))
    return reports


def trials(lab, parent_id):
    return [dict(id=e["id"], status=e["status"], created_at=e["created_at"],
                 symbols=e["request"]["symbols"], benchmark=e["request"]["benchmark"])
            for e in lab.ledger.records().values()
            if e["action"] == "vectorbt" and e["request"]["parent_id"] == parent_id]
