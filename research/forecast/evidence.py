"""Offline checks for reviewed Forecast Lab receipts."""

import re
from collections import defaultdict
from datetime import UTC, datetime

from ..market_calendar import close, day
from ..market_review import instant
from ..studies import fingerprint
from .dates import window
from .signals import enrich
from .signals_vintages import day as period_day
from .signals_vintages import number


def require(condition):
    if not condition:
        raise ValueError("Invalid or ineligible forecast evidence.")


def check_source(s, at):
    """Common settlement gate; archived observations also require content checks."""
    require(s["use"] is True and s["retain"] is True and s["version"] and s["locator"])
    require(re.fullmatch("[a-f0-9]{64}", s["sha256"]))
    if s.get("expires_at") is not None:
        require(instant(s["expires_at"]) > max(at, datetime.now(UTC)))


def observation(s, at):
    check_source(s, at)
    require(s["rights"] == "use-retain" and s["sha256"] == s["digest"])
    require("inputs" not in s)
    for field in ("id", "source", "locator", "version", "instrument", "kind"):
        require(isinstance(s[field], str) and s[field].strip())
    # enrich adds both flags even if only one (or neither) was originally hashed.
    payload = {k: v for k, v in s.items() if k not in ("digest", "sha256", "use", "retain")}
    for flags in ({}, {"use": True}, {"retain": True}, {"use": True, "retain": True}):
        if fingerprint(payload | flags) == s["digest"]:
            return payload | flags | {"digest": s["digest"]}
    raise ValueError("Forecast observation digest mismatch.")


_TECHNICAL = {"mom", "trend", "long", "vol", "rsi"}
_ACCOUNTING = {"growth", "margin", "capital", "roa", "flow", "liquidity"}
_SCALARS = _TECHNICAL | _ACCOUNTING | {"close"}


class Receipts:
    def __init__(self, sources):
        self.sources = {s["id"]: s for s in sources}
        require(len(self.sources) == len(sources))
        self.groups = defaultdict(list)
        self.used = set()
        now = datetime.now(UTC)
        for s in sources:
            require(instant(s["retrieved_at"]) <= now)
            if s["kind"] in _SCALARS:
                self.groups[s["instrument"], s["kind"], s["period"]].append(s)

    def _scalar(self, key, instrument, kind, period, at):
        """Only the last eligible revision can stand for this observation."""
        records = [s for s in self.groups[instrument, kind, period] if instant(s["retrieved_at"]) <= at]
        unit = {"close": "USD", "rsi": "points"}.get(kind, "fraction")
        previous = None
        for revision, s in enumerate(sorted(records, key=lambda r: r["revision"]), 1):
            observation(s, at)
            require(type(s["revision"]) is int and s["revision"] == revision)
            require(s.get("supersedes") == (previous and previous["id"]))
            published = instant(s["available_at"])
            require(previous is None or instant(previous["available_at"]) < published)
            require(published <= instant(s["retrieved_at"]) <= at)
            require(s["unit"] == unit)
            require(number(s["value"]) or (kind == "close" and s["value"] is None))
            if kind in _ACCOUNTING:
                require(period_day(period) <= published.date())
            else:
                require(close(day(period)) <= published)
            if kind == "close":
                require(s["basis"] == "as_traded" and (s["value"] is None or s["value"] > 0))
            self.used.add(s["id"])
            previous = s
        require(previous and previous["id"] == key)
        return previous

    def close(self, key, instrument, session, value, at):
        source = self._scalar(key, instrument, "close", session, at)
        require(source["value"] == value)
        return source

    def control(self, e, instrument, cut, cutoff):
        kind = e["id"]
        require(kind in _TECHNICAL or kind in _ACCOUNTING)
        age = (period_day(cut) - period_day(e["period"])).days
        require(0 <= age <= (450 if kind in _ACCOUNTING else 0))
        s = self._scalar(e["source"], instrument, kind, e["period"], cutoff)
        require(e.keys() <= {"id", "label", "source", "value", "unit", "period",
                             "available_at", "inputs", "lag_days"})
        require(all(e[k] == s[k] for k in ("value", "unit", "available_at")))
        require(e.get("inputs", [s["id"]]) == [s["id"]])
        require(e.get("lag_days", [age]) == [age])


def _reconstruction_sources(records):
    sources = {}
    for s in records:
        if isinstance(s, dict) and isinstance(s.get("id"), str):
            # Only a referenced ID must be unambiguous in a reconstruction.
            sources[s["id"]] = s if s["id"] not in sources else None
    return sources


def _resolve_inputs(e, sources, cutoff, observations):
    inputs = e["inputs"]
    require(isinstance(inputs, list) and inputs and inputs[0] == e["source"])
    for key in inputs:
        seen = set()
        while key is not None:
            require(key not in seen)
            seen.add(key)
            s = sources[key]
            require(s is not None)
            if key not in observations:
                observations[key] = observation(s, cutoff)
            else:
                check_source(s, cutoff)
            require(instant(s["retrieved_at"]) <= cutoff)
            key = s.get("supersedes")


_PILOT_QUOTES = {"lag1", "lag2", "lag3", "lag4", "tech_benchmark", "tech_relative",
                 "tech_vol_change", "tech_drawdown", "tech_reversal"}


def signal_reason(row):
    """Separate a pilot's original cutoff gap from its later outcome exclusion."""
    if row.get("reason") == "Security identity break":
        return row.get("signal_reason", row["reason"])
    return row.get("reason")


def check_signal_reason(data, row):
    if data["mode"] != "reconstruction":
        require("signal_reason" not in row)
        return
    breaks = data.get("identity_breaks", {}).get(row["symbol"], [])
    require(isinstance(breaks, list))
    # The legacy window includes a weekend after the final trading session.
    crosses = any(row["cut"] < period_day(d).isoformat() and d[:7] <= row["end"][:7] for d in breaks)
    if crosses:
        require(isinstance(row["reason"], str) and row["reason"].strip())
    if "signal_reason" not in row:
        return
    require(crosses and row["reason"] == "Security identity break")
    require(row["signal_reason"] is None or
            (isinstance(row["signal_reason"], str) and row["signal_reason"].strip()))


def _pilot_receipt(sources, source):
    receipt = sources[source]
    require(receipt and receipt["version"] == 1)
    for field in ("raw_sha256", "sha256"):
        require(re.fullmatch("[a-f0-9]{64}", receipt[field]))


def _pilot_feature(row, evidence, sources):
    """Only the original pilot fields have a non-signals-v1 evidence format."""
    key, symbol, cut = evidence["label"], row["symbol"], row["cut"]
    require(evidence["id"] == f"pilot:{symbol}:{cut}:{key}")
    quote = f"yahoo/{symbol}.json"
    source = evidence["source"]
    observed = period_day(row.get("observed_cut", cut))
    period = period_day(evidence["period"])
    require(observed <= period_day(cut) and period <= observed)
    unit = {"tech_reversal": "sign", "fund_annual_pe": "multiple"}.get(key, "fraction")
    require(evidence["unit"] == unit)
    if key in _PILOT_QUOTES:
        require(source == ("yahoo/QQQ.json" if key == "tech_benchmark" else quote))
        require(period == observed)
    else:
        require(period <= period_day(evidence["filed"]) < observed and evidence["accession"].strip())
        age = (observed - period).days
        require(age <= 450)
        if key == "text_risk_density":
            require(source in {f"sec/{symbol}.10-K.htm.gz", f"sec/{symbol}.10-Q.htm.gz"})
            require(evidence["method"] == "risk-lexicon-v1" and 0 <= evidence["value"] <= 1)
            require(not source.endswith(".10-Q.htm.gz") or age <= 150)
        else:
            require(key in {"fund_cfo_yoy", "fund_annual_pe"} and source == f"sec/{symbol}.facts.json.gz")
            if key == "fund_annual_pe":
                require(evidence["price_source"] == quote and evidence["value"] > 0 and observed.isoformat() == cut)
                _pilot_receipt(sources, quote)
    _pilot_receipt(sources, source)


def _bound_signals(row, receipts, cutoff, sources):
    signals = []
    observed = set()
    claimed = {k for k, v in row["features"].items() if v is not None}
    if receipts is None:
        # Compatibility controls predate signal manifests. They may have no locator.
        claimed -= _TECHNICAL | _ACCOUNTING
    for e in row["evidence"]:
        derived = isinstance(e, dict) and e.get("policy") == "signals-v1"
        if not derived and receipts is None:
            key = e.get("label")
            if key not in claimed:
                continue
            _pilot_feature(row, e, sources)
        else:
            key = e["id"]
        require(key not in observed and e["label"].strip())
        require(number(e["value"]) and row["features"][key] == e["value"])
        observed.add(key)
        if derived:
            signals.append(e)
        elif receipts is not None:
            receipts.control(e, row.get("instrument", row["symbol"]), row["cut"], cutoff)
    require(claimed == observed)
    return signals


def check_signals(data, receipts):
    """Resolve signal inputs and their ancestors, keeping pilot receipts opaque."""
    sources = receipts.sources if receipts else _reconstruction_sources(data["sources"])
    observations = {}
    rows, expected = [], []
    for row in data["rows"]:
        cutoff = instant(window(row["cut"])["cutoff"])
        signals = _bound_signals(row, receipts, cutoff, sources)
        if not signals:
            continue
        for e in signals:
            _resolve_inputs(e, sources, cutoff, observations)
        rows.append(dict(row, features={}, evidence=[], signal_gaps={}))
        expected.append(signals)

    if receipts is None:
        for s in data["sources"]:
            if isinstance(s, dict) and {"kind", "digest", "rights"} <= s.keys():
                require(s["id"] in observations)
    else:
        require(sources.keys() == receipts.used | observations.keys())
    if not rows:
        return
    # One Book per signal date across the reviewed export. Comparing all metadata
    # also binds secondary inputs, policy, lags and methods.
    replay = enrich(dict(mode=data["mode"], sources=[], rows=rows), list(observations.values()))
    for row, signals in zip(replay["rows"], expected, strict=True):
        by_id = {e["id"]: e for e in row["evidence"]}
        for e in signals:
            require(fingerprint(by_id[e["id"]]) == fingerprint(e))


def check_member(row, cutoff):
    cut = period_day(row["cut"])
    require(period_day(row["entered"]) <= cut and instant(row["known_at"]) <= cutoff)
    if row.get("exit") is not None:
        require(cut < period_day(row["exit"]))
    require(row.get("observed_cut", row["cut"]) == row["cut"])
