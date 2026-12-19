"""Matched scenario checks over immutable comparison studies."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal, get_args
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import lab, outcomes, peers
from .journal import IntegrityError, SubmissionConflict, canonical, utc
from .learning_grades import report
from .studies import StudyBook, fingerprint

PROTOCOLS = get_args(peers.Protocol)
GRADER = "scenario-selection/1"


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comparison_id: UUID
    additional_ids: list[UUID] = Field(default_factory=list, max_length=2)
    repetitions: int = Field(default=2, strict=True, ge=1, le=4)
    calls: int = Field(default=8, strict=True, ge=1, le=8)
    mode: Literal["copilot", "local"]

    @model_validator(mode="after")
    def distinct(self):
        ids = [self.comparison_id, *self.additional_ids]
        if len(set(ids)) != len(ids):
            raise ValueError("Use repetitions to repeat a comparison.")
        return self


class Submission(Request):
    preview_digest: str
    submission_id: UUID


def _case(book, identity):
    study = book.read(str(identity))
    if study["kind"] != "comparison":
        raise IntegrityError
    data = study["result"]
    return {
        "study_id": study["study_id"], "parent_digest": study["snapshot_digest"],
        "issuers": [row["issuer"] for row in data["rows"]],
        "decision_at": study["decision_at"], "snapshot_digest": data["evidence_digest"],
        "refs": [ref for row in data["rows"] for ref in row["citations"]],
        "margins_pct": [r["base_pct"] for r in data["rows"]], "shock_pp": data["shock_pp"],
        "base": data["base"]["leaders"] if data["base"] else [],
        "disputed": data["disputed"]["leaders"] if data["disputed"] else [],
        "gap": None if data["base"] else data["reason"],
    }


def _evidence(case):
    return peers.Evidence(case["decision_at"], case["snapshot_digest"], tuple(case["refs"]),
                          tuple(case["margins_pct"]), case["shock_pp"])


def _manifest(book, body, model):
    if (body.mode == "local" and model is not None) or (body.mode == "copilot" and not model):
        raise IntegrityError
    cases = [_case(book, identity) for identity in [body.comparison_id, *body.additional_ids]]
    keys = {(case["snapshot_digest"], Decimal(case["shock_pp"])) for case in cases}
    if len(keys) != len(cases):
        raise IntegrityError
    budget = peers.Budget(calls=body.calls)
    order = []
    outbound = []
    for index, case in enumerate(cases):
        if model is not None and not case["gap"]:
            outbound.append({protocol: peers.preview_protocol(
                _evidence(case), protocol=protocol, model=model, budget=budget)
                for protocol in PROTOCOLS})
        elif model is not None:
            outbound.append(None)
        for rep in range(body.repetitions):
            offset = (index + rep) % len(PROTOCOLS)
            for protocol in PROTOCOLS[offset:] + PROTOCOLS[:offset]:
                order.append({"case": index + 1, "repetition": rep + 1, "protocol": protocol})
    data = {"inputs": body.model_dump(mode="json", include=set(Request.model_fields)),
            "cases": cases, "budget": asdict(budget), "order": order,
            "version": peers.VERSION, "grader": GRADER, "model": model,
            "outbound": outbound if any(outbound) else None}
    return {**data, "preview_digest": fingerprint(data)}


def _slot(plan, identity, n):
    slot = plan["order"][n]
    case = plan["cases"][slot["case"] - 1]
    run_id = str(uuid5(UUID(identity), f"{plan['preview_digest']}:{n}"))
    return case, {"run_id": run_id, "protocol": slot["protocol"], "model": plan["model"],
                  "budget": plan["budget"]}


def _unavailable(plan, case, invocation):
    blocked = bool(case["gap"])
    usage = {"calls": 0, "tokens": 0, "repairs": 0, "latency_ms": 0, "cost": "0"}
    if not blocked:
        usage["latency_ms"] = None
        if plan["model"] is not None:
            usage = dict.fromkeys(usage)
    return {**invocation, "snapshot_digest": case["snapshot_digest"], "version": plan["version"],
            "prompt_digest": None, "status": "blocked" if blocked else "failed",
            "reason": case["gap"] or "interrupted", "exchange": [], "attempts": [], "usage": usage}


def _replay(plan, identity, n, trial):
    case, invocation = _slot(plan, identity, n)
    if not isinstance(trial, dict) or any(trial.get(k) != v for k, v in invocation.items()):
        raise IntegrityError
    if case["gap"] or trial.get("reason") == "interrupted":
        expected = _unavailable(plan, case, invocation)
        if canonical(trial) != canonical(expected):
            raise IntegrityError
        return expected
    return peers.replay_protocol(_evidence(case), trial, run_id=invocation["run_id"])


def _append(db, identity, position, kind, data):
    event = {"version": 1, "submission": identity, "position": position, "kind": kind,
             "at": utc(datetime.now(UTC)), "data": data}
    db.execute("""INSERT INTO learning_events(submission,position,payload,digest)
                  VALUES(?,?,?,?)""", (identity, position, canonical(event), fingerprint(event)))
    db.commit()


def _events(db, identity):
    events = []
    for row in db.execute("SELECT * FROM learning_events WHERE submission=? ORDER BY position", (identity,)):
        event = json.loads(row["payload"])
        position = len(events)
        kind = "schedule" if position == 0 else "dispatch" if position % 2 else "outcome"
        if (canonical(event) != row["payload"] or fingerprint(event) != row["digest"]
                or event["version"] != 1 or event["submission"] != identity
                or event["position"] != position or row["position"] != position or event["kind"] != kind):
            raise IntegrityError
        events.append(event["data"])
    return events


def _check_sequence(db):
    # A missing tail can look exactly like a trial that was never sent.
    sequence = db.execute("SELECT seq FROM sqlite_sequence WHERE name='learning_events'").fetchone()
    if sequence and sequence[0] != db.execute("SELECT count(*) FROM learning_events").fetchone()[0]:
        raise IntegrityError


def _history(book, db, identity):
    try:
        return _checked_history(book, identity, _events(db, identity))
    except (LookupError, TypeError, ValueError) as exc:
        raise IntegrityError from exc


def _checked_history(book, identity, events):
    if not events:
        return None, [], False
    plan = events[0]
    body = Request.model_validate(plan["inputs"])
    if (canonical(_manifest(book, body, plan["model"])) != canonical(plan)
            or len(events) > 1 + 2 * len(plan["order"])):
        raise IntegrityError
    records = []
    for n, run_id in enumerate(events[1::2]):
        _, invocation = _slot(plan, identity, n)
        if run_id != invocation["run_id"]:
            raise IntegrityError
        position = 2 * n + 2
        if position < len(events):
            records.append(_replay(plan, identity, n, events[position]))
    return plan, records, len(events) % 2 == 0


def _unfinished(book):
    with book.journal.connect() as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='learning_events'").fetchone():
            return []
        _check_sequence(db)
        rows = []
        for row in db.execute("""SELECT submission FROM learning_events
                WHERE NOT EXISTS (SELECT 1 FROM studies WHERE submission_id=submission)
                GROUP BY submission ORDER BY MAX(seq) DESC"""):
            identity = row["submission"]
            plan, records, dispatched = _history(book, db, identity)
            rows.append({"submission_id": identity, "inputs": plan["inputs"], "model": plan["model"],
                         "preview_digest": plan["preview_digest"], "scheduled": len(plan["order"]),
                         "recorded": len(records), "failures": sum(t["status"] == "failed" for t in records),
                         "unconfirmed": plan["order"][len(records)] if dispatched else None})
        return rows


@contextmanager
def _writer(journal):
    # A second desk/process must not interpret a live dispatch as a crash.
    # SQLite releases this empty sidecar's reservation on process exit;
    # provider calls never hold a write transaction on the actual journal.
    with closing(sqlite3.connect(str(journal.path) + ".learning-lock")) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            raise HTTPException(503, "Learning review active. Retry this submission.") from exc
        yield


def _resume(book, identity, plan):
    # Position zero locks the whole schedule. Each following pair is a
    # committed dispatch intent and its outcome, never an in-place update.
    with book.journal.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS learning_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, submission TEXT NOT NULL, position INTEGER NOT NULL,
            payload TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(submission,position))""")
        _check_sequence(db)
        locked, records, dispatched = _history(book, db, identity)
        if locked is None:
            _append(db, identity, 0, "schedule", plan)
        elif canonical(locked) != canonical(plan):
            raise SubmissionConflict
        for n in range(len(records), len(plan["order"])):
            case, invocation = _slot(plan, identity, n)
            if not dispatched:
                _append(db, identity, 2 * n + 1, "dispatch", invocation["run_id"])
            if dispatched or case["gap"]:
                trial = _unavailable(plan, case, invocation)
            else:
                trial = peers.run_protocol(_evidence(case), protocol=invocation["protocol"],
                                           run_id=invocation["run_id"], model=plan["model"],
                                           budget=peers.Budget(**plan["budget"]))
            _append(db, identity, 2 * n + 2, "outcome", trial)
            records.append(trial)
            dispatched = False
        return records


def _evaluate(book, saved):
    plan = saved["plan"]
    body = Request.model_validate(plan["inputs"])
    if (fingerprint(_manifest(book, body, plan["model"])) != fingerprint(plan)
            or saved["parent_digest"] != plan["cases"][0]["parent_digest"]):
        raise IntegrityError
    records = saved["records"]
    if not isinstance(records, list) or len(records) != len(plan["order"]):
        raise IntegrityError
    rows = [{**slot, **_replay(plan, saved["run_id"], n, records[n])}
            for n, slot in enumerate(plan["order"])]
    if "ledger_version" in saved:
        with book.journal.connect() as db:
            if saved["ledger_version"] != 1 or not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='learning_events'").fetchone():
                raise IntegrityError
            events = _events(db, saved["run_id"])
        expected = [plan]
        for trial in records:
            expected.extend((trial["run_id"], trial))
        if canonical(expected) != canonical(events):
            raise IntegrityError
    result = report(plan, rows, PROTOCOLS)
    status = "failed" if result["failures"] else "blocked" if result["blocked"] else "verified"
    return {**plan, **result, "run_id": saved["run_id"], "status": status}


def _recent(book, kind):
    # StudyBook has no listing interface. Use the index for discovery only;
    # never trust a cached result or expose a frozen payload.
    with book.journal.connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='studies'").fetchone():
            return []
        ids = db.execute("""SELECT study_id FROM studies
            WHERE json_extract(frozen, '$.kind')=? ORDER BY sequence DESC LIMIT 12""", (kind,)).fetchall()
    rows = []
    for row in ids:
        study = book.read(row["study_id"])
        if study["kind"] != kind:
            raise IntegrityError
        item = {k: study[k] for k in ("study_id", "parent_id", "decision_at", "status")}
        if kind == "comparison":
            item.update(issuers=[r["issuer"] for r in study["result"]["rows"]],
                        shock_pp=study["result"]["shock_pp"])
        rows.append(item)
    return rows


def _holdouts(book):
    rows = []
    with lab.transaction(book.journal) as log:
        for lock in reversed(log.events):
            if lock["kind"] != "candidate":
                continue
            source = lab.check_source(book, log, lock["data"]["receipt_id"])
            candidate = lab.review(log, lock)
            evaluation = candidate.get("evaluation", {})
            rows.append({"candidate_id": candidate["candidate_id"], "status": candidate["status"],
                         "study_id": source["study_id"], "grader": candidate["grader"],
                         "mode": evaluation.get("mode"), "model": evaluation.get("model"),
                         "scores": evaluation.get("summary", {}).get("holdout")})
    return rows


def install(router: APIRouter, book: StudyBook, market_root):
    """Register learning reviews on the shared desk."""
    book.register("learning", lambda saved: _evaluate(book, saved))

    @router.get("/learning/context")
    def context():
        try:
            groups = outcomes.summary(book, market_root)
        except IntegrityError:
            groups = None
        try:
            held = _holdouts(book)
        except (HTTPException, LookupError, IntegrityError):
            held = None
        return {"comparisons": _recent(book, "comparison"), "followups": _recent(book, "followup"),
                "holdouts": held, "outcomes": groups, "unfinished": _unfinished(book)}

    @router.post("/learning/preview")
    def preview(body: Request):
        model = os.environ.get("RESEARCH_MODEL", "gpt-6.3-astra") if body.mode == "copilot" else None
        return _manifest(book, body, model)

    @router.post("/learning", status_code=201)
    def run(body: Submission):
        identity = str(body.submission_id)
        request = body.model_dump(mode="json")
        with book.guard(identity), _writer(book.journal):
            if prior := book.previous(identity, request):
                return prior
            plan = preview(body)
            if body.preview_digest != plan["preview_digest"]:
                raise HTTPException(409, "Review changed. Preview again.")
            parent = plan["cases"][0]
            saved = {"ledger_version": 1, "plan": plan, "parent_digest": parent["parent_digest"], "run_id": identity,
                     "records": _resume(book, identity, plan)}
            return book.record("learning", saved, decision_at=parent["decision_at"],
                               parent_id=parent["study_id"], submission_id=identity, request=request)
