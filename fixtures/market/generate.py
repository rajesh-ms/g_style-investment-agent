"""Regenerate only the fictional export. Keep hashed JSON independent of Git EOLs."""

import json
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path


def generate():
    folder = Path(__file__).parent
    symbols = ["EXAMPLE-02", "EXAMPLE-03", "EXAMPLE-04", "EXAMPLE-INDEX"]
    closed = {"2025-01-09", "2025-01-20", "2025-02-17", "2025-04-18"}
    may = {1: (99, 800), 2: (100, 850), 5: (102, 900), 6: (110, 1000),
           7: (108, 1200), 8: (112, 1300), 9: (115, 1250)}
    rows = []
    for i, symbol in enumerate(symbols):
        previous = [90, 50, 75, 200][i]
        for n in range(128):
            day = date(2025, 1, 2) + timedelta(days=n)
            session = day.isoformat()
            if day.weekday() >= 5 or session in closed:
                continue
            close = [90 + n // 14, 50 + n % 7, 75 - n % 4, 200 + n // 10][i]
            volume = 700 + 100 * i + n
            if i == 0 and day.month == 5:
                close, volume = may[day.day]
            rows.append(dict(
                feed_id="example-eod", symbol=symbol, currency="USD", basis="as_traded",
                session=session, available_at=session + "T22:00:00Z", revision=1,
                open=str(previous), high=str(max(previous, close) + 1),
                low=str(min(previous, close) - 1), close=str(close), volume=volume,
            ))
            previous = close

    raw = json.dumps(rows, separators=(",", ":")).encode()
    (folder / "bars.json").write_bytes(raw)
    export = {"path": "bars.json", "sha256": sha256(raw).hexdigest()}
    manifest = dict(
        version=1, feed_id="example-eod", label="Fictional daily prices",
        provider="Example Exchange", mode="as_of",
        availability_evidence="Fictional publication log at 22:00 UTC each session",
        license=dict(terms="Fictional research fixture", use=True, retain=True,
                     cost="0", expires_at=None),
        calendar="XNYS", currency="USD", basis="as_traded", first_session="2025-01-02",
        last_session="2025-05-09", symbols=symbols, bars=export, source=export, actions=[],
    )
    (folder / "manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode())


if __name__ == "__main__":
    generate()
