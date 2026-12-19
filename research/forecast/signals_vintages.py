"""Cutoff-first selection of local, reviewed observation chains."""

import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime
from hashlib import sha256

from ..market_calendar import MarketError, sessions


class Gap(ValueError):
    """A fixed reason safe to put on the feature row."""


def number(value):
    return type(value) in (int, float) and -1e308 <= value <= 1e308


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", value
    ):
        raise Gap("timestamp")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise Gap("timestamp") from None


def day(value):
    try:
        parsed = date.fromisoformat(value)
    except (ValueError, TypeError):
        raise Gap("period") from None
    if parsed.isoformat() != value:
        raise Gap("period")
    return parsed


def _window(r):
    values, days = r.get("value"), r.get("sessions")
    if r.get("basis") != "adjusted":
        raise Gap("split")
    if not isinstance(days, list) or not days or not isinstance(values, list) or len(values) != len(days):
        raise Gap("sessions")
    try:
        calendar = sessions(day(days[0]), day(r["period"]))
    except MarketError:
        raise Gap("sessions") from None
    if list(calendar) != days or days[-1] != r["period"]:
        raise Gap("sessions")
    if instant(r["available_at"]) < calendar[days[-1]]:
        raise Gap("timestamp")
    if any(v is not None and (not number(v) or v <= 0) for v in values):
        raise Gap("value")


def _validate(record, cutoff):
    if (record.get("rights") != "use-retain" or record.get("use", True) is not True
            or record.get("retain", True) is not True):
        raise Gap("rights")
    if record.get("expires_at") is not None and instant(record["expires_at"]) <= max(cutoff, datetime.now(UTC)):
        raise Gap("rights")
    for key in ("id", "source", "locator", "version", "instrument", "kind"):
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise Gap("metadata")
    payload = {k: v for k, v in record.items() if k != "digest"}
    try:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        raise Gap("value") from None
    if record.get("digest") != sha256(encoded.encode()).hexdigest():
        raise Gap("digest")
    if type(record.get("revision")) is not int:
        raise Gap("revision")
    kind = record["kind"]
    unit = {
        "eps": "USD/share", "eps_ttm": "USD/share", "consensus": "USD/share",
        "guidance": "USD/share", "cash_flow": "USD", "prices": "USD",
        "membership": "sector", "sector": "index", "benchmark": "index",
        "news": "text", "transcript": "text", "risk": "text",
    }.get(kind, "fraction")
    if record.get("unit") != unit:
        raise Gap("unit")
    value = record.get("value")
    if kind in ("prices", "benchmark", "sector"):
        _window(record)
    elif kind in ("news", "transcript", "risk"):
        if kind != "risk" and (not isinstance(record.get("event"), str) or not record["event"].strip()):
            raise Gap("metadata")
        if not isinstance(value, str) or not re.search("[A-Za-z]", value):
            raise Gap("value")
    elif kind == "membership":
        if not isinstance(value, str) or not value.strip():
            raise Gap("sector")
    elif kind == "guidance":
        if not (isinstance(value, list) and len(value) == 2 and all(map(number, value))
                and value[0] <= value[1]):
            raise Gap("value")
    elif not number(value):
        raise Gap("value")


def _published(r, cutoff, mode):
    stamp = r.get("available_at")
    if (mode == "reconstruction" and r.get("kind") in ("cash_flow", "eps_ttm", "risk")
            and isinstance(stamp, str) and len(stamp) == 10):
        published = day(stamp)
        if published >= cutoff.date():
            return None
        if instant(r.get("retrieved_at")).date() < published:
            raise Gap("timestamp")
        return published
    published = instant(stamp)
    if published > cutoff:
        return None
    if instant(r.get("retrieved_at")) < published:
        raise Gap("timestamp")
    return published.date()


def _later(current, prior):
    if len(current) == 10 or len(prior) == 10:
        return current[:10] > prior[:10]
    return instant(current) > instant(prior)


class Book:
    def __init__(self, observations, cut, mode):
        self.cut = day(cut)
        cutoff = instant(cut + "T22:00:00Z")
        self.groups = defaultdict(lambda: defaultdict(dict))
        self.errors = {}
        self.refused_events = defaultdict(set)
        self.records = {}
        for r in observations:
            key = r.get("kind"), r.get("instrument")
            try:
                published = _published(r, cutoff, mode)
                if published is None or instant(r.get("retrieved_at")) > cutoff:
                    continue
                if day(r.get("period")) > published and key[0] not in ("consensus", "guidance"):
                    raise Gap("period")
                _validate(r, cutoff)
                if r["id"] in self.records and r != self.records[r["id"]]:
                    raise ValueError("Conflicting forecast source ID.")
                self.records[r["id"]] = r
                group = (r["period"], r["event"] if key[0] in ("news", "transcript") else "")
                self.groups[key][group][r["id"]] = r
            except Gap as exc:
                self.errors[key] = min(self.errors.get(key, str(exc)), str(exc))
                if key[0] in ("news", "transcript") and isinstance(r.get("event"), str):
                    self.refused_events[key].add(r["event"])

    def history(self, r):
        yield r
        while r.get("supersedes"):
            r = self.records[r["supersedes"]]
            yield r

    def series(self, kind, instrument, max_age):
        key = kind, instrument
        if key in self.errors and kind not in ("news", "transcript"):
            raise Gap(self.errors[key])
        groups = self.groups.get(key, {})
        releases = []
        for period in sorted(groups, reverse=True):
            if period[1] in self.refused_events.get(key, ()):
                continue
            chain = sorted(groups[period].values(), key=lambda r: r["revision"])
            prior = None
            for i, r in enumerate(chain, 1):
                if r["revision"] != i or r.get("supersedes") != (prior and prior["id"]):
                    raise Gap("revision")
                if prior and not _later(r["available_at"], prior["available_at"]):
                    raise Gap("revision")
                prior = r
            releases.append(chain[-1])
        if not releases:
            raise Gap(self.errors.get(key, "missing"))
        if (self.cut - day(releases[0]["period"])).days > max_age:
            raise Gap("stale")
        return releases
