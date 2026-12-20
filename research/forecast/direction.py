"""Research-only rise probabilities and date-balanced paired Brier bounds."""

from collections import defaultdict
from math import log
from statistics import fmean

import numpy as np

from . import models

SCORES = ("blend", "raw", "capped", "factor")
RIDGE = .01


def _curve(x, y, test):
    # One standardized predictor. At a nonpositive score gradient the
    # constrained optimum is the intercept-only historical frequency.
    base, center, scale = y.mean(), x.mean(), x.std()
    if scale < 1e-10 or np.dot(x - center, y - base) <= 0:
        return np.full(len(test), base)
    x = (x - center) / scale
    intercept, slope = log(base / (1 - base)), 0.

    def logistic(values):
        return 1 / (1 + np.exp(-np.clip(intercept + slope * values, -40, 40)))

    for _ in range(30):
        p = logistic(x)
        w = p * (1 - p)
        h = (w*x).mean()
        gradient = [(p-y).mean(), ((p-y)*x).mean() + RIDGE*slope]
        if max(map(abs, gradient)) < 1e-9:
            return logistic((test-center)/scale)
        step = np.linalg.solve([[w.mean(), h], [h, (w*x*x).mean()+RIDGE]], gradient)
        intercept -= step[0]
        slope = max(0., slope - step[1])
    raise ArithmeticError("Rise curve failed to converge")


def window(history, traces):
    settled = [r for r in history if models._exact_endpoints(r)]
    prior = [r for r in settled if r.get("stages")]
    result = [{} for _ in traces]
    if not models._sufficient(prior, {r["end"] for r in prior}):
        return result
    y = np.array([r["actual"] > r["price"] for r in prior], dtype=float)
    positions = [i for i, t in enumerate(traces) if t]
    reference = fmean(r["actual"] > r["price"] for r in settled)
    for i in positions:
        result[i]["reference"] = reference
    for key in SCORES:
        x = np.array([r["stages"][key] for r in prior])
        test = np.array([traces[i][key] for i in positions])
        # A zero from exponential underflow has no finite log score.
        if (x <= 0).any():
            continue
        valid = test > 0
        try:
            p = _curve(np.log(x), y, np.log(test[valid]))
        except (ArithmeticError, np.linalg.LinAlgError):
            continue
        for i, value in zip(np.asarray(positions, dtype=int)[valid], p, strict=True):
            result[i][key] = float(value)
    return result


def complete(rise):
    return all(rise.get(k) is not None for k in ("reference", *SCORES))


def review(cases, key, *, suppress_singletons=False, matched_dates=()):
    """Bounds on possible completions, not a confidence interval."""
    periods = defaultdict(list)
    contributors = defaultdict(set)
    pending = unavailable = 0
    for r in cases:
        p, base = r["rise"].get(key), r["rise"].get("reference")
        if (p is None or base is None or not r.get("challenger_eligible", True)
                or r["status"] not in ("resolved", "pending")):
            unavailable += 1
            continue
        if suppress_singletons:
            group = r["status"]
            # Subtracting disclosed matched losses isolates any review-only rows.
            if group == "resolved" and r["cut"] in matched_dates and not complete(r["rise"]):
                group = "review_only"
            contributors[r["cut"], group].add(r["issuer"])
        if r["status"] == "pending":
            pending += 1
            outcomes = (0, 1)
        else:
            outcomes = (int(r["actual"] > r["price"]),)
        diff = [(p-y)**2 - (base-y)**2 for y in outcomes]
        periods[r["cut"]].append((min(diff), max(diff)))
    bounds = {cut: [fmean(column) for column in zip(*rows)] for cut, rows in periods.items()}
    lower = upper = None
    if not unavailable and bounds:
        lower, upper = (fmean(column) for column in zip(*bounds.values()))
    # Subtracting the two bounds isolates the pending contribution.
    for (cut, _), issuers in contributors.items():
        if len(issuers) < 2:
            bounds.pop(cut, None)
            lower = upper = None
    return dict(lower=lower, upper=upper, dates=bounds, pending=pending, unavailable=unavailable,
                investigate=lower is not None and lower > 0)
