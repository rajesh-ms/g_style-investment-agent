"""Local, append-only research runs. A run owns its snapshot, not a fixture path."""

import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .filings import FilingArchive
from .filings.evaluation import evaluate_filing
from .filings.snapshot import FilingSnapshot, select_snapshot
from .margins import FORMULA_VERSION, Source, compare, decode_source_rows
from .verification import BLOCKED, verify


class IntegrityError(Exception):
    """The saved run cannot be verified."""


class SubmissionConflict(Exception):
    """A submission ID already identifies different feedback."""


def canonical(data: object) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


def utc(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("Timestamp requires an offset")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def snapshot(path: Path, decision_at: datetime) -> tuple[list[dict], bool]:
    rows = decode_source_rows(path.read_text("utf-8"))
    selected = []
    undated = False
    for row in rows:
        try:
            available = datetime.fromisoformat(row["available_at"])
            if available <= decision_at:
                selected.append({**row, "available_at": utc(available)})
        except (KeyError, ValueError, TypeError, OverflowError):
            undated = True
    return sorted(selected, key=lambda row: str(row.get("source_id", ""))), undated


def digest(decision_at: str, rows: list[dict] | dict, undated: bool) -> str:
    manifest = canonical({"decision_at": decision_at, "sources": rows, "undated": undated})
    return sha256(manifest.encode("utf-8")).hexdigest()


def evaluate(rows: list[dict], decision_at: datetime, undated: bool) -> tuple[dict, list]:
    if undated or any(not all(isinstance(value, str) for value in row.values()) for row in rows):
        return asdict(BLOCKED), []
    try:
        docs = tuple(Source.from_record(row) for row in rows)
        if any(not d.revenue.is_finite() or not d.operating_income.is_finite() for d in docs):
            return asdict(BLOCKED), []
    except (KeyError, ValueError, TypeError, InvalidOperation):
        return asdict(BLOCKED), []
    result = compare(docs, decision_at)
    answer = verify(result, docs)
    inputs = []
    if answer.status == "verified":
        for item in result.inputs:
            inputs.append({
                **asdict(item), "locator": item.locator, "value": str(item.value),
                "available_at": utc(item.available_at),
            })
    return asdict(answer), inputs


class Journal:
    def __init__(self, path: Path, archive: FilingArchive | None = None):
        self.path = path
        self.archive = archive

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY, decision_at TEXT NOT NULL,
                    sources TEXT NOT NULL, undated INTEGER NOT NULL, snapshot_digest TEXT NOT NULL,
                    formula_version TEXT NOT NULL, answer TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS feedback (
                    feedback_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(run_id),
                    submission_id TEXT NOT NULL, category TEXT NOT NULL, note TEXT NOT NULL,
                    UNIQUE(run_id, submission_id)
                )
            """)
            yield conn

    def create(self, source_path: Path, decision_at: datetime) -> dict:
        rows, undated = snapshot(source_path, decision_at)
        answer, _ = evaluate(rows, decision_at, undated)
        return self._save(decision_at, rows, undated, answer)

    def create_filing(self, set_id: str, decision_at: datetime) -> dict:
        if self.archive is None:
            raise LookupError(set_id)
        selected = select_snapshot(self.archive, set_id, decision_at)
        result = evaluate_filing(self.archive, selected)
        run = self._save(decision_at, selected.model_dump(mode="json"), False, asdict(result.answer))
        return {**run, "filing": result.filing}

    def _save(self, decision_at: datetime, rows: list[dict] | dict, undated: bool, answer: dict) -> dict:
        cutoff = utc(decision_at)
        run = {
            "run_id": str(uuid4()), "decision_at": cutoff,
            "snapshot_digest": digest(cutoff, rows, undated), "formula_version": FORMULA_VERSION,
            "answer": answer,
        }
        with self.connect() as conn:
            conn.execute("""
                INSERT INTO runs (run_id, decision_at, sources, undated, snapshot_digest, formula_version, answer)
                VALUES (:run_id, :decision_at, :sources, :undated, :snapshot_digest, :formula_version, :answer)
            """, {**run, "sources": canonical(rows), "undated": undated, "answer": canonical(answer)})
        return run

    def read(self, run_id: str, *, replay: bool = False) -> dict:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise LookupError(run_id)
        run = dict(row)
        try:
            stored = run.pop("sources")
            rows = json.loads(stored)
            if canonical(rows) != stored:
                raise IntegrityError
            undated = bool(run.pop("undated"))
            cutoff = run["decision_at"]
            if (run["formula_version"] != FORMULA_VERSION
                    or run["snapshot_digest"] != digest(cutoff, rows, undated)):
                raise IntegrityError
            if isinstance(rows, dict):
                if self.archive is None or undated:
                    raise IntegrityError
                selected = FilingSnapshot.model_validate_json(stored)
                if utc(selected.decision_at) != cutoff or selected.formula_version != FORMULA_VERSION:
                    raise IntegrityError
                result = evaluate_filing(self.archive, selected)
                recalculated, inputs = asdict(result.answer), result.inputs
                run["filing"] = result.filing
            else:
                recalculated, inputs = evaluate(rows, datetime.fromisoformat(cutoff), undated)
            if canonical(recalculated) != run["answer"]:
                raise IntegrityError
            run["answer"] = json.loads(run["answer"])
        except (TypeError, ValueError, KeyError, OverflowError) as error:
            raise IntegrityError from error
        if replay:
            run.update(replay_status="matched", inputs=inputs)
        return run

    @contextmanager
    def _feedback(self, run_id: str):
        with self.connect() as conn:
            if not conn.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone():
                raise LookupError(run_id)
            yield conn

    def receipts(self, run_id: str) -> list[dict]:
        with self._feedback(run_id) as conn:
            rows = conn.execute(
                "SELECT feedback_id, run_id FROM feedback WHERE run_id = ? ORDER BY rowid",
                (run_id,),
            )
            return [dict(row, status="received") for row in rows]

    def submit(self, run_id: str, submission_id: str, category: str, note: str) -> tuple[dict, bool]:
        with self._feedback(run_id) as conn:
            inserted = conn.execute("""
                INSERT INTO feedback (feedback_id, run_id, submission_id, category, note)
                VALUES (?, ?, ?, ?, ?) ON CONFLICT (run_id, submission_id) DO NOTHING
            """, (str(uuid4()), run_id, submission_id, category, note))
            row = conn.execute("""
                SELECT feedback_id, category, note FROM feedback
                WHERE run_id = ? AND submission_id = ?
            """, (run_id, submission_id)).fetchone()
            if (row["category"], row["note"]) != (category, note):
                raise SubmissionConflict
            receipt = {"feedback_id": row["feedback_id"], "run_id": run_id, "status": "received"}
            return receipt, inserted.rowcount == 1
