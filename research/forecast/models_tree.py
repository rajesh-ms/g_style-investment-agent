"""Deterministic least-squares boosting on training-quantile histograms."""

import numpy as np

ROUNDS = 16
RATE = .15
DEPTH = 2
BINS = 32
MIN_LEAF = 2


def _buckets(matrix, n):
    # Feature-major layout keeps each histogram contiguous. Ignore constants.
    levels = np.arange(1, BINS) / BINS
    for column in matrix.T:
        train = column[:n]
        if train.min() == train.max():
            continue
        edges = np.unique(np.quantile(train, levels, method="lower"))
        yield np.searchsorted(edges, column, side="left")


def _split(columns, rows, residual):
    """Maximize the reduction in SSE across every valid feature/threshold."""
    target = residual[rows]
    total = target.sum()
    indices = [column[rows] for column in columns]
    counts = np.cumsum([np.bincount(ix, minlength=BINS) for ix in indices], axis=1)
    sums = np.cumsum([np.bincount(ix, target, minlength=BINS) for ix in indices], axis=1)
    right = len(rows) - counts
    valid = (counts >= MIN_LEAF) & (right >= MIN_LEAF)
    gain = np.zeros_like(sums)
    # Between-group sum of squares: n * (left_sum - left_n * mean)^2 / (L * R).
    np.divide(len(rows) * (sums - counts * (total / len(rows))) ** 2,
              counts * right, where=valid, out=gain)
    feature, threshold = np.unravel_index(gain.argmax(), gain.shape)
    if gain[feature, threshold] > 0:
        return columns[feature] <= threshold
    return None


def boost(matrix, y, *, depth=DEPTH, rounds=ROUNDS, rate=RATE):
    """Fit residual trees and route the held-out batch through the same splits."""
    n = len(y)
    columns = list(_buckets(matrix, n))
    fitted = np.full(len(matrix), y.mean())
    all_rows = np.arange(len(matrix))

    def grow(rows, level, residual):
        train = rows[rows < n]
        if level < depth and len(train) >= 2 * MIN_LEAF and columns:
            split = _split(columns, train, residual)
            if split is not None:
                left = split[rows]
                grow(rows[left], level + 1, residual)
                grow(rows[~left], level + 1, residual)
                return
        fitted[rows] += rate * residual[train].mean()

    for _ in range(rounds):
        grow(all_rows, 0, y - fitted[:n])
    return fitted[n:]
