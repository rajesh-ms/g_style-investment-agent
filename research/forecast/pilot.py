"""Read the fixed historical pilot export. No programs or result files are inputs."""

import gzip
import json
import math
import re
from bisect import bisect_right
from calendar import monthrange
from datetime import UTC, date, datetime
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import numpy as np

from ..market_calendar import sessions
from . import dates, pilot_facts, pilot_text, signals

_AS_AT = "2026-12-18"


def _schedule():
    for year in range(2016, 2027):
        for month in (3, 6, 9, 12):
            cut = dates.signal(year, month)
            window = dates.window(cut)
            if window["end"] <= _AS_AT or cut == _AS_AT:
                yield cut, window


def _day(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).date().isoformat()


def _quarter_end(end):
    d = date.fromisoformat(end)
    return d.replace(day=monthrange(d.year, d.month)[1])


def _close(value):
    if type(value) in (int, float) and math.isfinite(value) and value > 0:
        return float(value)
    return None


def _split_ratios(events, retrieved):
    """New shares per old share, or unknown if the export cannot certify the basis."""
    records = events.get("splits", {}) if isinstance(events, dict) else None
    if not isinstance(records, dict):
        return None
    ratios = {}
    for event in records.values():
        if not isinstance(event, dict) or type(event.get("date")) is not int:
            return None
        try:
            day = _day(event["date"])
            if day in ratios or day > _AS_AT or day > retrieved[:10]:
                return None
            n, d = event.get("numerator"), event.get("denominator")
            if not _close(n) or not _close(d):
                return None
            ratio = Fraction(str(n)) / Fraction(str(d))
            if "splitRatio" in event:
                label = event["splitRatio"]
                if not isinstance(label, str) or not re.fullmatch(r"\d+(?:\.\d+)?:\d+(?:\.\d+)?", label):
                    return None
                left, right = map(Fraction, label.split(":"))
                if not right or left != ratio * right:
                    return None
            ratios[day] = ratio
        except (ValueError, OverflowError, OSError):
            return None
    return ratios


class _Export:
    def __init__(self, root):
        self.root = root
        self.sources = []
        self.receipts = {}
        for path, key in (("provenance.jsonl", "ticker"), ("sec/log.jsonl", "path")):
            for line in self.read(path).splitlines():
                item = json.loads(line)
                name = f"yahoo/{item[key]}.json" if key == "ticker" else f"sec/{item[key]}"
                if name in self.receipts:
                    raise ValueError("Duplicate source receipt")
                self.receipts[name] = item

    def read(self, name):
        path = self.root / name
        if not path.resolve().is_relative_to(self.root.resolve()) or not path.is_file():
            raise ValueError("Missing or invalid pilot input")
        raw = path.read_bytes()
        try:
            content = gzip.decompress(raw) if name.endswith(".gz") else raw
        except (OSError, EOFError):
            raise ValueError("Invalid compressed source digest") from None
        digest = sha256(content).hexdigest()
        record = dict(id=name, version=1, sha256=digest, raw_sha256=sha256(raw).hexdigest())
        if name.startswith(("yahoo/", "sec/")) and name != "sec/log.jsonl":
            receipt = self.receipts.get(name)
            if not receipt or receipt["sha256"] != digest:
                raise ValueError("Missing or mismatched source digest")
            record.update(retrieved=receipt["retrieved"], locator=receipt["url"])
        self.sources.append(record)
        return content

    def members(self):
        symbols = {p.stem for p in (self.root / "yahoo").glob("*.json")}
        expected = {f"yahoo/{symbol}.json" for symbol in symbols}
        if expected != {name for name in self.receipts if name.startswith("yahoo/")}:
            raise ValueError("Quote inventory and receipts disagree")
        if "QQQ" not in symbols or len(symbols) < 2 or any(
            not re.fullmatch("[A-Z][A-Z0-9.-]*", s) for s in symbols
        ):
            raise ValueError("Invalid pilot quote inventory")
        symbols.remove("QQQ")
        mapping = {}
        for cik, _, ticker, exchange in json.loads(self.read("company_tickers_exchange.json"))["data"]:
            if ticker in symbols and exchange == "Nasdaq":
                if ticker in mapping or int(cik) <= 0:
                    raise ValueError("Ambiguous issuer mapping")
                mapping[ticker] = int(cik)
        if mapping.keys() != symbols:
            raise ValueError("Missing issuer mapping")
        return mapping

    def issuer(self, symbol, cik):
        facts = json.loads(self.read(f"sec/{symbol}.facts.json.gz"))
        submissions = json.loads(self.read(f"sec/{symbol}.sub.json.gz"))
        if not (int(facts["cik"]) == int(submissions["cik"]) == cik
                and symbol in submissions["tickers"]):
            raise ValueError("Inconsistent issuer identity")
        return facts["facts"], submissions["filings"]["recent"]

    def quote(self, symbol):
        name = f"yahoo/{symbol}.json"
        data = json.loads(self.read(name))["chart"]["result"][0]
        if data["meta"]["symbol"] != symbol or data["meta"]["currency"] != "USD":
            raise ValueError("Unexpected quote issuer or currency")
        days = [_day(t) for t in data["timestamp"]]
        if days != sorted(set(days)):
            raise ValueError("Duplicate or unordered quote dates")
        values = data["indicators"]["quote"][0]["close"]
        splits = _split_ratios(data.get("events", {}), self.receipts[name]["retrieved"])
        return dict(zip(days, map(_close, values), strict=True)), splits


@lru_cache(maxsize=64)
def _aligned(cut):
    d = date.fromisoformat(cut)
    return tuple(sessions(date(d.year - 1, 1, 1), d))[-85:]


def _technical(history):
    valid = np.array(history)
    change = np.diff(valid[-15:])
    total = np.abs(change).sum()
    return dict(mom=float(valid[-1] / valid[-64] - 1),
                trend=float(valid[-1] / valid[-200:].mean() - 1),
                long=float(valid[-22] / valid[0] - 1),
                vol=float(np.std(np.diff(np.log(valid[-64:])), ddof=1) * np.sqrt(252)),
                rsi=float(100 * change.clip(0).sum() / total) if total else 50.0)


def _evidence(row, key, source, unit="fraction", **metadata):
    value = row["features"][key]
    if value is not None:
        row["evidence"].append(dict(id=f"pilot:{row['symbol']}:{row['cut']}:{key}",
                                    label=key, value=value, source=source, unit=unit, **metadata))


def _annual_pe(row, annual, splits):
    cut = row["cut"]
    if splits is None or row["observed_cut"] != cut or any(annual["period"] < d <= cut for d in splits):
        return None
    # Undo only the vendor's later unit changes, never rebase control prices.
    factor = math.prod(ratio for day, ratio in splits.items() if day > cut)
    try:
        return _close(row["price"] * factor / annual["eps"])
    except OverflowError:
        return None


def _fundamentals(row, filings, splits):
    cut = row["observed_cut"]
    filing = pilot_facts.latest(filings, cut)
    if not filing:
        row["reason"] = "Missing filing"
        return
    row.update({k: filing[k] for k in ("filing", "accession", "form", "period")})
    if pilot_facts.age(cut, filing["period"]) > 450:
        row["reason"] = "Filing period older than 450 days"
        return
    if sum(v is not None for v in filing["ratios"].values()) < 2:
        row["reason"] = "Fewer than two usable SEC ratios"
    source = f"sec/{row['symbol']}.facts.json.gz"
    features = row["features"]
    features.update(filing["ratios"])
    if filing["trend"] is not None:
        features["fund_cfo_yoy"] = filing["trend"]
    else:
        row["signal_gaps"]["fund_cfo_yoy"] = "Missing comparable nonzero operating cash flow"
    for key in (*pilot_facts.RATIOS, "fund_cfo_yoy"):
        if key in features:
            _evidence(row, key, source, period=filing["period"], filed=filing["filing"],
                      accession=filing["accession"])
    annual = pilot_facts.latest((f for f in filings if not f["form"].startswith("10-Q")), cut)
    if (not annual or pilot_facts.age(cut, annual["period"]) > 450
            or not annual["eps"] or annual["eps"] <= 0 or not math.isfinite(annual["eps"])):
        row["signal_gaps"]["fund_annual_pe"] = "Missing fresh positive annual diluted EPS"
    elif (multiple := _annual_pe(row, annual, splits)) is None:
        row["signal_gaps"]["fund_annual_pe"] = "Unresolved split or price basis"
    else:
        features["fund_annual_pe"] = multiple
        _evidence(row, "fund_annual_pe", source, "multiple", period=annual["period"],
                  filed=annual["filing"], accession=annual["accession"],
                  price_source=f"yahoo/{row['symbol']}.json")


def _row(symbol, cut, window, days, prices, benchmark, breaks, filings, splits):
    i = bisect_right(days, cut) - 1
    observed = days[i] if i >= 0 and days[i][:7] == cut[:7] else None
    price = prices.get(observed)
    row = dict(symbol=symbol, cut=cut, **window, observed_cut=observed, price=price,
               features={}, evidence=[], signal_gaps={}, reason=None)
    if price is None:
        row["reason"] = "Missing close"
    else:
        retained = [d for d in days[max(i - 255, 0):i + 1] if prices[d] is not None][-252:]
        if len(retained) < 252:
            row["reason"] = "Need 252 valid closes within 256 observations"
            return row
        if any(retained[0] < b <= cut for b in breaks):
            row["reason"] = "Security identity break"
            return row
        features = _technical([prices[d] for d in retained])
        aligned = _aligned(cut)
        features.update(signals.technical([prices.get(d) for d in aligned],
                                          [benchmark.get(d) for d in aligned]))
        row["features"] = features
        for key in features:
            source = "yahoo/QQQ.json" if key == "tech_benchmark" else f"yahoo/{symbol}.json"
            unit = {"rsi": "index", "tech_reversal": "sign"}.get(key, "fraction")
            _evidence(row, key, source, unit, period=observed)
        _fundamentals(row, filings, splits)
    return row


def _outcome(row, days, prices):
    end = row["end"]
    if end > _AS_AT:
        return None
    # Legacy reconstruction alone allows the last observation within four
    # calendar days of quarter end. Never look past the scheduled close.
    j = bisect_right(days, end) - 1
    if j < 0 or not prices[days[j]] or days[j] <= row["cut"]:
        return None
    if (_quarter_end(end) - date.fromisoformat(days[j])).days > 4:
        return None
    return dict(symbol=row["symbol"], cut=row["cut"], end=end, observed_end=days[j],
                actual=prices[days[j]], available_at=None)


def _risk(row, documents):
    if row["reason"]:
        return
    item = pilot_text.available(documents, row["observed_cut"])
    if not item:
        row["signal_gaps"]["text_risk_density"] = "No dated usable risk section"
        return
    row["features"]["text_risk_density"] = item["density"]
    _evidence(row, "text_risk_density", item["source"], period=item["period"],
              filed=item["filed"], accession=item["accession"], method="risk-lexicon-v1")


def load_pilot(root: Path, breaks: dict[str, list[str]]) -> dict:
    schedule = list(_schedule())
    archive = _Export(root)
    members = archive.members()
    if not isinstance(breaks, dict) or breaks.keys() - members.keys():
        raise ValueError("Unknown identity break")
    for days in breaks.values():
        if not isinstance(days, list) or any(
            not isinstance(d, str) or date.fromisoformat(d).isoformat() != d for d in days
        ):
            raise ValueError("Invalid identity break dates")
    benchmark, _ = archive.quote("QQQ")
    rows, outcomes = [], []
    for symbol, cik in sorted(members.items()):
        prices, splits = archive.quote(symbol)
        days = list(prices)
        facts, recent = archive.issuer(symbol, cik)
        filings = pilot_facts.filings(facts.get("us-gaap") or facts.get("ifrs-full", {}))
        documents = pilot_text.documents(archive, symbol, cik, recent)
        changes = breaks.get(symbol, [])
        panel = [_row(symbol, cut, window, days, prices, benchmark, changes, filings, splits)
                 for cut, window in schedule]
        for row in panel:
            _risk(row, documents)
            # Apply the retrospective parity exclusion only after freezing signal inputs.
            if row["features"] and any(row["cut"] < b <= _quarter_end(row["end"]).isoformat()
                                       for b in changes):
                row["signal_reason"] = row["reason"]
                row["reason"] = "Security identity break"
        rows.extend(panel)
        outcomes.extend(o for row in panel if (o := _outcome(row, days, prices)))
    if archive.receipts.keys() - {s["id"] for s in archive.sources}:
        raise ValueError("Unmatched SEC inventory receipt")
    return dict(version=1, name="pilot", mode="reconstruction", sources=archive.sources,
                rows=rows, outcomes=outcomes, identity_breaks=breaks,
                basis="USD split-adjusted close, dividends excluded")
