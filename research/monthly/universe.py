"""Receipt-bounded monthly decisions and separately observed gross outcomes."""

from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from itertools import pairwise
from math import isfinite, prod
from statistics import median, stdev
from zoneinfo import ZoneInfo

from ..journal import utc
from ..market_calendar import close, day, sessions
from ..market_review import instant
from ..studies import fingerprint


_instant = lru_cache(maxsize=16384)(instant)
_fields = {"id", "session", "revision", "available_at", "retrieved_at", "supersedes", "digest"}
_listing = _fields | {"issuer", "symbol", "sector", "listed", "common", "us_exchange", "market_cap"}
_bar = _fields | {"open", "close", "volume", "auction_volume", "halted", "split", "dividend",
                  "terminal", "recovery"}
_ny = ZoneInfo("America/New_York")


def _month(d: date, offset: int) -> date:
    years, month = divmod(d.month - 1 + offset, 12)
    return date(d.year + years, month + 1, 1)


def session_cutoff(d):
    return datetime.combine(d, time(18), _ny).astimezone(UTC)


def _month_end(cut):
    d = day(cut)
    if cut != next(reversed(sessions(d.replace(day=1), _month(d, 1) - timedelta(days=1)))):
        raise ValueError("Expected the final session of the month")
    return d


def window(cut: str) -> dict:
    d = _month_end(cut)
    first, after = _month(d, 1), _month(d, 2)
    days = list(sessions(first, after + timedelta(days=6)))
    end = next(s for s in days if s >= after.isoformat())
    return dict(cut=cut, cutoff=utc(session_cutoff(d)), first=days[0], end=end, days=days[:days.index(end) + 1])


def _text(value):
    return isinstance(value, str) and value.strip() == value and bool(value)


def _number(value, positive=False):
    return type(value) in (float, int) and 0 <= value < float("inf") and (not positive or value > 0)


@lru_cache(maxsize=4096)
def _times(session):
    d = day(session)
    if not (end := close(d)):
        raise ValueError("Observation outside exchange sessions")
    return datetime.combine(d, time(9, 30), _ny), end


def _validate(row, listing):
    if (not isinstance(row, dict) or not _text(row.get("id")) or not _text(row.get("session"))
            or type(row.get("revision")) is not int or row["revision"] < 1
            or not row.keys() <= (_listing if listing else _bar)
            or not _text(row.get("available_at")) or not _text(row.get("retrieved_at"))
            or row.get("digest") != fingerprint({k: v for k, v in row.items() if k != "digest"})):
        raise ValueError("Invalid observation or digest")
    opening, closing = _times(row["session"])
    published = _instant(row["available_at"])
    if published > _instant(row["retrieved_at"]):
        raise ValueError("Retrieval precedes publication")
    if listing:
        if (row["id"] == "INDEX" or not all(_text(row.get(k)) for k in ("issuer", "symbol", "sector"))
                or not all(type(row.get(k)) is bool for k in ("listed", "common", "us_exchange"))
                or row.get("market_cap") is not None and not _number(row["market_cap"], True)):
            raise ValueError("Invalid listing")
        return
    terminal = row.get("terminal")
    halted = row.get("halted", False)
    if (type(halted) is not bool or terminal not in (None, "delist", "merger", "bankruptcy")
            or row.get("recovery") is not None and (not terminal or not _number(row["recovery"]))
            or not _number(row.get("split", 1), True) or not _number(row.get("dividend", 0))
            or row.get("auction_volume") is not None and not _number(row["auction_volume"])):
        raise ValueError("Invalid market action")
    if row["id"] == "INDEX" and (terminal or row.get("split", 1) != 1 or row.get("dividend")):
        raise ValueError("Expected total-return index levels without stock actions")
    if published < (closing if row.get("close") is not None else opening):
        raise ValueError("Premature bar")
    for field in ("open", "close", "volume"):
        if row.get(field) is None and (terminal or halted or field == "volume" and row["id"] == "INDEX"):
            continue
        if not _number(row.get(field), field != "volume"):
            raise ValueError(f"Invalid {field}")
    if (row.get("volume") is not None and row.get("auction_volume") is not None
            and row["auction_volume"] > row["volume"]):
        raise ValueError("Opening auction volume exceeds total session volume")


def _exclude(links, anchor):
    current = links[-1]
    for field in ("listed", "common", "us_exchange"):
        if not current[field]:
            return "not_" + field
    if links[0]["session"] > anchor or not all(r["listed"] for r in links):
        return "incomplete_history"
    if any(r["issuer"] != current["issuer"] for r in links):
        return "issuer_change"


def _features(listing, rows, boundary, liquidity):
    factors = [b.get("split", 1) * (b["close"] + b.get("dividend", 0)) / a["close"]
               for a, b in pairwise(rows)]
    return dict(id=listing["id"], issuer=listing["issuer"], symbol=listing["symbol"],
                sector=listing["sector"], market_cap=listing.get("market_cap"),
                price=rows[-1]["close"],
                momentum=prod(factors[:boundary]) - 1, recent=prod(factors[boundary:]) - 1,
                volatility=stdev(factors[-60:]), liquidity=liquidity)


def _evidence(rows):
    return dict(available_at=utc(max(_instant(r["retrieved_at"]) for r in rows)),
                inputs=fingerprint([r["digest"] for r in rows]))


def _priced(row):
    return row and not row.get("terminal") and not row.get("halted")


def _liquidity(rows):
    if not all(map(_priced, rows)):
        return None
    value = median(r["close"] * r["volume"] for r in rows)
    if not isfinite(value):
        raise ValueError("Nonfinite liquidity")
    return value


def _gross(rows):
    entry, last = rows[0], rows[-1]
    if not _priced(entry) or not all(rows):
        return None
    price = last.get("recovery") if last.get("terminal") else last.get("open")
    if price is None or last.get("halted") and not last.get("terminal"):
        return None
    units, cash = 1., 0.
    for row in rows[1:]:
        units *= row.get("split", 1)
        cash += units * row.get("dividend", 0)
    return (cash + units * price) / entry["open"] - 1


class Market:
    def __init__(self, data: dict):
        if (not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1
                or data.get("mode") not in ("as_of", "fictional", "reconstruction")
                or not all(data.get(k) is True for k in ("reviewed", "use", "retain"))
                or type(data.get("inactive_covered")) is not bool
                or not all(_text(data.get(k)) for k in ("name", "source", "locator", "release"))
                or not all(isinstance(data.get(k), list) for k in ("listings", "bars"))):
            raise ValueError("Expected reviewed version 1 data with use and retention rights")
        self._previous = {}
        self._covered = data["inactive_covered"]
        self._mode = data["mode"]
        self._listings = self._index(data["listings"], "id", "session")
        self._bars = self._index(data["bars"], "session", "id")

    def _index(self, rows, group, key):
        index = {}
        revisions = []
        for row in rows:
            _validate(row, group == "id")
            if row["revision"] == 1:
                bucket = index.setdefault(row[group], {})
                if row[key] in bucket or row.get("supersedes") is not None:
                    raise ValueError("Duplicate or linked original")
                bucket[row[key]] = row.copy()
            else:
                revisions.append(row)
        for row in sorted(revisions, key=lambda r: r["revision"]):
            bucket = index.get(row[group], {})
            prior = bucket.get(row[key])
            if (not prior or row.get("supersedes") != prior["digest"]
                    or row["revision"] != prior["revision"] + 1
                    or _instant(row["available_at"]) < _instant(prior["available_at"])
                    or _instant(row["retrieved_at"]) < _instant(prior["retrieved_at"])):
                raise ValueError("Broken revision chain")
            self._previous[row["digest"]] = prior
            bucket[row[key]] = row.copy()
        return index

    def _visible(self, row, cutoff):
        while row and cutoff and _instant(row["retrieved_at"]) > cutoff:
            if (self._mode == "reconstruction" and row["revision"] == 1
                    and _instant(row["available_at"]) <= cutoff):
                return row
            row = self._previous.get(row["digest"])
        return row

    def _session_bars(self, session, cutoff):
        return {key: row.copy() for key, latest in self._bars.get(session, {}).items()
                if (row := self._visible(latest, cutoff))}

    def bars(self, first: str, end: str, through: str | None = None) -> dict:
        cutoff = None if through is None else _instant(through)
        return {s: self._session_bars(s, cutoff) for s in sessions(day(first), day(end))}

    def execution_bars(self, snapshot: dict) -> dict:
        return {s: self._session_bars(s, session_cutoff(day(s))) for s in snapshot["days"]}

    def _links(self, cut, cutoff, anchor):
        for key, changes in sorted(self._listings.items()):
            links = []
            for s, change in sorted(changes.items()):
                if s <= cut and (link := self._visible(change, cutoff)):
                    if s <= anchor:
                        links.clear()
                    links.append(link)
            if links:
                yield key, links

    def _history(self, key, dates, cutoff):
        return [self._visible(self._bars.get(s, {}).get(key), cutoff) for s in dates]

    def liquidity(self, cut: str) -> dict[str, float]:
        d = _month_end(cut)
        cutoff = session_cutoff(d)
        dates = []
        while len(dates) < 60:
            if close(d):
                dates.append(d.isoformat())
            d -= timedelta(days=1)
        result = {}
        for key, _ in self._links(cut, cutoff, cut):
            rows = self._history(key, dates, cutoff)
            if (value := _liquidity(rows)) is not None:
                result[key] = value
        return result

    def snapshot(self, cut: str, size: int = 500) -> dict:
        if type(size) is not int or not 1 <= size <= 500:
            raise ValueError("Expected roster size from 1 to 500")
        result = window(cut)
        d = day(cut)
        cutoff = _instant(result["cutoff"])
        start = _month(d, -11)
        anchor = next(reversed(sessions(_month(d, -12), start - timedelta(days=1))))
        dates = [anchor, *sessions(start, d)]
        boundary = len(dates) - len(sessions(_month(d, 0), d)) - 1
        index = [self._visible(self._bars.get(s, {}).get("INDEX"), cutoff) for s in (anchor, cut)]
        result["index_close"] = index[1]["close"] if _priced(index[1]) else None
        regime = None
        if all(map(_priced, index)):
            regime = "positive" if index[1]["close"] > index[0]["close"] else "nonpositive"
            result["index_evidence"] = _evidence(index)
        eligible, excluded, liquidity = [], [], {}
        for key, links in self._links(cut, cutoff, anchor):
            reason = _exclude(links, anchor)
            rows = self._history(key, dates[-60:] if reason else dates, cutoff)
            value = _liquidity(rows[-60:])
            if value is not None:
                liquidity[key] = value
            if not reason:
                if value is None or not all(map(_priced, rows[:-60])):
                    reason = "incomplete_history"
                elif rows[-1]["close"] < 5:
                    reason = "below_price"
            evidence = _evidence(links + [r for r in rows if r])
            if reason:
                excluded.append(dict(id=key, reason=reason, **evidence))
            else:
                eligible.append(_features(links[-1], rows, boundary, value) | evidence)
        members, issuers = [], set()
        for row in sorted(eligible, key=lambda r: (-r["liquidity"], r["id"])):
            if row["issuer"] in issuers or len(members) == size:
                reason = "other_class" if row["issuer"] in issuers else "outside_limit"
                excluded.append(row | dict(reason=reason))
            else:
                members.append(row)
            issuers.add(row["issuer"])
        result.update(members=members, excluded=excluded, liquidity_by_id=liquidity,
                      complete=self._covered and len(members) == size,
                      counts=dict(members=len(members), excluded=len(excluded)),
                      inactive_covered=self._covered, regime=regime, mode=self._mode, size=size)
        result["digest"] = fingerprint(result)
        return result

    def outcome(self, snapshot: dict, through: str | None = None, *, captured=None, correction=False) -> dict:
        cutoff = None if through is None else _instant(through)
        receipts = []

        def mark(s, key):
            # Only a revision of a witnessed observation can correct a paper outcome.
            if captured is not None and (not correction or key not in captured[s]):
                row = captured[s].get(key)
            else:
                row = self._visible(self._bars.get(s, {}).get(key), cutoff)
            if row:
                receipts.append(_instant(row["retrieved_at"]))
            return row

        days = snapshot["days"]
        returns, missing = {}, []
        for member in snapshot["members"]:
            key = member["id"]
            rows = []
            for s in days:
                row = mark(s, key)
                rows.append(row)
                if row and row.get("terminal"):
                    break
            value = _gross(rows)
            if value is None:
                missing.append(key)
            else:
                returns[key] = value
        first, last = mark(days[0], "INDEX"), mark(days[-1], "INDEX")
        index_return = last["open"] / first["open"] - 1 if _priced(first) and _priced(last) else None
        if not all(map(isfinite, returns.values())) or index_return is not None and not isfinite(index_return):
            raise ValueError("Nonfinite outcome")
        return dict(returns=returns, missing=missing, complete=snapshot["complete"] and not missing,
                    available_at=utc(max(receipts)) if receipts else None, index_return=index_return)
