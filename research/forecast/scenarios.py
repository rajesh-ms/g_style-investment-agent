"""Development-only distributions of unclipped closing-to-starting ratios."""

from collections import Counter

import numpy as np

from . import models, models_tree

TREES = 16
DEPTH = 3
SEED = 0


def _median(values, weights):
    index = np.searchsorted(np.cumsum(weights), weights.sum() / 2)
    return models._bounded(float(values[index]))


def distribution(gross, weights):
    """Change the action, never the outcome mass used for probability scores."""
    g, p = np.asarray(gross, dtype=float), np.asarray(weights, dtype=float)
    if (g.shape != p.shape or g.ndim != 1 or not np.isfinite(g).all() or not (g > 0).all()
            or not np.isfinite(p).all() or (p < 0).any() or not 0 < p.sum() < np.inf):
        raise ValueError("Invalid scenarios or probability weights.")
    order = np.argsort(g, kind="stable")
    order = order[p[order] > 0]
    g, p = g[order], p[order] / p.sum()
    inverse = p * (g[0] / g)
    inverse /= inverse.sum()
    largest = inverse.argmax()
    sensitivity = None
    if inverse[largest] > .5 and len(g) > 1:
        keep = np.arange(len(g)) != largest
        sensitivity = _median(g[keep], inverse[keep])
    # One half of E|G-G'| by cumulative mass instead of an n × n matrix.
    spread = np.dot(p * g, 2 * np.cumsum(p) - p - 1)
    return dict(gross=g.tolist(), mass=p.tolist(), spread=float(spread),
                median=_median(g, p), inverse=_median(g, inverse),
                rise=float(p[g > 1].sum()), severe=float(p[g <= .5].sum()),
                largest_inverse=float(inverse[largest]), without_dominant=sensitivity,
                effective_inverse=float(1 / np.dot(inverse, inverse)))


def loss(dist, actual):
    if not 0 < actual < np.inf:
        raise ValueError("A positive realized ratio is required.")
    distance = np.abs(np.asarray(dist["gross"]) - actual)
    return dict(crps=max(0., float(np.dot(dist["mass"], distance)) - dist["spread"]),
                brier=(dist["rise"] - (actual > 1))**2,
                severe_brier=(dist["severe"] - (actual <= .5))**2)


def _forest(matrix, gross, mass):
    """Bootstrap training indices and average conditional leaf distributions."""
    rng = np.random.default_rng(SEED)
    n = len(gross)
    columns = list(models_tree._buckets(matrix, n))
    weights = np.zeros((len(matrix) - n, n))

    def grow(train, test, depth):
        # Even an unvisited branch must consume the same training RNG draws.
        if depth and len(train) >= 2 * models_tree.MIN_LEAF and columns:
            selected = rng.choice(len(columns), max(1, int(len(columns)**.5)), replace=False)
            split = models_tree._split([columns[i] for i in selected], train, gross)
            if split is not None:
                a, b = split[train], split[test]
                grow(train[a], test[b], depth-1)
                grow(train[~a], test[~b], depth-1)
                return
        if len(test):
            counts = np.bincount(train, minlength=n) * mass
            weights[test - n] += counts / counts.sum()

    for _ in range(TREES):
        grow(rng.integers(n, size=n), np.arange(n, len(matrix)), DEPTH)
    return weights / TREES


def date_weights(rows):
    keys = [(r["end"], r["issuer"]) for r in rows]
    classes = Counter(keys)
    issuers = Counter(end for end, issuer in classes)
    return np.array([1 / (issuers[key[0]] * classes[key]) for key in keys])


def window(train, inputs):
    """Generate all distributions before looking up any of this date's outcomes."""
    history = [r for r in train if models._exact_endpoints(r)]
    counts = Counter(r["end"] for r in history)
    if not models._sufficient(history, counts):
        return [{} for _ in inputs]
    gross = np.array([r["actual"]/r["price"] for r in history])
    mass = date_weights(history)
    pool = distribution(gross, mass)
    values, missing = models._design(history + inputs, models._CORE, len(history))
    weights = _forest(np.column_stack((values, missing)), gross, mass)
    vols = np.array([r["features"].get("vol") for r in history], dtype=float)
    edges = np.nanquantile(vols, [.25, .5, .75]) if np.isfinite(vols).any() else []
    bins = np.searchsorted(edges, vols)
    results = []
    for row, w in zip(inputs, weights, strict=True):
        vol = row["features"].get("vol")
        local = np.isfinite(vols) & (bins == np.searchsorted(edges, vol)) if vol is not None else None
        bucket = pool
        if local is not None and local.any():
            bucket = distribution(gross[local], date_weights([history[i] for i in np.flatnonzero(local)]))
        results.append(dict(pool=pool, quartile=bucket, forest=distribution(gross, w)))
    return results
