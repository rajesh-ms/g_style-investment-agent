"""Synthetic as-traded bars for an offline rehearsal, never a performance record."""

from datetime import date, timedelta
from math import sin

from ..journal import utc
from ..market_calendar import sessions
from ..studies import fingerprint


def policy(count=12, months=16):
    if months < 12:
        raise ValueError("Use at least twelve decision months.")
    year, month = divmod(months, 12)
    calendar = sessions(date(2022, 1, 1), date(2022 + year, month + 1, 1) - timedelta(days=1))
    cuts = list({s[:7]: s for s in calendar}.values())
    return dict(cuts=cuts, validation=cuts[3], development=cuts[6], locked=cuts[9],
                size=count, top=max(1, count // 10))


def dataset(count=12, months=16):
    if not 1 <= count <= 1000 or not 1 <= months <= 70:
        raise ValueError("Choose 1–1000 fictional issuers and 1–70 months.")
    year, month = divmod(months + 1, 12)
    start = date(2020, 12, 1)
    stop = date(2022 + year, month + 1, 8)
    days = sessions(start, stop)
    listings, bars = [], []
    for i, (session, close) in enumerate(days.items()):
        stamp = utc(close + timedelta(minutes=1))
        for j in range(count + 1):
            key = "INDEX" if not j else f"DEMO-{j:04}"
            base = dict(id=key, session=session, revision=1, available_at=stamp, retrieved_at=stamp)
            if i == 0 and j:
                listing = dict(base, issuer=f"ISSUER-{j}", symbol=key, listed=True, common=True,
                               us_exchange=True, sector=f"Group {j % 4}", market_cap=1e9 * j)
                listings.append(dict(listing, digest=fingerprint(listing)))
            value = 40 + 2 * (j % 23) + .008 * i + 7 * sin(i / 62 + j) + 2 * sin(i / 17 + j / 2)
            bar = dict(base, open=round(value, 2), close=round(value + .15 * sin(i + j), 2),
                       volume=10_000_000 + 500 * j)
            bars.append(dict(bar, digest=fingerprint(bar)))
    return dict(version=1, mode="fictional", name="Fictional monthly rehearsal", reviewed=True,
                use=True, retain=True, inactive_covered=True, source="fiction", locator="demo/monthly",
                release="1", listings=listings, bars=bars)
