"""Post-outcome diagnostics for a frozen monthly selection contest."""

from collections import defaultdict
from datetime import date
from math import isfinite, prod, sqrt
from statistics import correlation, covariance, fmean, stdev, variance

import numpy as np

_EPS = 1e-15  # Subtraction of decimal returns can put an exact tie just over the gate.
_INITIAL_EQUITY = 100_000


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _mean(values):
    return fmean(values) if values and all(map(_number, values)) else None


def quality(ranking: list, members: list, returns: dict, top: int) -> dict:
    caps = {m["id"]: m.get("market_cap") for m in members}
    ids = [r["id"] for r in ranking]
    scores = [r.get("score") for r in ranking]
    paired = {i for i, s in zip(ids, scores)
              if i in caps and _number(s) and _number(returns.get(i))}
    coverage = len(paired) / len(members) if members else None
    if coverage != 1 or len(ids) != len(members):
        return dict(rho=None, deciles=[None] * 10, top_return=None,
                    value_weight_return=None, coverage=coverage)
    outcomes = [returns[i] for i in ids]
    groups = [[] for _ in range(10)]
    for i, value in enumerate(outcomes):
        groups[i * 10 // len(ids)].append(value)
    rho = weighted = None
    if len(set(scores)) > 1 and len(set(outcomes)) > 1:
        rho = correlation(scores, outcomes, method="ranked")
    if all(_number(v) and v > 0 for v in caps.values()):
        weighted = fmean(outcomes, [caps[i] for i in ids])
    return dict(rho=rho,
                deciles=[fmean(group) if group else None for group in groups],
                top_return=fmean(outcomes[:top]) if 0 < top <= len(ids) else None,
                value_weight_return=weighted,
                coverage=coverage)


def _date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _consecutive(periods):
    previous = None
    for p in periods:
        cut = _date(p.get("cut"))
        if not cut:
            return False
        month = cut.year * 12 + cut.month
        if previous is not None and month != previous + 1:
            return False
        previous = month
    return bool(periods)


def _settled(periods):
    return all(p.get("complete") is True and _number(p.get("net_return"))
               and p["net_return"] >= -1 for p in periods)


def _path(periods, starting_equity=_INITIAL_EQUITY):
    unavailable = dict(max_drawdown=None, recovery_days=None, annual=None)
    peak = year_start = equity = starting_equity
    annual = {}
    worst = 0.
    trough = recovery = None
    previous = date.min
    for period in periods:
        if not period.get("daily"):
            return unavailable
        for mark in period["daily"]:
            day = _date(mark.get("session"))
            if not day or day <= previous or not _number(mark.get("equity")) or mark["equity"] < 0:
                return unavailable
            previous = day
            year = str(day.year)
            if year not in annual:
                year_start = equity
            equity = mark["equity"]
            annual[year] = equity / year_start - 1 if year_start else None
            if equity >= peak:
                if trough and recovery is None:
                    recovery = (day - trough).days
                peak = equity
            loss = (peak - equity) / peak
            if loss > worst:
                worst, trough, recovery = loss, day, None
    return dict(max_drawdown=worst, recovery_days=recovery, annual=annual)


def _ranking_summary(periods):
    scores = [p.get("quality") or {} for p in periods]
    rho = [q.get("rho") for q in scores]
    mean = _mean(rho)
    buckets = [q.get("deciles") or [None] * 10 for q in scores]
    return dict(mean_rho=mean, sd_rho=stdev(rho) if mean is not None and len(rho) > 1 else None,
                positive_fraction=fmean(r > 0 for r in rho) if mean is not None else None,
                deciles=[_mean(group) for group in zip(*buckets)] if buckets else [None] * 10,
                **{key: _mean([q.get(key) for q in scores])
                   for key in ("top_return", "value_weight_return", "coverage")})


def _concentration(periods):
    sector = contributor = None
    if all(p.get("sectors") is not None for p in periods):
        weights = [w for p in periods for w in p["sectors"].values()]
        if weights and all(map(_number, weights)):
            sector = max(weights)
    if all(p.get("contributions") is not None for p in periods):
        pnl = defaultdict(float)
        for p in periods:
            for name, dollars in p["contributions"].items():
                if not _number(dollars):
                    return dict(sector_concentration=sector, contributor_concentration=None)
                pnl[name] += dollars
        magnitude = [abs(value) for value in pnl.values()]
        total = sum(magnitude)
        if total:
            contributor = max(magnitude) / total
    return dict(sector_concentration=sector, contributor_concentration=contributor)


def summary(periods: list, *, starting_equity: float = _INITIAL_EQUITY) -> dict:
    consecutive = _consecutive(periods)
    if (not consecutive or not _settled(periods)
            or not _number(starting_equity) or starting_equity <= 0):
        return dict(total_return=None, cagr=None, volatility=None, sharpe=None,
                    beta=None, worst_month=None, max_drawdown=None, recovery_days=None,
                    annual=None, **_ranking_summary(periods if consecutive else []),
                    **_concentration([]))
    net = [p["net_return"] for p in periods]
    index = [p.get("index_return") for p in periods]
    growth = prod(1 + r for r in net)
    vol = stdev(net) * sqrt(12) if len(net) > 1 else None
    beta = None
    if all(map(_number, index)) and len(set(index)) > 1:
        beta = covariance(net, index) / variance(index)
    return dict(total_return=growth - 1, cagr=growth ** (12 / len(net)) - 1,
                volatility=vol, sharpe=fmean(net) * 12 / vol if vol else None,
                beta=beta, worst_month=min(net), **_path(periods, starting_equity),
                **_ranking_summary(periods), **_concentration(periods))


def _interval(gains, length):
    n = len(gains)
    if n < 2 * length:
        return None
    blocks = np.lib.stride_tricks.sliding_window_view(gains, length)
    full, tail = divmod(n, length)
    rng = np.random.default_rng(22)
    starts = rng.integers(len(blocks), size=(10_000, full + bool(tail)))
    totals = blocks.sum(axis=1)[starts[:, :full]].sum(axis=1)
    if tail:
        totals += blocks[starts[:, -1], :tail].sum(axis=1)
    return np.percentile(totals / n, [2.5, 97.5]).tolist()


def judge(candidate: list, simpler: list, benchmark: list, stresses: dict, *,
          invalid: bool = False) -> dict:
    result = dict(verdict="inconclusive", reason="Incomplete or unpaired months",
                  mean_gain=None, mean_excess=None, intervals=dict.fromkeys(("3", "6", "12")),
                  regimes=dict.fromkeys(("positive", "nonpositive")))
    if invalid:
        return result | dict(verdict="invalid", reason="Contest failed integrity checks")
    accounts = (candidate, simpler, benchmark)
    if not _consecutive(candidate) or not all(map(_settled, accounts)):
        return result
    cuts = [p["cut"] for p in candidate]
    if any([p.get("cut") for p in rows] != cuts for rows in (simpler, benchmark)):
        return result
    gains = [c["net_return"] - s["net_return"] for c, s in zip(candidate, simpler)]
    excess = [c["net_return"] - b["net_return"] for c, b in zip(candidate, benchmark)]
    groups = [p.get("regime") for p in candidate]
    for regime in result["regimes"]:
        result["regimes"][regime] = _mean([g for g, r in zip(gains, groups) if r == regime])
    result.update(mean_gain=fmean(gains), mean_excess=fmean(excess),
                  intervals={str(k): _interval(gains, k) for k in (3, 6, 12)})
    if result["mean_gain"] <= .0005 + _EPS:
        return result | dict(verdict="reject", reason="Gain over simpler rule at most 5 bp")
    if result["mean_excess"] <= 0:
        return result | dict(verdict="reject", reason="No positive excess over equal weight")
    drawdown = _path(candidate)["max_drawdown"]
    baseline = _path(simpler)["max_drawdown"]
    if drawdown is None or baseline is None:
        return result | dict(reason="Missing daily drawdown evidence")
    if drawdown - baseline > .05 + _EPS:
        return result | dict(verdict="reject", reason="Extra drawdown exceeds 5 percentage points")
    for length, bounds in result["intervals"].items():
        if bounds is None or bounds[0] <= .0005 + _EPS:
            return result | dict(reason=f"{length}-month lower bound missing or at most 5 bp")
    if any(r not in result["regimes"] for r in groups):
        return result | dict(reason="Missing index regime")
    for regime, mean in result["regimes"].items():
        if mean is None or mean <= 0:
            return result | dict(reason=f"Missing or nonpositive gain in {regime} regime")
    for name in ("double_cost", "delay"):
        if not _number(stresses.get(name)) or stresses[name] <= 0:
            return result | dict(reason=f"Missing or nonpositive gain under {name}")
    if any((p.get("quality") or {}).get("coverage", 1) != 1 for rows in accounts for p in rows):
        return result | dict(reason="Incomplete original cohort")
    return result | dict(verdict="paper", reason="Eligible for paper observation only")
