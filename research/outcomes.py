"""Local, append-only forecast and setup outcome receipts."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from . import market
from .journal import IntegrityError, canonical, utc
from .market_calendar import close, day, latest
from .market_review import instant
from .studies import fingerprint

Feed = Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=128)]
Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9.-]*$", max_length=64)]
Amount = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,11})(\.[0-9]{1,6})?$")]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Register(Command):
    action: Literal["register"]
    mode: Literal["prospective", "historical"]
    feed_id: Feed
    symbol: Symbol
    benchmark: Symbol
    probability: Amount
    target_usd: Amount
    cost_bps: Amount
    start_session: str
    horizon_session: str
    deadline: str
    process: Literal["reviewed", "failed"]
    rule: Literal["open-close-v1"]
    tie_policy: Literal["hit"]
    missing_policy: Literal["expire"]
    setup_id: UUID | None = None

    @model_validator(mode="after")
    def validate_terms(self):
        start, end = day(self.start_session), day(self.horizon_session)
        if not close(start) or not close(end) or not start <= end <= start + timedelta(days=366):
            raise ValueError("Choose XNYS sessions within one year.")
        if not close(end) <= instant(self.deadline) <= close(end) + timedelta(days=7):
            raise ValueError("Deadline must fall within seven days of the horizon close.")
        if (self.symbol == self.benchmark or Decimal(self.probability) > 1
                or Decimal(self.cost_bps) >= 10000 or Decimal(self.target_usd) <= 0):
            raise ValueError("Invalid benchmark, probability, costs or target.")
        return self


class Resolve(Command):
    action: Literal["resolve"]
    outcome_id: UUID
    feed_id: Feed


class Correct(Command):
    action: Literal["correct"]
    outcome_id: UUID
    feed_id: Feed
    reason: str = Field(pattern=r"\S", max_length=240)


class Observe(Command):
    action: Literal["observe"]
    outcome_id: UUID
    actual_net_return: str = Field(pattern=r"^-?(0|[1-9][0-9]{0,5})(\.[0-9]{1,8})?$")


Draft = Annotated[Register | Resolve | Correct | Observe, Field(discriminator="action")]


class Receipt(Command):
    submission_id: UUID
    preview_digest: str


class Registration(Register, Receipt):
    pass


class Resolution(Resolve, Receipt):
    pass


class Correction(Correct, Receipt):
    pass


class Observation(Observe, Receipt):
    pass


Submission = Annotated[Registration | Resolution | Correction | Observation, Field(discriminator="action")]
_draft = TypeAdapter(Draft)


def _prices(root, name, terms, start, end, cutoff):
    return [market.pin(root, name, symbol, utc(cutoff), start=start, end=end)
            for symbol in (terms.symbol, terms.benchmark)]


def _display(value):
    units = round(Fraction(value) * 10**12)
    return format(Decimal(units).scaleb(-12), "f").rstrip("0").rstrip(".")


def _fill(bars):
    entry = peak = Fraction(bars[0]["open"])
    drawdown = 0
    for bar in bars:
        price = Fraction(bar["close"])
        peak = max(peak, price)
        drawdown = min(drawdown, price / peak - 1)
    return {"type": "simulated", "drawdown": _display(drawdown),
            "adverse": _display(min(Fraction(b["low"]) for b in bars) / entry - 1),
            "favorable": _display(max(Fraction(b["high"]) for b in bars) / entry - 1)}


def _returns(prices):
    net = (Fraction(prices["exit"]) / Fraction(prices["entry"]) - 1
           - Fraction(prices["cost_bps"]) / 10000)
    benchmark = Fraction(prices["benchmark_exit"]) / Fraction(prices["benchmark_entry"]) - 1
    return {"net_return": net, "benchmark_return": benchmark, "excess_return": net - benchmark}


def _score(terms, pins):
    bars, index = [pin["bars"] for pin in pins]
    prices = {"entry": bars[0]["open"], "exit": bars[-1]["close"], "cost_bps": terms.cost_bps,
              "benchmark_entry": index[0]["open"], "benchmark_exit": index[-1]["close"]}
    returns = _returns(prices)
    excess = returns["excess_return"]
    hit = Decimal(prices["exit"]) >= Decimal(terms.target_usd)
    return {**prices, "sessions": pins[0]["sessions"], "process": terms.process,
            "hit": hit, "brier": _display((Fraction(terms.probability) - int(hit)) ** 2),
            **{k: _display(v) for k, v in returns.items()},
            "comparison": "ahead" if excess > 0 else "behind" if excess < 0 else "tie",
            "fill": _fill(bars) if terms.setup_id else None}


def _prepare(book, root, body, current, now, simulated, *, replay=False):
    if isinstance(body, Register):
        start = day(body.start_session)
        historical = body.mode == "historical"
        if historical and now < close(day(body.horizon_session)):
            raise ValueError("Historical windows must have closed.")
        if not historical and start <= now.date():
            raise ValueError("Prospective windows must start in the future.")
        if not historical and not replay and any(
            item["last_session"] >= body.start_session
            and {body.symbol, body.benchmark}.intersection(item["symbols"])
            for item in market.catalog(root)
        ):
            raise ValueError("Future observations already imported. Use historical mode.")
        cutoff = datetime.combine(start, datetime.min.time(), UTC) if historical else now
        anchor = latest(cutoff).isoformat()
        setup_digest = None
        if body.setup_id:
            setup = book.read(str(body.setup_id))
            signal = setup["result"]
            if (setup["kind"] != "setup" or setup["status"] != "verified"
                    or signal["state"] != "triggered" or signal["symbol"] != body.symbol
                    or signal["feed_id"] != body.feed_id or instant(setup["decision_at"]) > cutoff
                    or signal["triggered_session"] != latest(
                        datetime.combine(start, datetime.min.time(), UTC)).isoformat()
                    or (not historical and instant(setup["created_at"]) > now)):
                raise ValueError("Use the matching trigger and its next session.")
            setup_digest = setup["snapshot_digest"]
        pins = _prices(root, body.feed_id, body, anchor, anchor, cutoff)
        cohort = "historical" if historical else "simulated" if simulated else "forward"
        return pins, {"status": "pending", "cohort": cohort,
                      "provider": pins[0]["provider"], "setup_digest": setup_digest}

    required = "pending" if isinstance(body, Resolve) else "resolved"
    if not current or current["status"] != required:
        raise ValueError(f"Expected a {required} forecast.")
    if current["cohort"] != "historical" and (current["cohort"] == "simulated") != simulated:
        raise ValueError("Use the original clock environment for this forecast.")
    if isinstance(body, Observe):
        if "actual_net_return" in current or Decimal(body.actual_net_return) < -1:
            raise ValueError("Report one voluntary net return, no lower than −1.")
        return [], {"actual_net_return": body.actual_net_return}
    terms = Register.model_validate(current["inputs"])
    if isinstance(body, Correct):
        pins = _prices(root, body.feed_id, terms, terms.start_session, terms.horizon_session, now)
        if (pins[0]["provider"] != current["provider"] or any(p["actions"] for p in pins)
                or any(e.get("feed_id") == body.feed_id for e in current["history"] if "score" in e)):
            raise ValueError("Use a new compatible review from the registered provider.")
        score = _score(terms, pins)
        previous = next(e for e in reversed(current["history"]) if "score" in e)
        if score == previous["score"]:
            raise ValueError("No change to the matched result.")
        return pins, {"reason": body.reason, "score": score}
    if now < close(day(terms.horizon_session)):
        raise ValueError("The fixed horizon has not closed.")
    if terms.mode == "historical" and terms.feed_id != body.feed_id:
        raise ValueError("Use the registered historical feed.")
    deadline = instant(terms.deadline)
    if terms.mode == "prospective" and now > deadline:
        raise ValueError("The evidence deadline has passed.")
    try:
        pins = _prices(root, body.feed_id, terms, terms.start_session, terms.horizon_session,
                       min(now, deadline))
    except market.MarketError:
        if now < deadline:
            raise
        # Prove absence from an intact, permitted source. Never swallow archive damage.
        history = [market.inspect(root, body.feed_id, symbol) for symbol in (terms.symbol, terms.benchmark)]
        if any(item["mode"] != "as_of" or item["provider"] != current["provider"] for item in history):
            raise
        sources = [{k: v for k, v in item.items() if k not in ("bars", "actions")} for item in history]
        return sources, {"status": "expired", "reason": "Incomplete matched evidence by the deadline."}
    if pins[0]["provider"] != current["provider"]:
        raise ValueError("Use the registered provider.")
    if any(pin["actions"] for pin in pins):
        return pins, {"status": "abstained", "reason": "Corporate actions prevent an as-traded comparison."}
    return pins, {"status": "resolved", "score": _score(terms, pins)}


def _review(body, current, pins, result, peers=None):
    # Receipt time may advance between review and save, but selected evidence may not.
    evidence = [{k: v for k, v in pin.items() if k != "decision_at"} for pin in pins]
    review = {"inputs": body.model_dump(mode="json"), "parent": current and current["digest"],
              "evidence_digest": fingerprint(evidence), **result}
    if peers is not None:
        review.pop("score", None)
        review["also_resolving"] = peers
    return {**review, "preview_digest": fingerprint(review)}


def _peer(review):
    return {"outcome_id": review["inputs"]["outcome_id"], "feed_id": review["inputs"]["feed_id"],
            "parent": review["parent"], "evidence_digest": review["evidence_digest"]}


def _eligible(book, root, records, now, simulated):
    """One intake covers all mature forecasts on this clock, independent of target or result."""
    catalog = sorted(market.catalog(root), key=lambda item: item["feed_id"])
    for key, record in records.items():
        terms = record["inputs"]
        if (record["status"] != "pending" or record["cohort"] != ("simulated" if simulated else "forward")
                or now < close(day(terms["horizon_session"])) or now > instant(terms["deadline"])):
            continue
        for item in catalog:
            if (item["first_session"] > terms["start_session"] or item["last_session"] < terms["horizon_session"]
                    or not {terms["symbol"], terms["benchmark"]}.issubset(item["symbols"])):
                continue
            feed_id = item["feed_id"]
            if market.inspect(root, feed_id, terms["symbol"])["provider"] != record["provider"]:
                continue
            draft = Resolve(action="resolve", outcome_id=key, feed_id=feed_id)
            try:
                pins, result = _prepare(book, root, draft, record, now, simulated)
            except market.MarketError:
                # The catalog verified the archive but publication may still be pending.
                continue
            if result["status"] != "expired":
                yield key, (_review(draft, record, pins, result), pins, result)
                break


def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS outcome_events (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT, submission_id TEXT UNIQUE NOT NULL,
        frozen TEXT NOT NULL, digest TEXT NOT NULL)""")


def _apply(records, event, digest):
    key = event["outcome_id"]
    action = event["inputs"]["action"]
    if action == "register":
        records[key] = {"outcome_id": key, "inputs": event["inputs"],
                        "history": [],
                        "initial_digest": fingerprint(event["pins"]), "registered_at": event["at"]}
    record = records[key]
    step = {"action": action, "at": event["at"], "sequence": event["sequence"],
            "parent": record.get("digest"), "digest": digest, "feed_id": event["inputs"].get("feed_id"),
            "evidence_digest": fingerprint(event["pins"]), **event["result"]}
    if action != "correct":
        record.update(event["result"])
    record.update(digest=digest, sequence=event["sequence"], history=[*record["history"], step])
    return record


@market.read_operation()
def _load(db, book, root):
    records, receipts = {}, {}
    batch = []
    previous_clock = None
    head, last_at = None, None
    try:
        for sequence, row in enumerate(db.execute("SELECT * FROM outcome_events ORDER BY sequence"), 1):
            event = json.loads(row["frozen"])
            at = instant(event["at"])
            identity = row["submission_id"]
            if (row["sequence"] != sequence or event["sequence"] != sequence
                    or event["version"] not in (1, 2) or event["previous"] != head
                    or event["submission_id"] != identity or (last_at and at < last_at)
                    or fingerprint(event) != row["digest"] or canonical(event) != row["frozen"]):
                raise IntegrityError
            body = _draft.validate_python(event["inputs"])
            current = records.get(event["outcome_id"])
            if isinstance(body, Register):
                if current:
                    raise IntegrityError
            elif str(body.outcome_id) != event["outcome_id"]:
                raise IntegrityError
            pins, result = _prepare(book, root, body, current, at, event["simulated"], replay=True)
            peers = None
            if event["version"] == 2:
                # Rebuild the reviewed manifest from contiguous pinned events, never today's catalog.
                if (not isinstance(body, Resolve) or current["cohort"] == "historical"
                        or not isinstance(event["batch_end"], bool)):
                    raise IntegrityError
                if batch and (at != last_at or event["simulated"] != previous_clock):
                    raise IntegrityError
                if event["batch_end"]:
                    peers = batch
                    batch = []
            elif batch:
                raise IntegrityError
            review = _review(body, current, pins, result, peers)
            if event["version"] == 2 and not event["batch_end"]:
                batch.append(_peer(review))
            if (canonical(pins) != canonical(event["pins"]) or canonical(result) != canonical(event["result"])
                    or review["preview_digest"] != event["preview_digest"]):
                raise IntegrityError
            head, last_at, previous_clock = row["digest"], at, event["simulated"]
            record = _apply(records, event, head)
            receipts[identity] = (event, record.copy())
        high = db.execute("SELECT seq FROM sqlite_sequence WHERE name='outcome_events'").fetchone()
        if batch or (high[0] if high else 0) != len(receipts):
            raise IntegrityError
    except (ValueError, LookupError, TypeError, ArithmeticError, OSError) as exc:
        raise IntegrityError from exc
    return records, receipts, last_at, head


def _mean(values):
    numbers = [Fraction(v) for v in values]
    return _display(sum(numbers) / len(numbers)) if numbers else None


def _group(rows):
    done = [r for r in rows if r["status"] == "resolved"]
    counts = {s: sum(r["status"] == s for r in rows)
              for s in ("pending", "expired", "abstained", "resolved")}
    scores = [{**r["score"], **_returns(r["score"])} for r in done]
    fills = [s for s in scores if s["fill"]]
    calibration = []
    for i in range(5):
        band = [r for r in done if min(4, int(Fraction(r["inputs"]["probability"]) * 5)) == i]
        if band:
            calibration.append({"band": f"{i/5:g}–{(i+1)/5:g}", "count": len(band),
                                "mean_probability": _mean(r["inputs"]["probability"] for r in band),
                                "hit_rate": _mean(r["score"]["hit"] for r in band)})
    return {"total": len(rows), **counts, "coverage": _display(Fraction(len(done), len(rows))) if rows else None,
            "brier": _mean(s["brier"] for s in scores), "calibration": calibration,
            "process_failed": sum(r["inputs"]["process"] == "failed" for r in rows),
            "setup_count": len(fills), "expectancy": _mean(s["net_return"] for s in fills),
            "first_session": min((r["inputs"]["start_session"] for r in done), default=None),
            "last_session": max((r["inputs"]["horizon_session"] for r in done), default=None),
            **{"mean_" + k: _mean(s[k] for s in scores)
               for k in ("net_return", "benchmark_return", "excess_return", "cost_bps")}}


def _summary(records):
    return {name: _group([r for r in records.values() if r["cohort"] == name])
            for name in ("forward", "historical", "simulated")}


def _as_of(records, now, last_at):
    if last_at and now < last_at:
        raise IntegrityError("Server clock precedes the last receipt.")
    # Expiry is implied by the immutable registration. Reads must not append events.
    for record in records.values():
        if (record["status"] == "pending" and record["inputs"]["mode"] == "prospective"
                and now > instant(record["inputs"]["deadline"])):
            record.update(status="expired", reason="No confirmed resolution by the evidence deadline.")
    return records


def summary(book, market_root) -> dict:
    """M11 aggregate only: no record IDs, sources, symbols or private observations."""
    with book.journal.connect() as db:
        _schema(db)
        db.execute("BEGIN")
        records, _, last_at, _ = _load(db, book, market_root)
        return _summary(_as_of(records, datetime.now(UTC), last_at))


def install(router, book, market_root, *, clock=None):
    @market.read_operation()
    def run(submission=None, confirm=False):
        with book.journal.connect() as db:
            _schema(db)
            db.execute("BEGIN IMMEDIATE" if confirm else "BEGIN")
            try:
                records, receipts, last_at, head = _load(db, book, market_root)
            except IntegrityError:
                raise HTTPException(409, "Outcome history could not be verified.") from None
            now = clock().astimezone(UTC) if clock else datetime.now(UTC)
            try:
                _as_of(records, now, last_at)
            except IntegrityError as exc:
                raise HTTPException(409, str(exc)) from None
            if not submission:
                return records
            inputs = submission.model_dump(mode="json", exclude={"submission_id", "preview_digest"})
            body = _draft.validate_python(inputs)
            identity = str(submission.submission_id) if confirm else None
            if identity in receipts:
                prior, receipt = receipts[identity]
                if prior["inputs"] != inputs or prior["preview_digest"] != submission.preview_digest:
                    raise HTTPException(409, "Submission already used for different inputs.")
                return receipt
            key = inputs.get("outcome_id")
            current = records.get(key)
            batch = {}
            peers = None
            try:
                pins, result = _prepare(book, market_root, body, current, now, clock is not None)
                if isinstance(body, Resolve) and current["cohort"] != "historical":
                    batch = dict(_eligible(book, market_root, records, now, clock is not None))
                    selected = batch.pop(key, None)
                    if selected and selected[0]["inputs"] != inputs:
                        raise ValueError(f"Use the first eligible reviewed feed: {selected[0]['inputs']['feed_id']}.")
                    peers = [_peer(review) for review, _, _ in batch.values()]
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
            except (LookupError, IntegrityError, OSError):
                raise HTTPException(409, "Could not verify linked evidence.") from None
            review = _review(body, current, pins, result, peers)
            if not confirm:
                return review
            if review["preview_digest"] != submission.preview_digest:
                raise HTTPException(409, "Review the changed forecast again.")
            # Commit the requested receipt last, in the same transaction as its peers.
            key = key or str(uuid4())
            batch[key] = (review, pins, result)
            for sequence, (target, (review, pins, result)) in enumerate(batch.items(), len(receipts) + 1):
                event = {"version": 1, "outcome_id": target, "at": utc(now),
                         "sequence": sequence, "submission_id": identity if target == key else str(uuid4()),
                         "previous": head, "simulated": clock is not None, "preview_digest": review["preview_digest"],
                         "inputs": review["inputs"], "pins": pins, "result": result}
                if peers is not None:
                    event.update(version=2, batch_end=target == key)
                head = fingerprint(event)
                db.execute("INSERT INTO outcome_events(submission_id,frozen,digest) VALUES(?,?,?)",
                           (event["submission_id"], canonical(event), head))
                _apply(records, event, head)
            return records[key]

    @router.post("/outcomes/preview")
    def preview(body: Draft):
        return run(body, False)

    @router.post("/outcomes", status_code=201)
    def submit(body: Submission):
        return run(body, True)

    @router.get("/outcomes")
    def index():
        records = run()
        return {"records": [{"outcome_id": key, "symbol": r["inputs"]["symbol"],
                             "horizon_session": r["inputs"]["horizon_session"],
                             "status": r["status"], "cohort": r["cohort"]}
                            for key, r in reversed(records.items())], "summary": _summary(records)}

    @router.get("/outcomes/{outcome_id}")
    @router.post("/outcomes/{outcome_id}/replay")
    def read(outcome_id: UUID):
        record = run().get(str(outcome_id))
        if not record:
            raise HTTPException(404, "Outcome not found.")
        return record
