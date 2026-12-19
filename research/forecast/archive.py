"""Immutable lab datasets, isolated from the verified market catalog."""

import json
import re
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..journal import IntegrityError, canonical
from ..market_calendar import close, day
from ..market_review import instant
from .dates import window
from .evidence import Receipts, check_member, check_signal_reason, check_signals, require as _require
from .evidence import check_source as check_source  # Public settlement gate


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Ambiguous JSON fields.")
    return result


def decode(raw: bytes, *, parse_float=float):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_float=parse_float)


def validate(data: dict):
    """As-of input is a reviewed feature export, never a promoted reconstruction."""
    try:
        _require(data["version"] == 1 and type(data["version"]) is int and data["name"].strip())
        _require(data["mode"] in {"fictional", "reconstruction", "as_of"})
        _require(isinstance(data["sources"], list) and data["sources"])
        _require(isinstance(data["rows"], list) and data["rows"] and isinstance(data["outcomes"], list))
        verified = data["mode"] == "as_of"
        receipts = None
        if verified:
            _require(data["basis"] == "as_traded" and data["reviewed"] is True)
            receipts = Receipts(data["sources"])
        keys = {}
        instrument_dates = set()
        for r in data["rows"]:
            key = r["symbol"], r["cut"], r["end"]
            _require(re.fullmatch("[A-Z0-9][A-Z0-9.-]{0,47}", r["symbol"]) and key not in keys)
            dates = window(r["cut"])
            _require(r["end"] == dates["end"])
            instrument = r.get("instrument", r["symbol"])
            _require(isinstance(instrument, str) and instrument and instrument == instrument.strip())
            sample = instrument, r["cut"]
            _require(sample not in instrument_dates)
            instrument_dates.add(sample)
            keys[key] = instrument
            _require(isinstance(r["evidence"], list) and isinstance(r["features"], dict))
            _require(data["mode"] == "fictional" or r.get("rubric") is None)
            check_signal_reason(data, r)
            _require(not {"y", "actual", "outcome"}.intersection(r.keys() | r["features"].keys()))
            _require(all(v is None or type(v) in (float, int) for v in r["features"].values()))
            _require((r["reason"] and r["price"] is None) or
                     (type(r["price"]) in (float, int) and r["price"] > 0))
            if verified:
                cutoff = instant(dates["cutoff"])
                check_member(r, cutoff)
                source = receipts.close(r["source"], instrument, r["cut"], r["price"], cutoff)
                _require(r["available_at"] == source["available_at"])
        outcomes = set()
        for r in data["outcomes"]:
            key = r["symbol"], r["cut"], r["end"]
            _require(key in keys and key not in outcomes)
            outcomes.add(key)
            _require(type(r["actual"]) in (float, int) and r["actual"] > 0)
            notes = r.get("attributions", {})
            _require(isinstance(notes, dict))
            for note in notes.values():
                _require(isinstance(note, dict) and note.keys() <= {"cause", "reference"})
                _require(all(isinstance(value, str) and value.strip() for value in note.values()))
            if r["available_at"] is not None or data["mode"] != "reconstruction":
                _require(instant(r["available_at"]) >= close(day(r["end"])))
            if verified:
                source = receipts.close(r["source"], keys[key], r["end"], r["actual"],
                                        instant(r["available_at"]))
                _require(r.get("observed_end", r["end"]) == r["end"])
                _require(r["available_at"] == source["retrieved_at"])
        if data["mode"] != "fictional":
            check_signals(data, receipts)
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("Incomplete forecast dataset.") from exc


def publish(target: Path, raw: bytes) -> None:
    """Expose only complete bytes and never replace a competing writer's evidence."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        with NamedTemporaryFile(dir=target.parent, delete_on_close=False) as staging:
            staging.write(raw)
            staging.close()
            try:
                target.hardlink_to(staging.name)
                return
            except FileExistsError:
                pass
    if target.is_symlink() or target.read_bytes() != raw:
        raise IntegrityError


def save(root: Path, data: dict) -> str:
    validate(data)
    raw = canonical(data).encode()
    identity = sha256(raw).hexdigest()
    publish(root / f"{identity}.json", raw)
    del raw
    load(root, identity)
    return identity


def load(root: Path, identity: str) -> dict:
    if not re.fullmatch("[a-f0-9]{64}", identity):
        raise ValueError("Invalid dataset identifier.")
    path = root / f"{identity}.json"
    try:
        if path.is_symlink():
            raise IntegrityError
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != identity:
            raise IntegrityError
        data = decode(raw)
        # Reject rehashed aliases (whitespace, key order, alternate number encodings).
        if canonical(data).encode() != raw:
            raise IntegrityError
        validate(data)
        return data
    except (ValueError, OSError, TypeError, RecursionError) as exc:
        raise IntegrityError from exc
