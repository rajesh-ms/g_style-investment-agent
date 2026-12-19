"""Date selection independent of any issuer's available observations."""

from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from ..journal import utc
from ..market_calendar import close, day


def _session(d: date, step: int) -> date:
    while not close(d):
        d += timedelta(days=step)
    return d


def signal(year: int, month: int) -> str:
    if month not in (3, 6, 9, 12):
        raise ValueError("Use a quarter-end month.")
    return _session(date(year, month, 18), -1).isoformat()


@lru_cache(maxsize=128)
def _window(cut: str) -> tuple[str, str, str, str]:
    d = day(cut)
    if cut != signal(d.year, d.month):
        raise ValueError("Not the scheduled forecast session.")
    after = date(d.year + (d.month >= 9), (d.month + 3) % 12 + 1, 1)
    one = timedelta(days=1)
    end = _session(after - one, -1)
    opening = datetime.combine(_session(d + one, 1), time(9, 30), ZoneInfo("America/New_York"))
    deadline = _session(_session(end + one, 1) + one, 1)
    return (end.isoformat(), utc(datetime.combine(d, time(22), UTC)), utc(opening),
            utc(datetime.combine(deadline, time(22), UTC)))


def window(cut: str) -> dict:
    return dict(zip(("end", "cutoff", "next_open", "deadline"), _window(cut), strict=True))
