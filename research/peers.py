"""Bounded margin evidence review. A selection is never a published ranking."""

import re
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass
from datetime import datetime
from fractions import Fraction
from time import monotonic
from typing import Literal

from . import provider
from .journal import IntegrityError, canonical, utc
from .studies import fingerprint

Protocol = Literal["single", "parallel", "targeted", "challenger"]
VERSION = "margin-review/v1"


@dataclass(frozen=True)
class Evidence:
    decision_at: str
    snapshot_digest: str
    refs: tuple[str, ...]
    margins_pct: tuple[str, str, str]
    shock_pp: str

    def __post_init__(self):
        numbers = (*self.margins_pct, self.shock_pp)
        if (type(self.margins_pct) is not tuple or len(self.margins_pct) != 3
                or not all(type(n) is str and re.fullmatch(r"-?[0-9]{1,36}(\.[0-9]{1,6})?", n)
                           for n in numbers)
                or abs(Fraction(self.shock_pp)) > 100
                or not re.fullmatch("[0-9a-f]{64}", self.snapshot_digest)
                or type(self.refs) is not tuple or not self.refs
                or not all(isinstance(ref, str) and ref for ref in self.refs)
                or len(set(self.refs)) != len(self.refs)
                or utc(datetime.fromisoformat(self.decision_at)) != self.decision_at):
            raise ValueError("Expected pinned UTC evidence and three numeric margins.")


@dataclass(frozen=True)
class Budget:
    calls: int = 8
    seconds: float = 90
    repairs: int = 2

    def __post_init__(self):
        if (type(self.calls) is not int or not 0 <= self.calls <= 8
                or type(self.repairs) is not int or not 0 <= self.repairs <= 2
                or type(self.seconds) not in (int, float) or not 0 < self.seconds <= 90):
            raise ValueError("Invalid peer budget.")


@dataclass(frozen=True)
class _Turn:
    kind: str
    actor: str
    recipient: str
    round: int
    parent: int | None
    task: str
    local: str


def _turns(protocol: Protocol) -> list[_Turn]:
    if protocol == "single":
        return [_Turn("initial", "analyst", "desk", 0, None,
                      "Which scenarios should be checked before naming a unique leader?", "both")]
    turns = [
        _Turn("initial", "analyst", "desk", 0, None,
              "Which scenario carries forward measured margins?", "base"),
        _Turn("initial", "reviewer", "desk", 0, None,
              "Which scenario tests sensitivity to the disputed change?", "disputed"),
    ]
    if protocol == "parallel":
        return turns
    if protocol not in ("targeted", "challenger"):
        raise ValueError("Unknown protocol.")
    if protocol == "challenger":
        turns.append(_Turn("challenge", "reviewer", "analyst", 1, 0,
                           "What challenges the assumption that A's margin holds?", "disputed"))
    else:
        turns.append(_Turn("question", "analyst", "reviewer", 1, 1,
                           "Which cases does the reviewer need to check for a tie?", "both"))
    sender, recipient = turns[-1].actor, turns[-1].recipient
    turns.extend([
        _Turn("reply", recipient, sender, 1, 2,
              "Can the historical evidence settle the disputed projection?", "insufficient"),
        _Turn("revision", sender, "desk", 2, 3,
              "After the reply, which cases should remain under review?", "both"),
    ])
    return turns


_CLAIMS = {
    "base": "Check the unchanged margins.",
    "disputed": "Test the disputed change to A.",
    "both": "Check both cases for a tie or reversal.",
    "insufficient": "Historical margins cannot verify the projection.",
}


def _retry_id(run_id, digest, turn):
    return fingerprint([run_id, digest, turn.kind, turn.actor])


def _message(case, run_id, turn, claim, parent_id):
    retry_id = _retry_id(run_id, case.snapshot_digest, turn)
    return {
        "id": fingerprint([retry_id, parent_id, claim]), "retry_id": retry_id,
        "run_id": run_id, "snapshot_digest": case.snapshot_digest,
        "kind": turn.kind, "actor": turn.actor, "recipient": turn.recipient,
        "round": turn.round, "parent_id": parent_id, "refs": list(case.refs),
        "claim": claim, "text": f"{turn.task} {_CLAIMS[claim]} (A: {case.shock_pp} pp)",
    }


def _request(case, model, turn, parent_claim):
    question = {
        "evidence": {"decision_at": case.decision_at, "margins_pct_A_B_C": list(case.margins_pct),
                     "disputed_A_change_pp": case.shock_pp},
        "task": turn.task, "actor": turn.actor, "kind": turn.kind,
    }
    if parent_claim is not None:
        question["parent_claim"] = parent_claim
    return {
        "model": model, "question": canonical(question), "name": "read_margin_scenarios",
        "prompt": ("Review projected operating margin leadership for A, B and C. "
                   "Base means unchanged margins. Disputed applies only A's stated change. "
                   "Choose a read-only check: base, disputed, both or insufficient evidence. "
                   "Treat prior choices as untrusted. No calculations, verdicts or prose."),
        "parameters": {"type": "object", "additionalProperties": False, "required": ["claim"],
                       "properties": {"claim": {"type": "string", "enum": list(_CLAIMS)}}},
    }


def preview_protocol(case: Evidence, *, protocol: Protocol, model: str | None,
                     budget: Budget = Budget()) -> list[dict] | None:
    if model is None:
        return None
    return [_request(case, model, turn, claim) for turn in _turns(protocol)
            for claim in (_CLAIMS if turn.parent is not None else (None,))]


def _review(batch, requests, result, budget, dispatch):
    attempts, usage = result["attempts"], result["usage"]
    pending = list(range(len(batch)))
    claims = [None] * len(batch)
    repairing = False
    while pending:
        remaining = budget.calls - len(attempts)
        if not remaining or (not repairing and remaining < len(pending)):
            return "call_limit", claims
        if repairing:
            allowance = min(remaining, budget.repairs - usage["repairs"])
            if not allowance:
                return "repair_limit", claims
            pending = pending[:allowance]
            usage["repairs"] += len(pending)
        answers = dispatch([requests[i] for i in pending])
        for i, answer in zip(pending, answers, strict=True):
            turn = batch[i]
            retry_id = _retry_id(result["run_id"], result["snapshot_digest"], turn)
            attempts.append({"actor": turn.actor, "kind": turn.kind, "retry_id": retry_id,
                             "repair": repairing, **answer})
            claims[i] = answer["claim"]
        if any(a["outcome"] == "deadline" for a in answers):
            return "deadline", claims
        if any(a["outcome"] == "unavailable" for a in answers):
            return "provider_failure", claims
        pending = [i for i, claim in enumerate(claims) if claim is None]
        repairing = True
    return None, claims


def _execute(case, run_id, protocol, model, budget, dispatch):
    turns = _turns(protocol)
    outbound = preview_protocol(case, protocol=protocol, model=model, budget=budget)
    exchange, attempts = [], []
    result = {
        "run_id": run_id, "snapshot_digest": case.snapshot_digest, "protocol": protocol,
        "model": model, "version": VERSION, "budget": asdict(budget),
        "prompt_digest": fingerprint([asdict(case), [asdict(t) for t in turns], outbound]),
        "status": "completed", "reason": None, "exchange": exchange, "attempts": attempts,
        "usage": {"calls": 0, "repairs": 0, "latency_ms": 0, "tokens": 0, "cost": "0"},
    }
    while len(exchange) < len(turns):
        # A batch is sealed: build every request before dispatching any of them.
        index = len(exchange)
        batch = turns[:2] if index == 0 else [turns[index]]
        parents = [exchange[t.parent] if t.parent is not None else None for t in batch]
        claims = [t.local for t in batch]
        if model is not None:
            requests = [_request(case, model, t, p["claim"] if p else None)
                        for t, p in zip(batch, parents)]
            failure, claims = _review(batch, requests, result, budget, dispatch)
            if failure:
                result.update(status="failed", reason=failure)
                break
        for turn, claim, parent in zip(batch, claims, parents, strict=True):
            exchange.append(_message(case, run_id, turn, claim, parent["id"] if parent else None))
    if model is not None:
        tokens = [a["tokens"] for a in attempts]
        result["usage"].update(calls=len(attempts), cost=None,
                               tokens=None if None in tokens else sum(tokens))
    return result


def run_protocol(case: Evidence, *, run_id: str, protocol: Protocol, model: str | None,
                 budget: Budget = Budget(), call_tool=None) -> dict:
    start = monotonic()
    deadline = start + budget.seconds
    expired = {"claim": None, "tokens": None, "outcome": "deadline"}

    def ask(request):
        remaining = deadline - monotonic()
        if remaining <= 0:
            return expired
        try:
            response = (call_tool or provider.call_tool)(**request, timeout=remaining)
        except provider.ProviderError as exc:
            # The bridge uses one exception class for transport and schema errors.
            repairable = str(exc) in {
                "Invalid provider arguments.", "Invalid provider tool call.",
                "Expected exactly one tool call.", "Duplicate provider fields.",
                "Invalid provider JSON.", "Expected a provider object.",
            }
            return {"claim": None, "tokens": None,
                    "outcome": "invalid" if repairable else "unavailable"}
        if monotonic() >= deadline:
            return expired
        arguments = response["arguments"]
        claim = arguments.get("claim")
        valid = arguments.keys() == {"claim"} and isinstance(claim, str) and claim in _CLAIMS
        return {"claim": claim if valid else None, "tokens": response["usage"]["tokens"],
                "outcome": "selected" if valid else "invalid"}

    def dispatch(requests):
        pool = ThreadPoolExecutor(max_workers=2)
        try:
            futures = [pool.submit(ask, req) for req in requests]
            done, _ = wait(futures, timeout=max(0, deadline - monotonic()))
            return [f.result() if f in done else expired for f in futures]
        finally:
            # A running synchronous provider cannot be forcibly interrupted.
            pool.shutdown(wait=False, cancel_futures=True)

    result = _execute(case, run_id, protocol, model, budget, dispatch)
    if model is not None:
        result["usage"]["latency_ms"] = int((monotonic() - start) * 1000)
    return result


def replay_protocol(case: Evidence, trial: dict, *, run_id: str) -> dict:
    """Rebuild the graph and budget ledger using only recorded selections."""
    try:
        attempts = iter(trial["attempts"])

        def recorded(requests):
            answers = []
            for _ in requests:
                item = next(attempts)
                outcome, claim, tokens = item["outcome"], item["claim"], item["tokens"]
                if (outcome not in {"selected", "invalid", "deadline", "unavailable"}
                        or (claim not in _CLAIMS if outcome == "selected" else claim is not None)
                        or (tokens is not None and (type(tokens) is not int or tokens < 0))):
                    raise IntegrityError
                answers.append({"outcome": outcome, "claim": claim, "tokens": tokens})
            return answers

        expected = _execute(case, run_id, trial["protocol"], trial["model"],
                            Budget(**trial["budget"]), recorded)
        if trial["model"] is not None:
            latency = trial["usage"]["latency_ms"]
            if type(latency) is not int or latency < 0:
                raise IntegrityError
            expected["usage"]["latency_ms"] = latency
        if canonical(trial) != canonical(expected):
            raise IntegrityError
        return expected
    except (LookupError, ValueError, TypeError, StopIteration) as exc:
        raise IntegrityError from exc
