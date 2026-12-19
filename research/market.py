"""Reviewed local daily prices. No provider access or writable desk routes."""

import argparse
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

from .market_calendar import MarketError, day, latest, sessions
from .market_review import instant, manifest_data, reviewed_rows


_reviews = ContextVar("market_reviews", default=None)


@contextmanager
def read_operation():
    """Share verified feeds through nested study callbacks, never across requests."""
    if _reviews.get() is not None:
        yield
        return
    token = _reviews.set({})
    try:
        yield
    finally:
        _reviews.reset(token)


def _directory(root, feed_id):
    if not isinstance(feed_id, str) or not re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", feed_id):
        raise MarketError("Invalid feed ID")
    folder = root / "market" / feed_id
    if (folder.is_reserved() or folder.parent.is_symlink() or folder.parent.is_junction()
            or folder.is_symlink() or folder.is_junction()):
        raise MarketError("Invalid archive path")
    return folder


def _read(path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise MarketError("Missing or aliased market evidence")
        return path.read_bytes()
    except OSError:
        raise MarketError("Market evidence unavailable") from None


def _checked(path, digest):
    payload = _read(path)
    if not payload or sha256(payload).hexdigest() != digest:
        raise MarketError("Missing or changed market source bytes")
    return payload


def import_feed(manifest: Path, root: Path) -> str:
    raw = _read(manifest)
    review = manifest_data(raw)
    folder = _directory(root, review["feed_id"])
    source = _checked(manifest.parent / review["source"]["path"], review["source"]["sha256"])
    bars = _checked(manifest.parent / review["bars"]["path"], review["bars"]["sha256"])
    reviewed_rows(review, bars)
    folder.parent.mkdir(parents=True, exist_ok=True)
    digest = sha256(raw).hexdigest()
    # Publish the entire review at once; a competing import can only win once.
    with TemporaryDirectory(dir=folder.parent, prefix=".import-") as temp:
        stage = Path(temp) / "feed"
        stage.mkdir()
        (stage / "source.bin").write_bytes(source)
        (stage / "bars.json").write_bytes(bars)
        (stage / "manifest.sha256").write_bytes(digest.encode())
        (stage / "manifest.json").write_bytes(raw)
        # Windows readers can briefly lock a freshly staged directory.
        for delay in (0.025, 0.075, 0.2, None):
            try:
                stage.rename(folder)
                break
            except OSError as exc:
                if folder.exists():
                    previous, _, _ = _load(root, review["feed_id"])
                    if previous != digest:
                        raise MarketError("Existing feed differs; use a new feed ID") from None
                    break
                if delay is None or getattr(exc, "winerror", None) not in (5, 32):
                    raise
                sleep(delay)
    return review["feed_id"]


def _load(root, feed_id):
    folder = _directory(root, feed_id)
    digest = _read(folder / "manifest.sha256").decode("ascii", errors="replace")
    raw = _checked(folder / "manifest.json", digest)
    review = manifest_data(raw)
    if review["feed_id"] != feed_id:
        raise MarketError("Wrong market feed")
    _checked(folder / "source.bin", review["source"]["sha256"])
    rows = reviewed_rows(review, _checked(folder / "bars.json", review["bars"]["sha256"]))
    by_symbol = {symbol: [] for symbol in review["symbols"]}
    for row in rows:
        by_symbol[row["symbol"]].append(row)
    return digest, review, by_symbol


def _feed(root, feed_id):
    reviews = _reviews.get()
    if reviews is None or not isinstance(feed_id, str):
        return _load(root, feed_id)
    key = root, feed_id
    if key not in reviews:
        try:
            reviews[key] = _load(root, feed_id)
        except MarketError as exc:
            # Deadline checks must not retry a damaged archive as missing prices.
            reviews[key] = str(exc)
            raise
    result = reviews[key]
    if isinstance(result, str):
        raise MarketError(result)
    return result


def _history(root: Path, feed_id: str, symbol: str) -> dict:
    digest, review, rows = _feed(root, feed_id)
    if symbol not in review["symbols"]:
        raise MarketError("Unknown symbol")
    return {
        **{k: review[k] for k in ("feed_id", "currency", "basis", "mode", "provider",
                                  "calendar", "availability_evidence")},
        "license": review["license"].copy(),
        "symbol": symbol, "manifest_sha256": digest,
        "source_sha256": review["source"]["sha256"], "bars_sha256": review["bars"]["sha256"],
        "bars": rows[symbol],
        "actions": [a.copy() for a in review["actions"] if a["symbol"] == symbol],
    }


def inspect(root: Path, feed_id: str, symbol: str) -> dict:
    history = _history(root, feed_id, symbol)
    return {**history, "bars": [row.copy() for row in history["bars"]]}


def pin(root: Path, feed_id: str, symbol: str, decision_at: str, *,
        start: str | None = None, end: str | None = None) -> dict:
    review = _history(root, feed_id, symbol)
    if review["mode"] != "as_of":
        raise MarketError("Historical reconstruction cannot establish availability")
    cutoff = instant(decision_at)
    expiry = review["license"]["expires_at"]
    if expiry is not None and instant(expiry) <= cutoff:
        raise MarketError("Market license expired at decision time")
    completed = latest(cutoff)
    first = day(start) if start is not None else day(review["bars"][0]["session"])
    last = day(end) if end is not None else completed
    if last > cutoff.date():
        raise MarketError("Future end date")
    expected = sessions(first, last)
    # Reviewed revisions are ordered oldest first, so the last eligible one wins.
    rows = {row["session"]: row for row in review["bars"] if row["session"] in expected
            and instant(row["available_at"]) <= cutoff}
    if rows.keys() != expected.keys():
        raise MarketError("Missing, stale or unpublished daily session")
    actions = [a for a in review["actions"] if a["session"] in expected]
    if any(instant(a["available_at"]) > cutoff for a in actions):
        raise MarketError("Unpublished corporate action in price window")
    return {**review, "bars": [row.copy() for row in rows.values()], "actions": actions,
            "decision_at": decision_at, "start": start, "end": end, "sessions": list(expected)}


def verify(root: Path, snapshot: dict) -> None:
    try:
        selected = pin(root, snapshot["feed_id"], snapshot["symbol"], snapshot["decision_at"],
                       start=snapshot["start"], end=snapshot["end"])
        # Python equality alone considers true, 1 and 1.0 interchangeable.
        matches = json.dumps(selected, sort_keys=True) == json.dumps(snapshot, sort_keys=True)
    except (KeyError, TypeError, RecursionError):
        raise MarketError("Invalid market snapshot") from None
    if not matches:
        raise MarketError("Snapshot differs from archived evidence")


def catalog(root: Path) -> list[dict]:
    result = []
    for folder in sorted((root / "market").glob("*")):
        if folder.name.startswith(".import-"):
            continue
        _, review, _ = _feed(root, folder.name)
        if review["mode"] != "as_of":
            continue
        result.append({"feed_id": review["feed_id"], "symbols": review["symbols"].copy(),
                       "label": review["label"], "first_session": review["first_session"],
                       "last_session": review["last_session"]})
    return result


def install(router, root):
    from fastapi import HTTPException

    @router.get("/market/catalog")
    def feeds():
        try:
            return {"feeds": catalog(root)}
        except (MarketError, OSError):
            raise HTTPException(409, "Market catalog could not be verified.") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("import")
    load.add_argument("manifest", type=Path)
    show = commands.add_parser("inspect")
    show.add_argument("feed_id")
    show.add_argument("symbol")
    for command in (load, show):
        command.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "import":
            print(import_feed(args.manifest, args.archive))
        else:
            print(json.dumps(inspect(args.archive, args.feed_id, args.symbol)))
    except MarketError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
