"""Frozen quarterly forecasts -> isolated VectorBT comparison, never an order service."""

import math
import os
import re
import subprocess
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from ..journal import IntegrityError, SubmissionConflict, canonical, utc
from ..market_calendar import day, sessions
from ..studies import fingerprint
from . import archive, dates, experiment, metrics, models

MODELS = (*models.CONTROLS, "expanded", "tree", "ar", "corrected", "blend")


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


def _instructions(record, data, symbols, benchmark):
    """Derive the complete trading rule from the parent, never from saved orders."""
    if (record["action"] != "run" or record["status"] != "completed" or
            record["mode"] != "reconstruction" or data["mode"] != "reconstruction" or
            data.get("basis") != "USD split-adjusted close, dividends excluded"):
        raise ValueError("Use a completed split-adjusted pilot reconstruction.")
    if (not isinstance(symbols, list) or not symbols or
            not all(_symbol(s) for s in [*symbols, benchmark]) or
            len({*symbols, benchmark}) != len(symbols) + 1):
        raise ValueError("Select distinct stocks and a separate benchmark.")
    cuts = record["request"]["cuts"]
    days, starts = [], []
    for quarter in _quarters(cuts):
        starts.append(len(days))
        days.extend(quarter)
    if not days:
        raise ValueError("Select at least one quarter.")
    instruments = {}
    for row in data["rows"]:
        symbol = row["symbol"]
        if symbol in symbols or symbol == benchmark:
            if cuts[0] <= row["cut"] <= days[-1]:
                instrument = row.get("instrument", symbol)
                if instruments.setdefault(symbol, instrument) != instrument:
                    raise ValueError("Security identity changed.")
    for symbol in [*symbols, benchmark]:
        if any(cuts[0] < d <= days[-1] for d in data.get("identity_breaks", {}).get(symbol, [])):
            raise ValueError("Security identity changed.")
    selected = [c for c in record["result"]["cases"] if c["symbol"] in symbols]
    cases = {experiment.case_key(c): c for c in selected}
    if len(selected) != len(cases) or set(cases) != {(s, c) for s in symbols for c in cuts}:
        raise ValueError("Every symbol must have every forecast date.")
    for case in selected:
        if (case["status"] != "resolved" or case["challenger_eligible"] is not True or
                case["end"] != dates.window(case["cut"])["end"] or models.challenger_gap(case, case) or
                not _positive(case["price"]) or not _positive(case["actual"]) or
                not all(_positive(case["predictions"].get(m, {}).get("point")) for m in MODELS)):
            raise ValueError("Incomplete forecast or mismatched price endpoint.")
    signals = {
        m: [[cases[s, c]["predictions"][m]["point"] > cases[s, c]["price"] for s in symbols] for c in cuts]
        for m in MODELS if m != "flat"
    }
    return dict(dates=days, starts=starts, symbols=symbols, benchmark=benchmark,
                signals=signals, initial_cash=100000., fee=1., slippage_bps=5.), cases


def _symbol(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Z][A-Z0-9.-]{0,47}", value)


def _check_prices(payload, cases):
    names = {*payload["symbols"], payload["benchmark"]}
    index = {d: i for i, d in enumerate(payload["dates"])}
    for panel in (payload["open"], payload["close"]):
        if (not isinstance(panel, dict) or panel.keys() != names or
                any(not isinstance(series, list) or len(series) != len(index) or
                    not all(map(_positive, series)) for series in panel.values())):
            raise ValueError("Missing or invalid execution price.")
    for (symbol, cut), case in cases.items():
        close = payload["close"][symbol]
        # The very first signal precedes the execution snapshot.
        if (close[index[case["end"]]] != case["actual"] or
                (cut in index and close[index[cut]] != case["price"])):
            raise ValueError("Mismatched price endpoint.")


def inputs(record, data, root, symbols, benchmark):
    """Require complete price-only cohorts; never send outcomes or filings to the worker."""
    rules, cases = _instructions(record, data, symbols, benchmark)
    cuts, days = record["request"]["cuts"], rules["dates"]
    opens, closes = {}, {}
    for symbol in [*symbols, benchmark]:
        bars = _quotes(root, data, symbol)
        if any(d not in bars for d in days):
            raise ValueError("Missing or invalid execution price.")
        opens[symbol] = [bars[d][0] for d in days]
        closes[symbol] = [bars[d][1] for d in days]
        if symbol == benchmark:
            continue
        first = cuts[0]
        if first not in bars or not _positive(bars[first][1]) or cases[symbol, first]["price"] != bars[first][1]:
            raise ValueError("Mismatched first signal price.")
    payload = dict(rules, open=opens, close=closes)
    _check_prices(payload, cases)
    return payload


def _same(expected, observed):
    if type(observed) not in (int, float) or not math.isclose(expected, observed, rel_tol=1e-10, abs_tol=1e-8):
        raise ValueError("VectorBT and the independent ledger disagree.")


def reconcile(payload, model, simulation):
    """Rebuild the expected trades and every daily mark independently of VectorBT."""
    if (not isinstance(simulation, dict) or simulation.keys() != {"fills", "equity"} or
            not isinstance(simulation["fills"], list) or not isinstance(simulation["equity"], list) or
            any(not isinstance(f, dict) or f.keys() != {"day", "symbol", "side", "quantity", "price", "fee"}
                or not _positive(f["quantity"]) or not _positive(f["price"]) for f in simulation["fills"])):
        raise ValueError("Invalid daily ledger.")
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
    return archive.decode(run.stdout)


def pin(root, payload):
    """The execution snapshot stays with its journal, separate from the dataset catalog."""
    digest = fingerprint(payload)
    archive.publish(root / "strategies" / digest, canonical(payload).encode())
    return digest


def _summarize(record, payload, response, identity):
    if (response["engine"] != "VectorBT 1.2.2" or
            response["models"].keys() != payload["signals"].keys() | {"basket_hold", "benchmark_hold"}):
        raise ValueError("Wrong VectorBT version or incomplete strategy set.")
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


def _reserve(ledger, identity, request):
    # The immutable v2 begin event needs the snapshot digest, which does not
    # exist yet. Keep the same ID visible across validation and handoff.
    with ledger.journal.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS forecast_strategy_pending(
            identity TEXT PRIMARY KEY, parent TEXT NOT NULL, stamp TEXT NOT NULL, request TEXT NOT NULL)""")
        db.execute("INSERT INTO forecast_strategy_pending VALUES (?, ?, ?, ?)",
                   (identity, request["parent_id"], utc(ledger.clock()), canonical(request)))


def _begin(ledger, identity, request):
    if not ledger.begin(identity, request):
        raise SubmissionConflict
    _clear_pending(ledger, identity)


def _clear_pending(ledger, identity):
    with ledger.journal.connect() as db:
        db.execute("DELETE FROM forecast_strategy_pending WHERE identity=?", (identity,))


def _request(parent, symbols, benchmark):
    safe_symbols = [s for s in symbols if _symbol(s)] if isinstance(symbols, list) else []
    return dict(action="vectorbt", version=2, dataset_id=parent["dataset_id"],
                parent_id=parent["id"], parent_digest=parent["digest"], inputs=None,
                symbols=safe_symbols, benchmark=benchmark if _symbol(benchmark) else None,
                models=list(MODELS), cuts=parent["request"].get("cuts", []))


def compare(lab, parent_id, root, symbols, benchmark):
    """One explicit operator invocation records one trial, including validation failures."""
    parent = lab.read(parent_id)
    identity = str(uuid4())
    request = _request(parent, symbols, benchmark)
    with lab.ledger.writer(identity):
        _reserve(lab.ledger, identity, request)
        try:
            data = lab.data(parent["dataset_id"])
            payload = inputs(parent, data, root, symbols, benchmark)
            request["inputs"] = pin(lab.root, payload)
        except BaseException as exc:
            _begin(lab.ledger, identity, request)
            status = "rejected" if isinstance(exc, ValueError) else "failed"
            if not isinstance(exc, Exception):
                status = "interrupted"
            lab.ledger.finish(identity, {"reason": "Strategy inputs unavailable or invalid."}, status)
            raise
        _begin(lab.ledger, identity, request)
        try:
            response = _execute(payload)
            summary = _summarize(parent, payload, response, identity)
        except Exception:
            lab.ledger.finish(identity, {"reason": "Strategy comparison failed."}, "failed")
            raise
        lab.ledger.finish(identity, dict(summary=summary, daily=response["models"], dates=payload["dates"]))
    return summary


def verify(root, entry, parent, data):
    """Replay the reference calculation even if the optional runtime is not installed."""
    try:
        request, result = entry["request"], entry["result"]
        digest = request["inputs"]
        if (entry["status"] != "completed" or entry["action"] != "vectorbt" or
                request["action"] != "vectorbt" or not re.fullmatch("[a-f0-9]{64}", digest) or
                type(request["version"]) is not int or request["version"] not in (1, 2) or
                request["parent_id"] != parent["id"] or request["parent_digest"] != parent["digest"] or
                not entry["dataset_id"] == request["dataset_id"] == parent["dataset_id"] or
                request["cuts"] != parent["request"]["cuts"] or request["models"] != list(MODELS)):
            raise IntegrityError
        path = root / "strategies" / digest
        raw = path.read_bytes()
        if path.is_symlink() or sha256(raw).hexdigest() != digest:
            raise IntegrityError
        payload = archive.decode(raw)
        rules, cases = _instructions(parent, data, request["symbols"], request["benchmark"])
        # Canonical JSON distinguishes boolean positions from 0/1 and indices from floats.
        expected = dict(rules, open=payload["open"], close=payload["close"])
        if rules["dates"] != result["dates"] or canonical(expected).encode() != raw:
            raise IntegrityError
        _check_prices(expected, cases)
        response = {"engine": "VectorBT 1.2.2", "models": result["daily"]}
        summary = _summarize(parent, expected, response, entry["id"])
        stored = result["summary"]
        if request["version"] == 1:
            # The first receipt kept the same daily ledger without the quarterly breakdown.
            stored = dict(stored, models={m: dict(row, periods=summary["models"][m]["periods"])
                                          for m, row in stored["models"].items()})
        if canonical(summary) != canonical(stored):
            raise IntegrityError
        return summary
    except (OSError, ValueError, LookupError, TypeError, ArithmeticError, AttributeError, RecursionError) as exc:
        raise IntegrityError from exc


def linked_reports(lab, parent, data):
    """Only display immutable comparisons for this verified run; never start a worker on read."""
    def linked(entry):
        return entry["action"] == "vectorbt" and entry["request"]["parent_id"] == parent["id"]

    reports = []
    for entry in lab.ledger.records(detail=linked).values():
        if not linked(entry) or entry["status"] != "completed":
            continue
        # Report reads link trials before Lab.read projects the verified dataset mode.
        if "mode" not in parent:
            mode = parent["result"].get("cohort") or data["mode"]
            parent = dict(parent, mode=mode)
        reports.append(verify(lab.root, entry, parent, data))
    return reports


def trials(lab, parent_id):
    """Discover trials and seal abandoned validations without redispatching them."""
    with lab.ledger.journal.connect() as db:
        pending = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='forecast_strategy_pending'").fetchone():
            pending = db.execute("SELECT identity, stamp, request FROM forecast_strategy_pending WHERE parent=?",
                                 (parent_id,)).fetchall()
    # Read reservations first: a concurrent handoff may appear in both snapshots.
    entries = lab.ledger.records()
    for identity, stamp, raw in pending:
        request = archive.decode(raw.encode())
        if canonical(_request(entries[parent_id], request["symbols"], request["benchmark"])) != raw:
            raise IntegrityError
        try:
            with lab.ledger.writer(identity):
                current = lab.ledger.records().get(identity)
                if current is None:
                    lab.ledger.begin(identity, request)
                elif canonical(dict(current["request"], inputs=None)) != raw:
                    raise IntegrityError
                if current is None or current["status"] == "running":
                    lab.ledger.finish(identity, {"reason": "Strategy validation interrupted."}, "interrupted")
                _clear_pending(lab.ledger, identity)
                entries[identity] = lab.ledger.read(identity)
        except SubmissionConflict:
            entries.setdefault(identity, dict(id=identity, action="vectorbt", created_at=stamp,
                                              status="running", request=request))
    return [dict(id=e["id"], status=e["status"], created_at=e["created_at"],
                 symbols=e["request"]["symbols"], benchmark=e["request"]["benchmark"])
            for e in entries.values()
            if e["action"] == "vectorbt" and e["request"]["parent_id"] == parent_id]
