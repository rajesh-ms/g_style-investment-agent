"""Forecast Lab v1: candidate-only features, never labels or control inputs."""

import re
from copy import deepcopy
from datetime import date
from math import isfinite, log, sqrt
from statistics import pstdev

from .signals_vintages import Book, Gap, instant, number


def _positive(value):
    return number(value) and value > 0


def technical(prices: list[float], benchmark: list[float]) -> dict:
    """Use aligned, already split-adjusted closes, oldest to decision close."""
    result = {}

    def monthly(series, offset, name):
        if len(series) >= offset + 22:
            start, end = series[-22 - offset], series[-1 - offset]
            if _positive(start) and _positive(end) and isfinite(change := end / start - 1):
                result[name] = change

    for i in range(1, 5):
        monthly(prices, (i - 1) * 21, f"lag{i}")
    monthly(benchmark, 0, "tech_benchmark")
    if "lag1" in result and "tech_benchmark" in result:
        result["tech_relative"] = result["lag1"] - result["tech_benchmark"]
    if len(prices) >= 64 and all(map(_positive, prices[-64:])):
        result["tech_drawdown"] = prices[-1] / max(prices[-64:]) - 1
    if "lag1" in result and "lag2" in result:
        recent, prior = result["lag1"], result["lag2"]
        result["tech_reversal"] = int(recent > 0 > prior) - int(recent < 0 < prior)
    if len(prices) >= 43 and all(map(_positive, prices[-43:])):
        changes = [log(b) - log(a) for a, b in zip(prices[-43:], prices[-42:])]
        result["tech_vol_change"] = (pstdev(changes[21:]) - pstdev(changes[:21])) * sqrt(252)
    return result


_FEATURES = """
lag1 lag2 lag3 lag4 tech_benchmark tech_relative tech_sector tech_drawdown
tech_vol_change tech_reversal macro_rate macro_rate_change macro_inflation
macro_spread fund_surprise fund_pe fund_cash_flow fund_guidance
text_sentiment text_risk_change text_novelty text_conflict
""".split()


def _tokens(text):
    return tuple(re.findall("[a-z]+", text.lower()))


def _tone(words):
    positive = sum(w in {"growth", "strong", "gain", "improved", "beat", "raised"} for w in words)
    negative = sum(w in {"decline", "weak", "loss", "risk", "miss", "cut"} for w in words)
    return (positive - negative) / max(1, positive + negative)


class _Signals:
    def __init__(self, row, sources, book):
        self.row = row
        self.sources = sources
        self.book = book
        self.cut = book.cut
        self.instrument = row.get("instrument", row["symbol"])
        gaps = row.setdefault("signal_gaps", {})
        for key in _FEATURES:
            if row["features"].get(key) is None:
                gaps.setdefault(key, "missing")

    def missing(self, keys, reason):
        for key in keys:
            if key in self.row["signal_gaps"]:
                self.row["signal_gaps"][key] = str(reason)

    def add(self, key, value, inputs, unit="fraction", **metadata):
        if not number(value):
            self.missing([key], "value")
            return
        for r in inputs:
            while r and r["id"] not in self.sources:
                self.sources[r["id"]] = r
                r = self.book.records.get(r.get("supersedes"))
        stamps = [r["available_at"] for r in inputs]
        if "price" in metadata and self.row.get("available_at"):
            stamps.append(self.row["available_at"])
        if any(len(stamp) == 10 for stamp in stamps):
            available = max(stamp[:10] for stamp in stamps)
        else:
            available = max(stamps, key=instant)
        evidence = {
            "id": key, "label": key, "value": value, "unit": unit, "source": inputs[0]["id"],
            "policy": "signals-v1", "period": self.cut.isoformat(), "available_at": available,
            "inputs": [r["id"] for r in inputs],
            "lag_days": [(self.cut - date.fromisoformat(r["period"])).days for r in inputs],
            **metadata,
        }
        existing = [e for e in self.row["evidence"] if e["id"] == key]
        if existing or self.row["features"].get(key) is not None:
            if existing == [evidence] and self.row["features"].get(key) == value:
                return
            raise ValueError("Conflicting forecast feature; enrich a fresh base dataset.")
        self.row["features"][key] = value
        self.row["signal_gaps"].pop(key, None)
        self.row["evidence"].append(evidence)

    def macro(self):
        for kind, age in (("inflation", 75), ("rate", 31), ("spread", 14)):
            key = "macro_" + kind
            try:
                releases = self.book.series(kind, kind, age)
                self.add(key, releases[0]["value"], releases[:1])
                if kind == "rate" and len(releases) > 1:
                    if (self.cut - date.fromisoformat(releases[1]["period"])).days > 62:
                        raise Gap("stale")
                    self.add("macro_rate_change", releases[0]["value"] - releases[1]["value"],
                             releases[:2])
            except Gap as gap:
                self.missing([key, "macro_rate_change"] if kind == "rate" else [key], gap)

    def compatible(self, *records):
        for r in records:
            if "sector" in r and r["sector"] != self.row.get("sector"):
                raise Gap("sector")
            if not self.row.get("split") or r.get("split") != self.row["split"]:
                raise Gap("split")
            if r.get("basis") != "diluted":
                raise Gap("basis")

    def surprise(self):
        eps = self.book.series("eps", self.instrument, 150)[0]
        self.compatible(eps)
        original = list(self.book.history(eps))[-1]
        release = instant(original["available_at"])
        try:
            estimates = self.book.series("consensus", self.instrument, 150)
        except Gap as gap:
            if str(gap) == "missing":
                raise Gap("missing consensus") from None
            raise
        for head in estimates:
            if head["period"] != eps["period"]:
                continue
            for estimate in self.book.history(head):
                if instant(estimate["retrieved_at"]) >= release:
                    continue
                self.compatible(estimate)
                if estimate["value"] == 0:
                    raise Gap("invalid ratio")
                delta = (eps["value"] - estimate["value"]) / abs(estimate["value"])
                self.add("fund_surprise", delta, [eps, estimate])
                return
        raise Gap("missing pre-release consensus")

    def pe(self):
        earnings = self.book.series("eps_ttm", self.instrument, 150)[0]
        self.compatible(earnings)
        if self.row.get("observed_cut", self.row["cut"]) != self.row["cut"]:
            raise Gap("price")
        price = self.row["price"]
        if not _positive(price) or earnings["value"] <= 0:
            raise Gap("invalid ratio")
        self.add("fund_pe", price / earnings["value"], [earnings], "multiple", price=price)

    def guidance(self):
        current = self.book.series("guidance", self.instrument, 0)[0]
        if (self.cut - instant(current["available_at"]).date()).days > 120:
            raise Gap("stale")
        if not current.get("supersedes"):
            raise Gap("missing prior guidance")
        prior = self.book.records[current["supersedes"]]
        self.compatible(current, prior)
        old, new = (sum(x / 2 for x in r["value"]) for r in (prior, current))
        if old == 0:
            raise Gap("invalid ratio")
        self.add("fund_guidance", (new - old) / abs(old), [current, prior])

    def annual_pair(self, kind, age, basis):
        current, *past = self.book.series(kind, self.instrument, age)
        end = date.fromisoformat(current["period"])
        last_year = f"{end.year - 1:04d}{current['period'][4:]}"
        prior = next((r for r in past if r["period"] == last_year), None)
        if not prior or any(r.get("basis") != basis for r in (current, prior)):
            raise Gap("incomparable period")
        if any("sector" in r and r["sector"] != self.row.get("sector") for r in (current, prior)):
            raise Gap("sector")
        return current, prior

    def cash_flow(self):
        current, prior = self.annual_pair("cash_flow", 150, "quarter")
        if prior["value"] == 0:
            raise Gap("invalid ratio")
        delta = (current["value"] - prior["value"]) / abs(prior["value"])
        self.add("fund_cash_flow", delta, [current, prior])

    def risk(self):
        current, prior = self.annual_pair("risk", 450, "annual")
        new, old = (set(_tokens(r["value"])) for r in (current, prior))
        self.add("text_risk_change", len(new ^ old) / len(new | old), [current, prior],
                 method="token-jaccard-v1")

    def filings(self):
        for key, calculate in (("fund_surprise", self.surprise), ("fund_pe", self.pe),
                               ("fund_guidance", self.guidance), ("fund_cash_flow", self.cash_flow),
                               ("text_risk_change", self.risk)):
            try:
                calculate()
            except Gap as gap:
                self.missing([key], gap)

    def market(self):
        market_keys = [k for k in _FEATURES if k.startswith(("tech_", "lag"))]
        self.missing(market_keys, "sessions")
        try:
            benchmark = self.book.series("benchmark", self.row.get("benchmark", "benchmark"), 0)[0]
        except Gap as gap:
            self.missing(["tech_benchmark", "tech_relative"], gap)
            benchmark = None
        try:
            stock = self.book.series("prices", self.instrument, 0)[0]
            if not self.row.get("split") or self.row["split"] != stock.get("split"):
                raise Gap("split")
            if not _positive(self.row["price"]) or stock["value"][-1] != self.row["price"]:
                raise Gap("price")
        except Gap as gap:
            self.missing([k for k in market_keys if k != "tech_benchmark"], gap)
            stock = None
        features = technical(stock["value"] if stock else [], benchmark["value"] if benchmark else [])
        for key, value in features.items():
            inputs = [stock]
            if key == "tech_benchmark":
                inputs = [benchmark]
            elif key == "tech_relative":
                inputs.append(benchmark)
            self.add(key, value, inputs, "sign" if key == "tech_reversal" else "fraction")
        if stock is None:
            return
        try:
            membership = self.book.series("membership", self.instrument, 365)[0]
            sector = membership["value"]
            if self.row.get("sector", sector) != sector:
                raise Gap("sector")
            index = self.book.series("sector", sector, 0)[0]
            relative = technical(stock["value"], index["value"]).get("tech_relative")
            if relative is not None:
                self.add("tech_sector", relative, [stock, membership, index])
        except Gap as gap:
            self.missing(["tech_sector"], gap)

    def events(self):
        reports = []
        keys = ["text_sentiment", "text_conflict", "text_novelty"]
        for kind in ("news", "transcript"):
            try:
                releases = self.book.series(kind, self.instrument, 30)
                reports.extend(r for r in releases if (self.cut - date.fromisoformat(r["period"])).days <= 30)
            except Gap as gap:
                if str(gap) != "missing":
                    self.missing(keys, gap)
        if not reports:
            return
        reports.sort(key=lambda r: r["id"])
        unique = {}
        for r in reports:
            unique.setdefault(_tokens(r["value"]), r["id"])
        scores = {key: _tone(words) for words, key in unique.items()}
        self.add("text_sentiment", sum(scores.values()) / len(scores), reports, "score",
                 method="lexicon-v1", scores=scores)
        conflict = min(scores.values()) < 0 < max(scores.values())
        self.add("text_conflict", int(conflict), reports, "flag")
        self.add("text_novelty", len(unique) / len(reports), reports)


def enrich(data: dict, observations: list[dict]) -> dict:
    """Return a separate snapshot; absence never imputes a zero."""
    result = deepcopy(data)
    sources = {}
    books = {}
    for row in result["rows"]:
        if row["cut"] not in books:
            books[row["cut"]] = Book(observations, row["cut"], data["mode"])
        signals = _Signals(row, sources, books[row["cut"]])
        signals.macro()
        signals.filings()
        signals.market()
        signals.events()
    existing = {s["id"]: s for s in result["sources"] if "id" in s}
    for key in sorted(sources):
        r = sources[key]
        receipt = deepcopy(r) | {"sha256": r["digest"], "use": True, "retain": True}
        if key not in existing:
            result["sources"].append(receipt)
        elif existing[key] != receipt:
            raise ValueError("Conflicting forecast source ID.")
    return result
