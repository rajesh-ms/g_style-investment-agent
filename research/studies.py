"""Append-only analyses linked to the legacy journal, with offline replay."""

import json
from datetime import UTC, datetime
from hashlib import sha256
from threading import Lock
from typing import Callable
from uuid import uuid4

from .journal import IntegrityError, Journal, SubmissionConflict, canonical, utc


def fingerprint(value: object) -> str:
    return sha256(canonical(value).encode()).hexdigest()


class StudyBook:
    def __init__(self, journal: Journal):
        self.journal = journal
        self._evaluators: dict[str, Callable[[dict], dict]] = {}
        self._locks = [Lock() for _ in range(64)]

    def guard(self, identity: str):
        """Coalesce concurrent retries before side effects in the local API process."""
        return self._locks[hash(identity) % len(self._locks)]

    def register(self, kind: str, evaluate: Callable[[dict], dict]) -> None:
        if kind in self._evaluators:
            raise ValueError("Duplicate study kind")
        self._evaluators[kind] = evaluate

    @staticmethod
    def _schema(db):
        db.execute("""CREATE TABLE IF NOT EXISTS studies (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT, study_id TEXT UNIQUE NOT NULL,
            submission_id TEXT UNIQUE NOT NULL, request_digest TEXT NOT NULL,
            frozen TEXT NOT NULL, snapshot_digest TEXT NOT NULL, result TEXT NOT NULL
        )""")

    def read(self, study_id: str) -> dict:
        with self.journal.connect() as db:
            self._schema(db)
            row = db.execute("SELECT * FROM studies WHERE study_id=?", (study_id,)).fetchone()
        if row is None:
            raise LookupError(study_id)
        try:
            saved = json.loads(row["frozen"])
            if (canonical(saved) != row["frozen"] or fingerprint(saved) != row["snapshot_digest"]
                    or saved["study_id"] != study_id or saved["version"] != 1
                    or saved["request_digest"] != row["request_digest"]
                    or saved["submission_id"] != row["submission_id"]):
                raise IntegrityError
            result = self._evaluators[saved["kind"]](saved["inputs"])
            if canonical(result) != row["result"]:
                raise IntegrityError
            return self._public(saved, result, row["snapshot_digest"])
        except (LookupError, ValueError, TypeError, ArithmeticError, OSError) as exc:
            raise IntegrityError from exc

    @staticmethod
    def _public(saved: dict, result: dict, digest: str) -> dict:
        return {**{k: saved[k] for k in ("study_id", "kind", "parent_id", "decision_at", "created_at")},
                "parent_digest": saved["inputs"].get("parent_digest"),
                "snapshot_digest": digest, "status": result["status"], "result": result}

    def previous(self, submission_id: str, request: dict) -> dict | None:
        with self.journal.connect() as db:
            self._schema(db)
            row = db.execute("SELECT study_id, request_digest FROM studies WHERE submission_id=?",
                             (submission_id,)).fetchone()
        if row is None:
            return None
        if row["request_digest"] != fingerprint(request):
            raise SubmissionConflict
        return self.read(row["study_id"])

    def record(self, kind: str, inputs: dict, *, decision_at: str, parent_id: str | None = None,
               submission_id: str | None = None, request: dict | None = None) -> dict:
        identity = submission_id or str(uuid4())
        request_digest = fingerprint(request if request is not None else inputs)
        saved = {
            "study_id": str(uuid4()), "kind": kind, "parent_id": parent_id, "version": 1,
            "decision_at": utc(datetime.fromisoformat(decision_at)), "created_at": utc(datetime.now(UTC)),
            "inputs": json.loads(canonical(inputs)), "submission_id": identity,
            "request_digest": request_digest,
        }
        digest = fingerprint(saved)
        result = self._evaluators[kind](saved["inputs"])
        if fingerprint(saved) != digest:
            raise IntegrityError
        with self.journal.connect() as db:
            self._schema(db)
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT study_id,request_digest FROM studies WHERE submission_id=?",
                               (identity,)).fetchone()
            if prior is None:
                db.execute("""INSERT INTO studies
                    (study_id,submission_id,request_digest,frozen,snapshot_digest,result)
                    VALUES (?,?,?,?,?,?)""",
                           (saved["study_id"], identity, request_digest, canonical(saved),
                            digest, canonical(result)))
            elif prior["request_digest"] != request_digest:
                raise SubmissionConflict
        if prior is not None:
            return self.read(prior["study_id"])
        return self._public(saved, result, digest)
