"""Forecast evidence review v1. Nothing here sets or scores a price."""

from copy import deepcopy
from time import monotonic

from .. import provider
from ..journal import canonical
from ..studies import fingerprint
from . import review_grader, review_protocol as protocol

_SECONDS = 90


def preview(row: dict, mode: str) -> dict:
    """Freeze the full row locally; expose only approved, derived observations."""
    if mode not in ("none", "local", "copilot"):
        raise ValueError("Unknown review mode.")
    factors, missing = protocol.observations(row)
    review_grader.validate(row.get("rubric"), factors)
    outbound = protocol.outbound(factors, missing) if mode == "copilot" and factors else []
    draft = {"version": 1, "mode": mode, "row_digest": fingerprint(row),
             "budget": {"calls": 8, "rounds": 2, "repairs": 2, "seconds": _SECONDS},
             "factors": factors, "missing": missing, "outbound": outbound}
    return {**draft, "preview_digest": fingerprint(draft)}


def _local(factors, turn):
    context = {"vol", "macro_rate", "macro_inflation", "macro_spread", "fund_pe",
               "text_risk_change", "text_novelty", "text_conflict"}
    positive, negative = [], []
    for ref, item in factors.items():
        if item["factor"] in context or item["state"] == "at":
            continue
        adverse = item["factor"] in {"tech_vol_change", "macro_rate_change"}
        if (item["state"] == "above") != adverse:
            positive.append(ref)
        else:
            negative.append(ref)
    bearish = turn in ("bear", "challenge") or (turn == "single" and len(negative) > len(positive))
    support, opposition = (negative, positive) if bearish else (positive, negative)
    return {"side": "bear" if bearish else "bull", "abstain": not support,
            "support": support, "contradiction": opposition,
            "change_if": "support reverses" if support else "new supporting evidence"}


def _usage(attempts):
    called = [a for a in attempts if a["called"]]
    tokens = [a["tokens"] for a in called]
    return {"calls": len(called), "tokens": None if None in tokens else sum(tokens),
            "repairs": sum(a["repair"] for a in called),
            "invalid": sum(a["outcome"] == "invalid" for a in attempts),
            "latency_ms": sum(a["latency_ms"] for a in attempts),
            "cost": None if called else "0"}


def _arm(views, rubric, attempts, status="completed"):
    quality = review_grader.grade(views, rubric if status == "completed" else None)
    return {"views": views, "quality": quality, "usage": _usage(attempts), "status": status,
            "dissent": [v["support"] for v in views] if quality["disagreement"] else []}


def _target(view):
    return next(iter(view["support"]), None)


def _valid(answer, request):
    if not provider._matches(answer, request["parameters"]):
        return False
    refs = answer["support"] + answer["contradiction"]
    return len(set(refs)) == len(refs) and answer["abstain"] == (not answer["support"])


def _ask(request, deadline):
    start = monotonic()
    if start >= deadline:
        return {"called": False, "answer": None, "tokens": None,
                "outcome": "deadline", "latency_ms": 0}
    answer = tokens = None
    try:
        response = provider.call_tool(**request, timeout=deadline - start)
        answer, tokens = response["arguments"], response["usage"]["tokens"]
        outcome = "selected" if _valid(answer, request) else "invalid"
    except (InterruptedError, KeyboardInterrupt):
        outcome = "interrupted"
    except TimeoutError:
        outcome = "deadline"
    except provider.ProviderError as exc:
        # The fixed bridge distinguishes malformed selections from outages by message.
        if str(exc) in {"Invalid provider arguments.", "Invalid provider tool call.",
                        "Invalid provider JSON.", "Duplicate provider fields.",
                        "Expected exactly one tool call.", "Expected a provider object."}:
            outcome = "invalid"
        elif str(exc) == "Provider timed out.":
            outcome = "deadline"
        else:
            outcome = "provider_failure"
    end = monotonic()
    if end >= deadline:
        outcome = "deadline"
    return {"called": True, "answer": answer if outcome == "selected" else None,
            "outcome": outcome, "tokens": tokens,
            "latency_ms": int((end - start) * 1000)}


def _select(request, turn, attempts, budget, ask):
    repair = False
    while len(attempts) < budget["calls"]:
        if repair and _usage(attempts)["repairs"] >= budget["repairs"]:
            return None, "repair_limit"
        item = ask(request)
        attempts.append({"turn": turn, "repair": repair, **item})
        if item["outcome"] == "selected":
            return item["answer"], None
        if item["outcome"] != "invalid":
            return None, item["outcome"]
        repair = True
    return None, "call_limit"


def _execute(draft, rubric, ask):
    attempts, views = [], {}
    factors = draft["factors"]
    arms = {"none": _arm([], None, [])}
    reason = None
    status = "completed" if factors else "abstained"
    if draft["mode"] == "none":
        status = "skipped"
    else:
        for turn in protocol.QUESTIONS:
            parent = {"challenge": "bull", "reply": "challenge"}.get(turn)
            target = _target(views[parent]) if parent else None
            if draft["outbound"]:
                request = protocol.request(factors, draft["missing"], turn, target)
                answer, reason = _select(request, turn, attempts, draft["budget"], ask)
                if reason:
                    status = "failed"
                    break
            else:
                answer = _local(factors, turn)
            views[turn] = {**answer, "target": target} if parent else answer

        if not reason and all(view["abstain"] for view in views.values()):
            status = "abstained"
        single = [a for a in attempts if a["turn"] == "single"]
        peers = [a for a in attempts if a["turn"] != "single"]
        sealed = [a for a in peers if a["turn"] in ("bull", "bear")]
        for name, turns, used in (("single", ["single"], single), ("sealed", ["bull", "bear"], sealed),
                                  ("challenged", ["reply", "challenge"], peers)):
            completed = [views[t] for t in turns if t in views]
            state = "failed" if len(completed) < len(turns) else "completed"
            arms[name] = _arm(completed, rubric, used, state)
        arms["challenged"].update(challenge=views.get("challenge"), reply=views.get("reply"))
    result = {**draft, "arms": arms, "attempts": attempts, "usage": _usage(attempts),
              "status": status, "reason": reason}
    return {**result, "digest": fingerprint(result)}


def run(row: dict, mode: str, preview_digest: str) -> dict:
    deadline = monotonic() + _SECONDS
    draft = preview(row, mode)
    if draft["preview_digest"] != preview_digest:
        raise ValueError("Review preview changed.")
    return _execute(draft, deepcopy(row.get("rubric")), lambda req: _ask(req, deadline))


def verify(row: dict, receipt: dict) -> None:
    """Rebuild the review without a clock, credentials or provider calls."""
    try:
        attempts = iter(receipt["attempts"])
        elapsed = 0

        def recorded(request):
            nonlocal elapsed
            attempt = next(attempts)
            tokens, latency = attempt["tokens"], attempt["latency_ms"]
            if (tokens is not None and (type(tokens) is not int or tokens < 0)
                    or type(latency) is not int or latency < 0 or type(attempt["called"]) is not bool):
                raise ValueError
            elapsed += latency
            if attempt["outcome"] != "deadline":
                if not attempt["called"] or elapsed >= _SECONDS * 1000:
                    raise ValueError
            elif not attempt["called"] and (tokens is not None or latency):
                raise ValueError
            if attempt["outcome"] == "selected":
                if not _valid(attempt["answer"], request):
                    raise ValueError
            elif (attempt["outcome"] not in ("invalid", "deadline", "interrupted", "provider_failure")
                  or attempt["answer"] is not None):
                raise ValueError
            return {k: attempt[k] for k in ("answer", "tokens", "latency_ms", "outcome", "called")}

        expected = _execute(preview(row, receipt["mode"]), row.get("rubric"), recorded)
        if canonical(receipt) != canonical(expected):
            raise ValueError
    except (LookupError, TypeError, ValueError, StopIteration):
        raise ValueError("Invalid review receipt.") from None
