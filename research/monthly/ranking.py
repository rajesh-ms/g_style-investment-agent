"""Cross-sectional scores for a frozen monthly roster."""

from math import isfinite
from random import Random

import numpy as np

from ..forecast import models_tree
from ..market_review import instant

_FEATURES = ("momentum", "recent", "volatility", "liquidity")


def settings() -> dict:
    policy = {"momentum": {"features": ["momentum"]}}
    for penalty in (.001, .01, .1):
        policy[f"ridge_{penalty}"] = dict(features=list(_FEATURES), penalty=penalty,
                                          loss="mse", penalize_intercept=False)
    for depth in (2, 3):
        for rounds in (50, 150):
            policy[f"tree_{depth}_{rounds}"] = dict(
                features=list(_FEATURES), loss="squared_error", initial="mean",
                depth=depth, rounds=rounds, rate=.05, bins=models_tree.BINS,
                edges="lower", min_leaf=models_tree.MIN_LEAF)
    return policy


def _finite(values):
    return all(type(v) in (int, float) and isfinite(v) for v in values)


def _percentiles(values):
    if not _finite(values):
        raise ValueError("expected finite monthly features")
    if len(values) == 1:
        return np.array([.5])
    ordered = np.sort(values)
    first = np.searchsorted(ordered, values)
    last = np.searchsorted(ordered, values, side="right") - 1
    return (first + last) / (2 * (len(values) - 1))


def _order(members, scores):
    rows = [dict(id=m["id"], score=float(s)) for m, s in zip(members, scores, strict=True)]
    return sorted(rows, key=lambda r: (-r["score"], r["id"]))


def _features(members):
    if len({m["id"] for m in members}) != len(members):
        raise ValueError("duplicate security ID")
    return np.column_stack([_percentiles([m[key] for m in members]) for key in _FEATURES])


def _training(snapshot, history, shuffle):
    cutoff = instant(snapshot["cutoff"])
    seen = set()
    for prior, outcome in sorted(history, key=lambda pair: pair[0]["cut"]):
        if prior["cut"] >= snapshot["cut"] or prior.get("end", "") > snapshot["cut"]:
            continue
        if not prior["complete"] or not outcome["complete"]:
            continue
        available = outcome["available_at"]
        if available is None or instant(available) > cutoff:
            continue
        cohort = sorted(prior["members"], key=lambda m: m["id"])
        returns = outcome["returns"]
        if returns.keys() != {m["id"] for m in cohort} or not _finite(returns.values()):
            continue
        # Equal rows per unique cut give both losses equal month weights.
        if len(cohort) != len(snapshot["members"]):
            raise ValueError("inconsistent completed cohort size")
        if prior["cut"] in seen:
            raise ValueError("duplicate completed cut")
        seen.add(prior["cut"])
        gross = np.array([returns[m["id"]] for m in cohort], dtype=float)
        excess = gross - gross.mean()
        if shuffle is not None:
            Random(f"{shuffle}:{prior['cut']}").shuffle(excess)
        yield _features(cohort), excess


def _fit(matrix, y, params):
    with np.errstate(over="raise", invalid="raise"):
        if "penalty" not in params:
            return models_tree.boost(matrix, y, depth=params["depth"],
                                     rounds=params["rounds"], rate=params["rate"])
        # Average ranks have mean .5 and each cohort's excess returns have mean 0.
        x = matrix[:len(y)] - .5
        regularizer = np.eye(x.shape[1]) * (len(y) * params["penalty"])
        weights = np.linalg.solve(x.T @ x + regularizer, x.T @ y)
        return (matrix[len(y):] - .5) @ weights


def rank(snapshot: dict, history: list, models: list[str], *, shuffle: int | None = None) -> dict:
    """Score full rosters. Only development callers may supply a label shuffle seed."""
    members = snapshot["members"]
    result = {name: [] for name in models}
    if not snapshot["complete"] or not members:
        return result
    current = _features(members)
    if "momentum" in models:
        result["momentum"] = _order(members, current[:, 0])
    fitted = [name for name in result if name != "momentum"]
    if not fitted or not history:
        return result

    training = list(_training(snapshot, history, shuffle))
    if not training:
        return result
    inputs, targets = zip(*training)
    matrix = np.vstack([*inputs, current])
    y = np.concatenate(targets)
    policy = settings()
    for name in fitted:
        try:
            scores = _fit(matrix, y, policy[name])
        except (np.linalg.LinAlgError, ArithmeticError):
            continue
        if np.isfinite(scores).all():
            result[name] = _order(members, scores)
    return result
