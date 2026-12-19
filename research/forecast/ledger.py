"""One immutable chain per journal. Predictions are saved before any score release."""

import json
import os
import sqlite3
from contextlib import ExitStack, closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from threading import local

from ..journal import IntegrityError, SubmissionConflict, canonical, utc
from .dates import window


def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS forecast_events(
        sequence INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT NOT NULL,
        identity TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
        digest TEXT UNIQUE NOT NULL, UNIQUE(identity,kind))""")


def _digest(parent, seq, stamp, identity, kind, raw):
    return sha256((canonical([parent,seq,stamp,identity,kind])+raw).encode()).hexdigest()


def _history(db, now, *, detail=False):
    entries, parent, last = {}, "", None
    seq = 0
    for event in db.execute("SELECT * FROM forecast_events ORDER BY sequence"):
        seq += 1
        n, stamp, key, kind, raw, digest = tuple(event)
        if n != seq or not all(isinstance(field, str) for field in (stamp, key, kind, raw, digest)):
            raise IntegrityError
        if digest != _digest(parent,seq,stamp,key,kind,raw):
            raise IntegrityError
        moment = datetime.fromisoformat(stamp)
        if (last and moment < last) or moment > now:
            raise IntegrityError
        last, parent = moment, digest
        if kind == "begin" and key not in entries:
            request = json.loads(raw)
            entries[key] = dict(id=key, action=request["action"], dataset_id=request.get("dataset_id"),
                                created_at=stamp, request=request, status="running", digest=digest)
        elif kind in ("completed","failed","interrupted","rejected") and key in entries and entries[key]["status"] == "running":
            entries[key].update(status=kind,digest=digest,finished_at=stamp)
            if detail is True or detail == key or (callable(detail) and detail(entries[key])):
                entries[key]["result"] = json.loads(raw)
        else:
            raise IntegrityError
    high = db.execute("SELECT seq FROM sqlite_sequence WHERE name='forecast_events'").fetchone()
    if (high[0] if high else 0) != seq:
        raise IntegrityError
    return entries, parent, seq


_PROTECTED = ("reserve", "run", "pilot", "holdout", "shadow")


def _in_space(entries, space):
    if space not in ("real", "practice"):
        raise ValueError("Unknown experiment space.")
    return {key: entry for key, entry in entries.items()
            if entry["request"].get("space", "real") == space}


def seen(entries: dict, cuts: list[str], *, space: str = "real") -> bool:
    """Even an earlier signal can disclose a close inside a claimed holdout."""
    through = window(max(cuts))["end"] if cuts else ""
    return any(entry["action"] == "holdout" and through >= entry["request"]["cuts"][0]
               for entry in _in_space(entries, space).values())


def _protect(request, entries):
    action = request["action"]
    if action not in _PROTECTED:
        return
    cuts = request["cuts"]
    if not cuts or cuts != sorted(set(cuts)):
        raise ValueError("Specify an ordered date partition.")
    entries = _in_space(entries, request.get("space", "real"))
    if action in {"run", "holdout", "pilot"}:
        resolved = {e["request"]["parent_id"] for e in entries.values()
                    if e["action"] == "resolve" and e["status"] == "completed"}
        # A second import may contain one of a registered cohort's outcomes.
        # Never expose it (including indirectly through later fits) until settlement.
        if any(e["action"] == "shadow" and e["status"] in {"running", "completed"}
               and e["id"] not in resolved and e["request"]["cuts"][0] <= cuts[-1]
               for e in entries.values()):
            raise ValueError("Resolve the registered cohort before evaluating these dates.")
    # The claim consumes its reservation at begin, even if fitting never finishes.
    claims = {entry["request"]["parent_id"]: entry["status"]
              for entry in entries.values() if entry["action"] == "holdout"}
    if action == "holdout":
        parent = entries.get(request.get("parent_id"))
        if (not parent or parent["status"] != "completed" or parent["action"] != "reserve"
                or any(parent["request"].get(k) != request.get(k)
                       for k in ("dataset_id", "snapshot", "cuts", "policy"))
                or parent["id"] in claims):
            raise ValueError("No unused, matching holdout reservation.")
        return
    for entry in entries.values():
        other = entry["request"]
        if other["action"] not in _PROTECTED:
            continue
        # A reservation does not read outcomes. Only a *claim* consumes them.
        if other["action"] == "reserve" and entry["status"] not in ("running", "completed"):
            continue
        # A later walk-forward run also trains on earlier dates. Prevent it
        # from indirectly opening a still reserved window under a new alias.
        if (other["action"] == "reserve" and window(cuts[-1])["end"] >= other["cuts"][0]
                and claims.get(entry["id"]) in (None, "running")):
            raise ValueError("Protected experiment interval.")
        if action == "reserve" and window(other["cuts"][-1])["end"] >= cuts[0]:
            raise ValueError("This interval has already been exposed.")


class Ledger:
    def __init__(self, journal, *, clock=None):
        self.journal = journal
        self.clock = clock or (lambda: datetime.now(UTC))
        self._writers = local()

    @contextmanager
    def writer(self, identity: str):
        """Own one submission across commits, without locking the journal during fits."""
        path = self.journal.path.resolve()
        directory = path.with_name(path.name + ".forecast-locks")
        directory.mkdir(parents=True, exist_ok=True)
        sidecar = directory / sha256(identity.encode()).hexdigest()
        # Keep the empty file: unlinking can give contenders different locks.
        # Closing the connection or process death releases the reservation.
        with closing(sqlite3.connect(sidecar, timeout=0)) as lock:
            try:
                lock.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
                raise SubmissionConflict("Submission still active.") from exc
            owned = self._writers.__dict__.setdefault("owned", set())
            key = (os.getpid(), identity)
            owned.add(key)
            try:
                yield
            finally:
                owned.remove(key)

    def records(self, *, detail=False):
        with self.journal.connect() as db:
            _schema(db)
            db.execute("BEGIN")
            entries, _, _ = _history(db, self.clock(), detail=detail)
            return entries

    def read(self, identity):
        record = self.records(detail=identity).get(identity)
        if not record:
            raise LookupError(identity)
        return record

    def begin(self, identity, request, *, check=None):
        return self._write(identity, "begin", request, check)

    def finish(self, identity, result, status="completed", *, check=None):
        if status not in ("completed", "failed", "interrupted", "rejected"):
            raise ValueError("Invalid run status.")
        self._write(identity, status, result, check)

    def _write(self, identity, kind, value, check):
        raw = canonical(value)
        with ExitStack() as ownership, self.journal.connect() as db:
            _schema(db)
            db.execute("BEGIN IMMEDIATE")
            now = self.clock()
            entries, parent, seq = _history(db, now)
            prior = entries.get(identity)
            if kind == "begin":
                if prior:
                    if canonical(prior["request"]) != raw:
                        raise SubmissionConflict
                    return False
                _protect(value, entries)
            elif not prior or prior["status"] != "running":
                raise SubmissionConflict
            # Bare begin/finish calls need a reservation through commit too.
            # Acquire only after the idempotent read, and never wait for a writer.
            if (os.getpid(), identity) not in getattr(self._writers, "owned", ()):
                ownership.enter_context(self.writer(identity))
            if check:
                check(entries, now)
            stamp = utc(now)
            digest = _digest(parent,seq+1,stamp,identity,kind,raw)
            db.execute("INSERT INTO forecast_events(stamp,identity,kind,payload,digest) VALUES(?,?,?,?,?)",
                       (stamp,identity,kind,raw,digest))
            return True
