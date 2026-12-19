"""Matched scenario checks over immutable comparison studies."""

import os
from dataclasses import asdict
from decimal import Decimal
from typing import Literal, get_args
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import lab, outcomes, peers
from .journal import IntegrityError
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


def _trials(plan, identity, *, recorded=None, execute=False):
    if not execute and (not isinstance(recorded, list) or len(plan["order"]) != len(recorded)):
        raise IntegrityError
    for n, slot in enumerate(plan["order"]):
        case = plan["cases"][slot["case"] - 1]
        run_id = str(uuid5(UUID(identity), f"{plan['preview_digest']}:{n}"))
        if case["gap"]:
            blocked = {"run_id": run_id, "snapshot_digest": case["snapshot_digest"],
                       "model": plan["model"], "version": plan["version"], "budget": plan["budget"],
                       "prompt_digest": None, "status": "blocked", "reason": case["gap"],
                       "exchange": [], "attempts": [], "protocol": slot["protocol"],
                       "usage": {"calls": 0, "tokens": 0, "repairs": 0, "latency_ms": 0, "cost": "0"}}
            if not execute and fingerprint(recorded[n]) != fingerprint(blocked):
                raise IntegrityError
            yield blocked
            continue
        evidence = _evidence(case)
        if execute:
            yield peers.run_protocol(evidence, protocol=slot["protocol"], run_id=run_id,
                                     model=plan["model"], budget=peers.Budget(**plan["budget"]))
        else:
            trial = recorded[n]
            if (trial["protocol"] != slot["protocol"] or trial["model"] != plan["model"]
                    or trial["budget"] != plan["budget"]):
                raise IntegrityError
            yield peers.replay_protocol(evidence, trial, run_id=run_id)


def _evaluate(book, saved):
    plan = saved["plan"]
    body = Request.model_validate(plan["inputs"])
    if (fingerprint(_manifest(book, body, plan["model"])) != fingerprint(plan)
            or saved["parent_digest"] != plan["cases"][0]["parent_digest"]):
        raise IntegrityError
    trials = _trials(plan, saved["run_id"], recorded=saved["records"])
    rows = [{**slot, **trial} for slot, trial in zip(plan["order"], trials, strict=True)]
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
                "holdouts": held, "outcomes": groups}

    @router.post("/learning/preview")
    def preview(body: Request):
        model = os.environ.get("RESEARCH_MODEL", "gpt-6.3-astra") if body.mode == "copilot" else None
        return _manifest(book, body, model)

    @router.post("/learning", status_code=201)
    def run(body: Submission):
        identity = str(body.submission_id)
        request = body.model_dump(mode="json")
        with book.guard(identity):
            if prior := book.previous(identity, request):
                return prior
            plan = preview(body)
            if body.preview_digest != plan["preview_digest"]:
                raise HTTPException(409, "Review changed. Preview again.")
            parent = plan["cases"][0]
            saved = {"plan": plan, "parent_digest": parent["parent_digest"], "run_id": identity,
                     "records": list(_trials(plan, identity, execute=True))}
            return book.record("learning", saved, decision_at=parent["decision_at"],
                               parent_id=parent["study_id"], submission_id=identity, request=request)
