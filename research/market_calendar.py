"""Bounded XNYS session calendar, independent of imported observations."""

from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo


class MarketError(ValueError):
    """The requested market evidence is not usable."""


_NY = ZoneInfo("America/New_York")
_DAY = timedelta(days=1)
# Year: full closures; 13:00 ET closes. Do not extrapolate future holidays.
_SCHEDULE = {
    2000: ("0117 0221 0421 0529 0704 0904 1123 1225", "0703 1124"),
    # September 11 attacks.
    2001: ("0101 0115 0219 0413 0528 0704 0903 0911 0912 0913 0914 1122 1225", "0703 1123 1224"),
    2002: ("0101 0121 0218 0329 0527 0704 0902 1128 1225", "0705 1129 1224"),
    2003: ("0101 0120 0217 0418 0526 0704 0901 1127 1225", "0703 1128 1224 1226"),
    # June 11, 2004 and January 2, 2007: national days of mourning.
    2004: ("0101 0119 0216 0409 0531 0611 0705 0906 1125 1224", "1126"),
    2005: ("0117 0221 0325 0530 0704 0905 1124 1226", "1125"),
    2006: ("0102 0116 0220 0414 0529 0704 0904 1123 1225", "0703 1124"),
    2007: ("0101 0102 0115 0219 0406 0528 0704 0903 1122 1225", "0703 1123 1224"),
    2008: ("0101 0121 0218 0321 0526 0704 0901 1127 1225", "0703 1128 1224"),
    2009: ("0101 0119 0216 0410 0525 0703 0907 1126 1225", "1127 1224"),
    2010: ("0101 0118 0215 0402 0531 0705 0906 1125 1224", "1126"),
    2011: ("0117 0221 0422 0530 0704 0905 1124 1226", "1125"),
    # Hurricane Sandy, October 29 and 30.
    2012: ("0102 0116 0220 0406 0528 0704 0903 1029 1030 1122 1225", "0703 1123 1224"),
    2013: ("0101 0121 0218 0329 0527 0704 0902 1128 1225", "0703 1129 1224"),
    2014: ("0101 0120 0217 0418 0526 0704 0901 1127 1225", "0703 1128 1224"),
    2015: ("0101 0119 0216 0403 0525 0703 0907 1126 1225", "1127 1224"),
    2016: ("0101 0118 0215 0325 0530 0704 0905 1124 1226", "1125"),
    2017: ("0102 0116 0220 0414 0529 0704 0904 1123 1225", "0703 1124"),
    2018: ("0101 0115 0219 0330 0528 0704 0903 1122 1205 1225", "0703 1123 1224"),
    2019: ("0101 0121 0218 0419 0527 0704 0902 1128 1225", "0703 1129 1224"),
    2020: ("0101 0120 0217 0410 0525 0703 0907 1126 1225", "1127 1224"),
    2021: ("0101 0118 0215 0402 0531 0705 0906 1125 1224", "1126"),
    2022: ("0117 0221 0415 0530 0620 0704 0905 1124 1226", "1125"),
    2023: ("0102 0116 0220 0407 0529 0619 0704 0904 1123 1225", "0703 1124"),
    2024: ("0101 0115 0219 0329 0527 0619 0704 0902 1128 1225", "0703 1129 1224"),
    2025: ("0101 0109 0120 0217 0418 0526 0619 0704 0901 1127 1225", "0703 1128 1224"),
    2026: ("0101 0119 0216 0403 0525 0619 0703 0907 1126 1225", "1127 1224"),
    # NYSE 2027 cash equities schedule; Christmas and Juneteenth observed Friday.
    2027: ("0101 0118 0215 0326 0531 0618 0705 0906 1125 1224", "1126"),
    # NYSE cash equities: New Year's Day falls on Saturday, no weekday closure.
    2028: ("0117 0221 0414 0529 0619 0704 0904 1123 1225", "0703 1124"),
}


def day(text: str) -> date:
    try:
        parsed = date.fromisoformat(text)
    except (TypeError, ValueError):
        raise MarketError("Invalid session date") from None
    if parsed.isoformat() != text or parsed.year not in _SCHEDULE:
        raise MarketError("Expected YYYY-MM-DD within calendar coverage")
    return parsed


@lru_cache(maxsize=6000)
def close(session: date) -> datetime | None:
    if session.year not in _SCHEDULE:
        raise MarketError("Outside calendar coverage")
    holidays, short = _SCHEDULE[session.year]
    mmdd = f"{session.month:02}{session.day:02}"
    if session.weekday() >= 5 or mmdd in holidays.split():
        return None
    wall_time = time(13 if mmdd in short.split() else 16)
    return datetime.combine(session, wall_time, _NY).astimezone(UTC)


def latest(cutoff: datetime) -> date:
    current = cutoff.date()
    while True:
        end = close(current)
        if end and end <= cutoff:
            return current
        current -= _DAY


def sessions(first: date, last: date) -> dict[str, datetime]:
    result = {}
    while first <= last:
        if end := close(first):
            result[first.isoformat()] = end
        first += _DAY
    if not result:
        raise MarketError("No sessions in requested range")
    return result
