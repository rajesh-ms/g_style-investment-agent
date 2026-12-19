"""Claim correction lab; no HTTP authority to release a prompt."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import lab_cases as cases
from .journal import IntegrityError, Journal, canonical, utc
from .studies import StudyBook, fingerprint


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    submission_id: UUID


class Feedback(Request):
    study_id: UUID
    snapshot_digest: str
    claim_id: str
    category: Literal["preference", "factual_error", "intent", "omission"]
    note: str = Field(min_length=1, max_length=1000)


class Proposal(Request):
    receipt_id: str
    strategy: Literal["attribution", "figures_only"]


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: str
    mode: Literal["replay", "copilot"]


class Evaluation(Preview, Request):
    preview_digest: str


def require(ok, message="Review changed. Reload the correction lab."):
    if not ok:
        raise HTTPException(409, message)


class Log:
    """One ordered stream, including the versions on both sides of each release."""

    def __init__(self, db):
        self.db = db
        self.events = []
        self.tip = ""
        db.execute("""CREATE TABLE IF NOT EXISTS lab_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL, digest TEXT NOT NULL
        )""")
        for row in db.execute("SELECT * FROM lab_events ORDER BY seq"):
            event = json.loads(row["payload"])
            if (canonical(event) != row["payload"] or fingerprint(event) != row["digest"]
                    or event["previous"] != self.tip or event["version"] != 1
                    or event["seq"] != row["seq"] or event["seq"] != len(self.events) + 1):
                raise IntegrityError
            self.tip = row["digest"]
            self.events.append(event)
        sequence = db.execute("SELECT seq FROM sqlite_sequence WHERE name='lab_events'").fetchone()
        if sequence and sequence[0] != len(self.events):
            raise IntegrityError

    def append(self, kind, data, request=None):
        now = utc(datetime.now(UTC))
        if self.events:
            require(datetime.fromisoformat(now) >= datetime.fromisoformat(self.events[-1]["at"]))
        event = {"kind": kind, "seq": len(self.events) + 1, "previous": self.tip, "at": now,
                 "version": 1, "data": data, "submission": str(request.submission_id) if request else None,
                 "request": fingerprint(request.model_dump(mode="json")) if request else None}
        self.db.execute("INSERT INTO lab_events(payload,digest) VALUES(?,?)",
                        (canonical(event), fingerprint(event)))
        return event

    def prior(self, request):
        for event in self.events:
            if event["submission"] == str(request.submission_id):
                require(event["request"] == fingerprint(request.model_dump(mode="json")))
                return event

    def find(self, kind, identity):
        for event in self.events:
            if event["kind"] == kind and fingerprint(event) == identity:
                return event
        raise HTTPException(409, "No matching record.")

    def linked(self, kind, identity):
        return next((e for e in self.events if e["kind"] == kind
                     and e["data"]["candidate_id"] == identity), None)


@contextmanager
def transaction(journal, *, write=False):
    with journal.connect() as db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield Log(db)
        except (IntegrityError, ValueError, KeyError, TypeError, IndexError) as exc:
            raise HTTPException(409, "Correction history could not be verified.") from exc


def checked_study(book, identity):
    study = book.read(str(identity))
    require(study["kind"] == "followup")
    parent = book.journal.read(study["parent_id"], replay=True)
    require(parent["snapshot_digest"] == study["parent_digest"]
            and parent["decision_at"] == study["decision_at"])
    return {**study, "pricing_draft": cases.pricing_draft(parent) if study["result"]["claims"] else None}


def check_claim(study, data):
    require(study["snapshot_digest"] == data["snapshot_digest"])
    if data["claim_id"] == "pricing-draft":
        require(study["pricing_draft"] and canonical(data["draft"]) == canonical(study["pricing_draft"]))
        return data["draft"]
    claim = next((c for c in study["result"]["claims"] if c["id"] == data["claim_id"]), None)
    require(claim)
    return claim


def receipt(event, study):
    data = event["data"]
    claim = check_claim(study, data)
    # Replaying the underlying claim says nothing about the merits of a report.
    return {**data, "receipt_id": fingerprint(event), "received_at": event["at"],
            "claim": claim, "decision_at": study["decision_at"], "finding": "pending"}


def reviewed_receipt(log, event, study):
    result = receipt(event, study)
    partition = 0
    for record in log.events:
        data = record["data"]
        if record["kind"] == "candidate":
            # Rebuild at lock time: later adjudication must not relabel an older experiment.
            if data["receipt_id"] == result["receipt_id"]:
                require(record["seq"] > event["seq"])
                expected = cases.freeze(partition, cases.correction(result))
                require(canonical(data["manifest"]) == canonical(expected))
            partition += 1
        if record["kind"] == "adjudicated" and data["receipt_id"] == result["receipt_id"]:
            if result["claim"]["kind"] == "isolated_draft":
                require(data["draft_digest"] == fingerprint(result["claim"]))
            require(record["seq"] > event["seq"] and "review" not in result
                    and data["finding"] in {"confirmed", "not_supported", "unresolved"}
                    and data["ref"] in result["claim"]["refs"] and isinstance(data["reason"], str)
                    and 0 < len(data["reason"].strip()) <= 1000)
            result.update(finding=data["finding"], review={**data, "at": record["at"],
                                                            "digest": fingerprint(record)})
    return result


def candidate(event):
    data = event["data"]
    manifest = data["manifest"]
    return {**{k: v for k, v in data.items() if k != "manifest"},
            "candidate_id": fingerprint(event), "manifest_digest": fingerprint(manifest),
            "grader": manifest["grader"], "dataset": manifest["dataset"],
            "created_at": event["at"], "status": "unevaluated"}


def check_source(book, log, receipt_id):
    source = log.find("feedback", receipt_id)
    study = checked_study(book, source["data"]["study_id"])
    return reviewed_receipt(log, source, study)


def prepare(book, log, body):
    lock = log.find("candidate", body.candidate_id)
    check_source(book, log, lock["data"]["receipt_id"])
    require(not log.linked("started", body.candidate_id), "This holdout has already been used.")
    require(review(log, lock)["status"] == "unevaluated")
    model, outbound = cases.preview(lock["data"], body.mode)
    context = {"candidate_id": body.candidate_id, "mode": body.mode, "model": model, "outbound": outbound}
    return lock, {**context, "preview_digest": fingerprint(context)}


def evaluation(lock, event):
    data = event["data"]
    scores = cases.score(lock["data"], data["outputs"])
    require(fingerprint(scores) == data["score_digest"])
    return {**scores, "candidate_id": fingerprint(lock), "mode": data["mode"],
            "model": data["model"], "evaluation_digest": fingerprint(event), "at": event["at"]}


def review_digest(item, event):
    binding = {key: item[key] for key in
               ("candidate_id", "baseline_version", "scope", "manifest_digest")}
    return fingerprint({**binding, "evaluation_digest": fingerprint(event)})


def release(log):
    from .followup import BASE_PROMPT

    stack = []
    version = fingerprint(BASE_PROMPT)
    for event in log.events:
        if event["kind"] not in {"activate", "rollback"}:
            continue
        identity = event["data"]["candidate_id"]
        if event["kind"] == "activate":
            lock = log.find("candidate", identity)
            require(lock["data"]["baseline_version"] == version)
            result = log.linked("evaluated", identity)
            approval = log.linked("approve", identity)
            require(result and approval and result["seq"] < approval["seq"] < event["seq"])
            require(event["data"]["digest"] == approval["data"]["digest"]
                    == review_digest(candidate(lock), result))
            stack.append((identity, lock["data"]["prompt"]))
        else:
            require(stack and stack[-1][0] == identity)
            require(event["data"]["digest"] == fingerprint(["rollback", identity, version]))
            stack.pop()
        version = fingerprint(event)
    return (*stack[-1], version) if stack else (None, BASE_PROMPT, version)


def review(log, lock):
    item = candidate(lock)
    identity = item["candidate_id"]
    if event := log.linked("evaluated", identity):
        result = evaluation(lock, event)
        item.update(evaluation=result, status="failed" if result["failed"] else "pending")
        if result["failed"]:
            return item
        item["review_digest"] = review_digest(item, event)
        actions = [e for e in log.events if e["kind"] in
                   {"approve", "activate", "reject", "revise", "rollback"}
                   and e["data"]["candidate_id"] == identity]
        require(all(e["data"]["digest"] == item["review_digest"]
                    for e in actions if e["kind"] != "rollback"))
        item["actions"] = [{"action": e["kind"], "at": e["at"]} for e in actions]
        active, _, version = release(log)
        if actions:
            item["status"] = {"approve": "approved", "reject": "rejected", "revise": "revision_requested",
                              "activate": "previous", "rollback": "rolled_back"}[actions[-1]["kind"]]
        if active == identity:
            item.update(status="active", rollback_digest=fingerprint(["rollback", identity, version]))
        elif item["status"] in {"pending", "approved"} and version != item["baseline_version"]:
            item.update(status="stale")
    elif log.linked("started", identity):
        item.update(status="started")
    if item["status"] in {"pending", "approved", "unevaluated"} and any(
        e["kind"] == "candidate" and e["data"]["revises"] == identity for e in log.events
    ):
        item.update(status="superseded")
    return item


def active_prompt(journal: Journal) -> str:
    with transaction(journal) as log:
        return release(log)[1]


def install(router: APIRouter, book: StudyBook) -> None:
    """Register only research operations on the desk."""

    @router.post("/lab/feedback", status_code=201)
    def feedback(body: Feedback):
        study = checked_study(book, body.study_id)
        data = body.model_dump(mode="json")
        if body.claim_id == "pricing-draft":
            data["draft"] = study["pricing_draft"]
        with transaction(book.journal, write=True) as log:
            event = log.prior(body) or log.append("feedback", data, body)
            return receipt(event, study)

    @router.post("/lab/candidates", status_code=201)
    def propose(body: Proposal):
        with transaction(book.journal, write=True) as log:
            source = check_source(book, log, body.receipt_id)
            if previous := log.prior(body):
                return candidate(previous)
            _, baseline, version = release(log)
            prompt = cases.suggest(baseline, body.strategy)
            require(prompt != baseline, "That prompt is already active.")
            locks = [e for e in log.events if e["kind"] == "candidate"]
            revises = next((fingerprint(e) for e in reversed(locks)
                            if e["data"]["receipt_id"] == body.receipt_id), None)
            index = len(locks)
            require(index < len(cases.HOLDOUTS), "No unused fictional holdouts remain.")
            return candidate(log.append("candidate", {
                "receipt_id": body.receipt_id, "revises": revises, "baseline": baseline, "prompt": prompt,
                "scope": "followup.copilot", "baseline_version": version,
                "manifest": cases.freeze(index, cases.correction(source)),
            }, body))

    @router.get("/lab/history/{study_id}")
    def history(study_id: UUID):
        study = checked_study(book, study_id)
        with transaction(book.journal) as log:
            receipts = [reviewed_receipt(log, e, study) for e in log.events
                        if e["kind"] == "feedback" and e["data"]["study_id"] == str(study_id)]
            ids = {r["receipt_id"] for r in receipts}
            candidates = [review(log, e) for e in log.events
                          if e["kind"] == "candidate" and e["data"]["receipt_id"] in ids]
            return {"study_id": str(study_id), "snapshot_digest": study["snapshot_digest"],
                    "pricing_draft": study["pricing_draft"],
                    "receipts": receipts, "candidates": candidates,
                    "fictional_example": cases.grade(cases.REGRESSION, cases.RECORDED)}

    @router.post("/lab/preview")
    def preview(body: Preview):
        with transaction(book.journal) as log:
            return prepare(book, log, body)[1]

    @router.post("/lab/evaluations", status_code=201)
    def evaluate(body: Evaluation):
        with transaction(book.journal, write=True) as log:
            if log.prior(body):
                event = log.linked("evaluated", body.candidate_id)
                require(event, "Evaluation already started. Check saved history.")
                lock = log.find("candidate", body.candidate_id)
                check_source(book, log, lock["data"]["receipt_id"])
                return evaluation(lock, event)
            lock, context = prepare(book, log, body)
            require(body.preview_digest == context["preview_digest"])
            log.append("started", context, body)
        # Consume the partition before leaving the transaction, even on interruption.
        outputs = cases.execute(lock["data"], context["model"])
        scores = cases.score(lock["data"], outputs)
        with transaction(book.journal, write=True) as log:
            require(log.prior(body))
            check_source(book, log, lock["data"]["receipt_id"])
            event = log.append("evaluated", {"candidate_id": body.candidate_id, "outputs": outputs,
                                            "mode": body.mode, "model": context["model"],
                                            "score_digest": fingerprint(scores)})
            return evaluation(lock, event)
