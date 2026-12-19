"""Append-only strategy experiments in the desk's SQLite journal."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field, ValidationError

from . import market
from .backtest_engine import Dataset, Rule, schedule, simulate
from .journal import canonical, utc
from .market_review import Strict, instant
from .studies import StudyBook, fingerprint

METHOD = "cash-rotation-v1"


class Submission(Strict):
    submission_id: str = Field(pattern=r"^[a-f0-9-]{36}$")


class Freeze(Submission):
    dataset: Dataset


class Preview(Submission):
    experiment_id: str
    interval: Literal["training", "holdout", "seen"]
    rule: Rule | None = None


class Lock(Submission):
    trial_id: str


class Confirm(Submission):
    preview_id: str
    preview_digest: str


class Reject(Confirm):
    reason: str = Field(pattern=r"\S", max_length=300)


def require(events, identity, action):
    event = events.get(identity)
    if not event or event["action"] != action or event["status"] != "verified":
        raise ValueError(f"Select a verified {action} record.")
    return event


def state(events, experiment):
    lock = None
    seen = False
    for event in events.values():
        result = event["result"]
        if result.get("experiment_id") != experiment:
            continue
        if event["action"] == "lock" and event["status"] == "verified":
            lock = event
        if (event["action"] == "simulation" and event["status"] in ("verified", "failed")
                and result["interval"] == "holdout"):
            seen = True
    return lock, seen


def guard(interval, lock, seen):
    if interval == "holdout" and (not lock or seen):
        raise ValueError("Lock a training trial first. The holdout can be consumed only once.")
    if interval == "training" and lock:
        raise ValueError("Training closed when the rule was locked.")
    if interval == "seen" and not seen:
        raise ValueError("The holdout is still sealed.")


@market.read_operation()
def derive(root, command, events):
    if isinstance(command, Freeze):
        data = command.dataset
        for event in events.values():
            if event["action"] == "freeze" and event["status"] == "verified":
                prior = event["result"]["dataset"]
                if data.start <= prior["end"] and prior["start"] <= data.end:
                    raise ValueError("Overlapping experiment. Reopen its frozen intervals from history.")
        source = market.inspect(root, data.feed_id, data.benchmark)
        if (source["mode"] != "as_of" or source["bars"][0]["session"] > data.start
                or source["bars"][-1]["session"] < data.end):
            raise ValueError("Choose covered sessions on a reviewed as-of feed.")
        for m in data.members:
            if market.inspect(root, data.feed_id, m.symbol)["manifest_sha256"] != source["manifest_sha256"]:
                raise ValueError("Inconsistent market evidence.")
        return None, dict(dataset=data.model_dump(), manifest=source["manifest_sha256"],
                          provider=source["provider"], source_sha256=source["source_sha256"],
                          bars_sha256=source["bars_sha256"]), {}
    if isinstance(command, Lock):
        trial = require(events, command.trial_id, "simulation")["result"]
        experiment = trial["experiment_id"]
        if trial["interval"] != "training" or state(events, experiment)[0]:
            raise ValueError("Choose one training trial before the lock.")
        verified(root, events[command.trial_id], events)
        return command.trial_id, dict(experiment_id=experiment, rule=trial["rule"]), {}
    if isinstance(command, Preview):
        experiment = command.experiment_id
        data = Dataset.model_validate(require(events, experiment, "freeze")["result"]["dataset"])
        lock, seen = state(events, experiment)
        guard(command.interval, lock, seen)
        rule = command.rule
        if command.interval == "holdout":
            if rule is not None:
                raise ValueError("No changes to a locked rule.")
            rule = Rule.model_validate(lock["result"]["rule"])
        if rule is None:
            raise ValueError("A complete rule is required.")
        for event in events.values():
            prior = event["result"]
            if (event["action"] == "preview" and event["status"] == "verified"
                    and prior["experiment_id"] == experiment and prior["rule"]["name"] == rule.name
                    and prior["rule"]["version"] == rule.version and prior["rule"] != rule.model_dump()):
                raise ValueError("Change the rule version for a new variant.")
        dates, orders = schedule(data, rule, command.interval)
        schedule(data, rule, "holdout")
        return (lock["study_id"] if lock else experiment,
                dict(experiment_id=experiment, interval=command.interval, already_seen=seen,
                     rule=rule.model_dump(), start=dates[0], end=dates[-1], schedule=orders), {})
    preview = require(events, command.preview_id, "preview")
    if preview["snapshot_digest"] != command.preview_digest:
        raise ValueError("Review the preview again.")
    plan = preview["result"]
    guard(plan["interval"], *state(events, plan["experiment_id"]))
    if any(e["parent_id"] == command.preview_id and e["action"] in ("simulation", "reject")
           for e in events.values()):
        raise ValueError("Preview already closed.")
    if isinstance(command, Reject):
        return command.preview_id, {**plan, "reason": command.reason}, {}
    frozen = events[plan["experiment_id"]]["result"]
    try:
        run, pins = simulate(root, Dataset.model_validate(frozen["dataset"]), Rule.model_validate(plan["rule"]),
                             plan["interval"], frozen["manifest"])
    except (ValueError, ArithmeticError, OSError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "Market or arithmetic error."
        return command.preview_id, {**plan, "reason": reason}, {}
    return command.preview_id, {**plan, **run}, pins


def history(db):
    db.execute("""CREATE TABLE IF NOT EXISTS backtest_events (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL, digest TEXT NOT NULL)""")
    if not db.in_transaction:
        db.execute("BEGIN")
    events = {}
    previous = None
    stamp = None
    try:
        for row in db.execute("SELECT * FROM backtest_events ORDER BY sequence"):
            event = json.loads(row["body"])
            created = instant(event["created_at"])
            if (event["method"] != METHOD or event["sequence"] != row["sequence"]
                    or event["sequence"] != len(events) + 1 or event["study_id"] in events
                    or (event["parent_id"] is not None and event["parent_id"] not in events)
                    or (stamp is not None and created < stamp)
                    or row["digest"] != fingerprint(event) or event["previous"] != previous):
                raise ValueError
            previous, stamp = row["digest"], created
            events[event["study_id"]] = {**event, "snapshot_digest": previous}
        high = db.execute("SELECT seq FROM sqlite_sequence WHERE name='backtest_events'").fetchone()
        if (high[0] if high else 0) != len(events):
            raise ValueError
    except (ValueError, TypeError, KeyError, RecursionError):
        raise HTTPException(409, "Simulation journal could not be verified.") from None
    return events


def public(event):
    receipt = {k: v for k, v in event.items() if k not in ("pins", "request")}
    if event["action"] == "freeze":
        data = event["result"]["dataset"]
        boundary = data["holdout"]
        members = []
        for m in data["members"]:
            if m["known_at"][:10] >= boundary or m["entered"] >= boundary:
                continue
            departure = m["exit"]
            if departure and (departure["known_at"][:10] >= boundary or departure["session"] >= boundary):
                departure = None
            members.append({**m, "exit": departure})
        symbols = {m["symbol"] for m in members}
        signals = [s for s in data["signals"] if s["symbol"] in symbols and s["available_at"][:10] < boundary]
        visible = {**data, "members": members, "signals": signals}
        receipt["result"] = {**event["result"], "dataset": visible}
    return receipt


COMMANDS = {"freeze": Freeze, "lock": Lock, "preview": Preview, "simulation": Confirm, "reject": Reject}


def verified(root, event, events):
    if event["action"] == "refusal":
        return public(event)
    earlier = {k: e for k, e in events.items() if e["sequence"] < event["sequence"]}
    try:
        command = COMMANDS[event["action"]].model_validate(event["request"])
        parent, result, pins = derive(root, command, earlier)
        if (parent != event["parent_id"] or canonical(result) != canonical(event["result"])
                or fingerprint(pins) != fingerprint(event["pins"])):
            raise ValueError
    except (ValueError, LookupError, TypeError, OSError, ArithmeticError):
        raise HTTPException(409, "Simulation could not be verified.") from None
    return public(event)


def install(router: APIRouter, book: StudyBook, market_root: Path):
    def save(action, body):
        with book.journal.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            events = history(db)
            for previous in events.values():
                if body.get("submission_id") and previous["request"].get("submission_id") == body["submission_id"]:
                    if previous["request_digest"] != fingerprint([action, body]):
                        raise HTTPException(409, "Submission already used.")
                    if previous["action"] == "refusal":
                        raise HTTPException(previous["result"]["code"], previous["result"]["reason"])
                    return verified(market_root, previous, events)
            last = next(reversed(events.values()), {})
            now = datetime.now(UTC)
            if last and now < instant(last["created_at"]):
                raise HTTPException(409, "Journal clock moved backwards.")
            digest_request = fingerprint([action, body])
            try:
                command = COMMANDS[action].model_validate(body)
                if isinstance(command, Freeze) and command.dataset.end >= utc(now)[:10]:
                    raise ValueError("Choose completed historical dates before today UTC.")
                parent, result, pins = derive(market_root, command, events)
                status = "rejected" if action == "reject" else "failed" if "reason" in result else "verified"
                request = command.model_dump()
            except ValueError as exc:
                if isinstance(exc, ValidationError):
                    error = exc.errors()[0]
                    reason = ".".join(map(str, error["loc"])) + ": " + error["msg"]
                    code = 422
                else:
                    reason, code = str(exc), 409
                parent = body.get("experiment_id") or body.get("preview_id") or body.get("trial_id")
                if not isinstance(parent, str) or parent not in events:
                    parent = None
                experiment = events[parent]["result"].get("experiment_id", parent) if parent else None
                result = dict(reason=reason, attempt=action, code=code, experiment_id=experiment,
                              variant_digest=fingerprint(body.get("rule")))
                request = {"submission_id": body.get("submission_id")}
                if isinstance(body.get("rule"), dict):
                    request["rule"] = {k: v for k, v in body["rule"].items()
                                       if k in Rule.model_fields and type(v) in (str, int)}
                action, status, pins = "refusal", "rejected", {}
            event = dict(sequence=len(events) + 1, previous=last.get("snapshot_digest"),
                         study_id=str(uuid4()), kind="backtest", method=METHOD, action=action,
                         decision_at=result["schedule"][0]["cutoff"] if "schedule" in result else utc(now),
                         created_at=utc(now), status=status, parent_id=parent,
                         request_digest=digest_request, request=request, result=result, pins=pins)
            digest = fingerprint(event)
            db.execute("INSERT INTO backtest_events(body,digest) VALUES (?,?)", (canonical(event), digest))
        if action == "refusal":
            raise HTTPException(result["code"], result["reason"])
        return public({**event, "snapshot_digest": digest})

    @router.post("/backtests/freeze")
    def freeze(body: dict):
        return save("freeze", body)

    @router.post("/backtests/preview")
    def preview(body: dict):
        return save("preview", body)

    @router.post("/backtests")
    def confirm(body: dict):
        return save("simulation", body)

    @router.post("/backtests/lock")
    def lock(body: dict):
        return save("lock", body)

    @router.post("/backtests/reject")
    def reject(body: dict):
        return save("reject", body)

    @router.get("/backtests")
    def list_events():
        with book.journal.connect() as db:
            events = history(db)
        summaries = []
        for event in events.values():
            summary = public(event)
            summary["result"] = {k: v for k, v in summary["result"].items()
                                 if k not in ("strategy", "benchmark", "decisions", "schedule")}
            summaries.append(summary)
        return {"events": summaries}

    @router.get("/backtests/{identity}")
    @router.post("/backtests/{identity}/replay")
    def read(identity: str):
        with book.journal.connect() as db:
            events = history(db)
        if identity not in events:
            raise HTTPException(404, "Unknown simulation record.")
        return verified(market_root, events[identity], events)
