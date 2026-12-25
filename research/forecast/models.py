"""Quarterly forecasts. Fit on prior returns, report prices in starting units."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from math import exp, isfinite, log, sqrt
from platform import python_version
from statistics import fmean, median

import numpy as np

from ..market_calendar import MarketError, day, sessions
from ..market_review import instant
from . import dates, models_tree

CONTROLS = ("flat", "technical", "sec", "combined")
_TECH = ("mom", "trend", "long", "vol", "rsi")
_SEC = ("growth", "margin", "capital", "roa", "flow", "liquidity")
_CORE = _TECH + _SEC
_FAMILIES = ("fund", "tech", "macro", "text")
_LAGS = ("lag1", "lag2", "lag3", "lag4")
_WEIGHTS = {"flat": .5, "expanded": 1 / 6, "tree": 1 / 6, "ar": 1 / 6}
_PENALTY = .08
_LABEL_CAP = .65
_POINT_CAP = .35
_CLIP = (.025, .975)
_SCALE_FLOOR = .00001
_MIN_CASES = 20
_MIN_DATES = 4
_BANDS = (.1, .5, .9)
_MIN_AR = 2
BLEND_COMPONENTS = ("expanded", "tree", "ar")
DEVELOPMENT = ("incumbent", "protected", "half", "after_cap", *("omit_" + k for k in BLEND_COMPONENTS))
WINDOW_ARMS = ("recent", "window_midpoint", "feedback", "historical_bias")
RECENT_DATES = 4
_VOL_POWER = .75
_VOL_MIN = .001


def volatility_discount(volatility, reference, sessions):
    """The supplied-blend estimator; no alternative model for missing volatility."""
    if type(sessions) is not int or sessions <= 0:
        raise ValueError("Expected a positive number of trading sessions.")
    for value in (reference, volatility):
        if value is not None and (type(value) not in (float, int) or not isfinite(value) or value < 0):
            raise ValueError("Expected a finite, nonnegative volatility.")
    if volatility is None:
        return 1.
    if reference is None:
        raise ValueError("No settled volatility reference.")
    if volatility <= reference:
        return 1.
    if volatility > 1e154:
        return 0.  # Even the smallest representable excess here underflows exp.
    return exp(-1.5 * (volatility**2 - reference**2) * sessions / 252)


def discount_points(price, blend, factor):
    """Compare discount placement on exactly the same supplied blend."""
    if (any(type(x) not in (int, float) or not isfinite(x) for x in (price, blend, factor))
            or price <= 0 or blend <= 0 or not 0 <= factor <= 1
            or abs(blend / price - 1) > _POINT_CAP / 2 + 1e-12):
        raise ValueError("Invalid starting price, blend or discount.")

    incumbent = _bounded(blend * factor, price)
    return dict(incumbent=incumbent, protected=_bounded(price / 2 + factor * (blend - price / 2), price),
                half=_bounded(blend * ((1 + factor) / 2), price), after_cap=blend / 2 + incumbent / 2)


def manifest(*, development=False) -> dict:
    """Return the immutable policy as a fresh JSON value, separate from run data."""
    arms = {
        "flat": {"return": 0},
        "technical": {"ridge": list(_TECH)},
        "sec": {"ridge": list(_SEC)},
        "combined": {"ridge": list(_CORE)},
        "expanded": {"ridge": "combined", "add_prefixes": [f + "_" for f in _FAMILIES]},
        "tree": dict(features="expanded", loss="squared_error", initial="mean",
                     rounds=models_tree.ROUNDS, rate=models_tree.RATE, depth=models_tree.DEPTH,
                     bins=models_tree.BINS, edges="lower", min_leaf=models_tree.MIN_LEAF),
        "ar": dict(ridge=list(_LAGS), complete_cases=True, min_train=_MIN_AR),
        "corrected": {"scale": "combined times mean pooled actual/combined", "floor": "calibration"},
        "blend": {"weights": _WEIGHTS.copy(), "require_all": True},
    }
    for family in _FAMILIES:
        arms["plus_" + family] = dict(ridge="combined", add_prefix=family + "_")
        arms["without_" + family] = dict(ridge="expanded", drop_prefix=family + "_")
    if development:
        arms.update(
            incumbent=dict(version="c264ccc", reference="median settled exact volatility",
                           factor="exp(-1.5 * excess variance * sessions / 252)", missing_vol=1),
            protected=dict(discount="active half only"),
            half=dict(discount="arithmetic midpoint before cap"),
            after_cap=dict(discount="arithmetic midpoint after cap"),
        )
        for name in BLEND_COMPONENTS:
            arms["omit_" + name] = dict(omit=name, flat=.5, remaining=.25, require_full_blend=True)
        arms.update(recent=dict(last_dates=RECENT_DATES, reference="expanding"),
                    window_midpoint=dict(points=["recent", "incumbent"]),
                    feedback=dict(lag=2, fraction=.5, missing=0),
                    historical_bias=dict(pool="date means", fraction=.5, missing_lag=0),
                    scaled=dict(point="blend", residual="log(actual/point) / unit", missing_vol="withhold",
                                unit=dict(volatility_power=_VOL_POWER, minimum=_VOL_MIN, times="sqrt(sessions / 252)")))
    return dict(
        version=2 if development else 1, python=python_version(), numpy=np.__version__, device="cpu", seed=None,
        models=arms, label_cap=_LABEL_CAP, point_return_cap=_POINT_CAP,
        preprocessing=dict(impute="median", clip=list(_CLIP), ddof=0,
                           scale_floor=_SCALE_FLOOR, missing_flags="unscaled"),
        ridge=dict(penalty_per_row=_PENALTY, penalize_intercept=False),
        calibration=dict(pool="settled out-of-sample by model", residual="actual/point",
                         min_cases=_MIN_CASES, min_target_dates=_MIN_DATES,
                         quantiles=list(_BANDS), method="linear", up="strictly above close"),
    )


def _design(rows, fields, n):
    raw = np.asarray([[row["features"].get(key) for key in fields] for row in rows],
                     dtype=float)
    # A column with no training values cannot inform even the missing flag.
    raw[:, np.isnan(raw[:n]).all(axis=0)] = 0
    missing = np.isnan(raw)
    center = np.nanmedian(raw[:n], axis=0)
    low, high = np.nanquantile(raw[:n], _CLIP, axis=0)
    clean = np.clip(np.where(missing, center, raw), low, high)
    scale = np.maximum(clean[:n].std(axis=0), _SCALE_FLOOR)
    return (clean - clean[:n].mean(axis=0)) / scale, missing


def _ridge(values, missing, y):
    # Column selection can otherwise change BLAS reduction order versus the pilot.
    design = np.ascontiguousarray(np.column_stack((values, missing, np.ones(len(values)))))
    x = design[:len(y)]
    penalty = np.eye(design.shape[1]) * len(y) * _PENALTY
    penalty[-1, -1] = 0
    weights = np.linalg.solve(x.T @ x + penalty, x.T @ y)
    if not np.isfinite(weights).all():
        raise FloatingPointError("Nonfinite ridge weights")
    return np.clip(design[len(y):] @ weights, -_POINT_CAP, _POINT_CAP)


def _unit(row):
    """One stock's typical quarterly move. The power keeps extreme volatility from being taken at face value."""
    vol = row["features"].get("vol")
    # A price that never moved says nothing about the next move, and dividing by it would swamp the pool.
    return None if vol is None or vol < _VOL_MIN else vol**_VOL_POWER * sqrt(_horizon(row["cut"]) / 252)


def _sample(history, name, *, scaled=False):
    """Past actual/point ratios, or their logs in units of each stock's own typical move."""
    ratios, dates = [], set()
    for case in history:
        point = case["predictions"].get(name, {}).get("point")
        if point and point > 0 and case.get("actual") and case["actual"] > 0:
            ratio = case["actual"] / point
            if isfinite(ratio) and ratio > 0:
                if scaled:
                    if (unit := _unit(case)) is None:
                        continue
                    ratio = log(ratio) / unit
                ratios.append(ratio)
                dates.add(case["end"])
    return np.sort(ratios), dates


def _sufficient(ratios, dates):
    return len(ratios) >= _MIN_CASES and len(dates) >= _MIN_DATES


def _direction(point, price):
    return "up" if point > price else "down" if point < price else "flat"


def _calibrate(prices, points, sample, units=None):
    """Units mark a sample of scaled logs; without them it holds plain ratios."""
    ratios, dates = sample
    n = len(ratios)
    results = [dict(point=float(point), direction=_direction(point, price),
                    probability=None, probability_call=None,
                    bear=None, base=None, bull=None, n=n, reason="Insufficient pooled calibration history")
               for price, point in zip(prices, points, strict=True)]
    if not _sufficient(ratios, dates):
        return results
    marks, level = np.quantile(ratios, _BANDS), prices / points
    with np.errstate(over="ignore"):
        if units is not None:
            marks, level = np.exp(units[:, None] * marks), np.log(level) / units
        bands = points[:, None] * marks
    up = (n - np.searchsorted(ratios, level, side="right")) / n
    for result, p, band in zip(results, up.tolist(), bands.tolist(), strict=True):
        low, mid, high = [v if isfinite(v) and v > 0 else None for v in band]
        reason = "Band outside price range" if None in (low, mid, high) else None
        result.update(probability=p, probability_call="up" if p > .5 else "down",
                      bear=low, base=mid, bull=high, reason=reason)
    return results


@dataclass(frozen=True)
class _Unavailable:
    reason: str
    failed: bool = False


def _fit(function, *args) -> np.ndarray | _Unavailable:
    """A numerical failure is local to one arm and its dependants."""
    try:
        return function(*args)
    except (np.linalg.LinAlgError, ArithmeticError):
        return _Unavailable("Numerical fit failed", failed=True)


def _ridge_arms(fields, values, missing, y, controls_only):
    def fit(keys):
        cols = [fields.index(key) for key in keys]
        return _fit(_ridge, values[:, cols], missing[:, cols], y)

    arms = dict(technical=fit(_TECH), sec=fit(_SEC), combined=fit(_CORE))
    if controls_only:
        return arms
    arms["expanded"] = fit(fields)
    for family in _FAMILIES:
        added = tuple(key for key in fields if key.startswith(family + "_"))
        gap = _Unavailable("No training evidence for this family")
        arms["plus_" + family] = fit(_CORE + added) if added else gap
        arms["without_" + family] = fit([key for key in fields if key not in added]) if added else gap
    return arms


def _withheld(reason: str, *, failed: bool = False):
    result = dict(point=None, direction=None, probability=None, probability_call=None,
                  bear=None, base=None, bull=None, n=0, reason=reason)
    if failed:
        result["failed"] = True
    return result


def verify_prediction(name, price, result):
    """Check a saved model output without fitting or recalibrating it."""
    point, probability, n = result["point"], result["probability"], result["n"]
    reason = result["reason"]
    if type(n) is not int or n < 0 or (reason is not None and not reason.strip()):
        raise ValueError("Invalid calibration count or reason.")
    if "failed" in result and (result["failed"] is not True or point is not None):
        raise ValueError("Invalid forecast failure.")
    expected = _withheld(reason, failed="failed" in result)
    if point is None:
        if reason is None or result != expected:
            raise ValueError("Invalid withheld forecast.")
        return
    cap = 0 if name == "flat" else _POINT_CAP
    if (type(point) not in (int, float) or point <= 0
            or not price * (1 - cap) <= point <= price * (1 + cap)):
        raise ValueError("Invalid forecast point.")
    expected.update(point=point, direction=_direction(point, price), n=n)
    if probability is not None:
        if type(probability) not in (int, float) or not 0 <= probability <= 1 or n < _MIN_CASES:
            raise ValueError("Invalid forecast probability.")
        bands = [result[k] for k in ("bear", "base", "bull") if result[k] is not None]
        if (any(type(v) not in (int, float) or v <= 0 for v in bands)
                or bands != sorted(bands) or (len(bands) == 3) != (reason is None)):
            raise ValueError("Invalid forecast bands.")
        expected.update(probability=probability, probability_call="up" if probability > .5 else "down",
                        bear=result["bear"], base=result["base"], bull=result["bull"])
    elif reason is None:
        raise ValueError("Missing calibration reason.")
    if result != expected:
        raise ValueError("Inconsistent forecast output.")


def _complete(row):
    return all(row["features"].get(k) is not None for k in _LAGS)


def _ar(prior, test, y):
    out = np.full(len(test), np.nan)
    if len(prior) >= _MIN_AR:
        ready = [_complete(row) for row in test]
        rows = prior + [row for row, ok in zip(test, ready) if ok]
        values, missing = _design(rows, _LAGS, len(prior))
        out[ready] = _ridge(values, missing, y)
    return out


def _bounds(n=0, ends=()):
    return dict(training=n, earliest=min(ends, default=None), latest=max(ends, default=None))


def _forecast_cut(train, test, history, details, controls_only=False):
    prices = np.array([row["price"] for row in test], dtype=float)
    if not train:
        flat = _calibrate(prices, prices, _sample(history, "flat"))
        names = CONTROLS if controls_only else manifest()["models"]
        return [{name: result if name == "flat" else _withheld("No settled training window")
                 for name in names} for result in flat]
    y = np.clip([row["y"] for row in train], -_LABEL_CAP, _LABEL_CAP)
    prefixes = tuple(f + "_" for f in _FAMILIES)
    extra = set() if controls_only else {
        key for row in train for key, value in row["features"].items()
        if value is not None and key.startswith(prefixes)}
    fields = _CORE + tuple(sorted(extra))
    values, missing = _design(train + test, fields, len(train))
    returns = {"flat": np.zeros(len(test)), **_ridge_arms(fields, values, missing, y, controls_only)}
    combined = _sample(history, "combined")
    if not controls_only:
        tree = _fit(models_tree.boost, np.column_stack((values, missing)), y)
        returns["tree"] = tree if isinstance(tree, _Unavailable) else np.clip(tree, -_POINT_CAP, _POINT_CAP)
        keep = [_complete(row) for row in train]
        prior = [row for row, ok in zip(train, keep) if ok]
        returns["ar"] = _fit(_ar, prior, test, y[keep])
        gaps = [returns[name] for name in _WEIGHTS if isinstance(returns[name], _Unavailable)]
        if gaps:
            returns["blend"] = _Unavailable("Blend component unavailable", failed=any(g.failed for g in gaps))
        else:
            returns["blend"] = sum(weight * returns[name] for name, weight in _WEIGHTS.items())
        if isinstance(returns["combined"], _Unavailable):
            returns["corrected"] = _Unavailable("Combined fit unavailable", failed=returns["combined"].failed)
        elif _sufficient(*combined):
            corrected = (1 + returns["combined"]) * combined[0].mean() - 1
            returns["corrected"] = np.clip(corrected, -_POINT_CAP, _POINT_CAP)
        else:
            returns["corrected"] = _Unavailable("Insufficient settled combined predictions")
    if details is not None:
        fitted = _bounds(len(train), [r["end"] for r in train])
        for name, arm in returns.items():
            if isinstance(arm, _Unavailable) or name in ("flat", "blend"):
                details[name] = _bounds()
            elif name == "ar":
                if len(prior) >= _MIN_AR:
                    details[name] = _bounds(len(prior), [r["end"] for r in prior])
            elif name == "corrected":
                details[name] = _bounds(len(combined[0]), combined[1])
            else:
                details[name] = fitted.copy()
    results = [{} for _ in test]
    for name, arm in returns.items():
        if isinstance(arm, _Unavailable):
            for row in results:
                row[name] = _withheld(arm.reason, failed=arm.failed)
            continue
        with np.errstate(over="ignore"):
            points = prices * (1 + arm)
        valid = np.isfinite(points) & (points > 0)
        sample = combined if name == "combined" else _sample(history, name)
        supported = iter(_calibrate(prices[valid], points[valid], sample))
        for row, ok, value in zip(results, valid, arm):
            if ok:
                row[name] = next(supported)
            elif np.isnan(value) and name in ("ar", "blend"):
                row[name] = _withheld("Incomplete monthly lag history")
            else:
                row[name] = _withheld("Point outside price range", failed=True)
    return results


def settled_window(train, history, cut):
    """Use the same strict boundary for fit labels and out-of-sample residuals."""
    cutoff = instant(dates.window(cut)["cutoff"])

    def settled(row):
        available = row.get("available_at")
        replaced = row.get("superseded_at")
        return (row["end"] < cut and (available is None or instant(available) < cutoff)
                and (replaced is None or instant(replaced) >= cutoff))

    eligible = [r for r in train if settled(r) and r.get("y") is not None and not r.get("reason")]
    past = [r for r in history if settled(r) and r.get("status", "resolved") == "resolved"]
    return eligible, past


def start_gap(row):
    if row.get("reason"):
        return row["reason"]
    price = row["price"]
    if type(price) not in (int, float) or not isfinite(price) or price <= 0:
        return "No eligible starting close"
    return None


def challenger_gap(row, outcome=None):
    """An absent observation-date field denotes a scheduled close."""
    if "observed_cut" in row and row["observed_cut"] != row.get("cut"):
        return "No scheduled starting close"
    if outcome and outcome.get("observed_end", row["end"]) != row["end"]:
        return "No scheduled target close"
    return None


def _exact_endpoints(row):
    return row.get("challenger_eligible", True) and not challenger_gap(row, row)


@lru_cache(maxsize=128)
def _horizon(cut):
    return len(sessions(day(cut) + timedelta(days=1), day(dates.window(cut)["end"])))


def training_support(rows, weights, *, cap, minimum):
    """Screen unclipped issuer concentration; a weight cap cannot create evidence."""
    before, after, dates_seen = defaultdict(float), defaultdict(float), set()
    if not isfinite(cap) or cap <= 0 or type(minimum) is not int or minimum < 1:
        raise ValueError("Invalid training support policy.")
    for row, w in zip(rows, weights, strict=True):
        if not isfinite(w) or w < 0:
            raise ValueError("Invalid training weight.")
        if w:
            issuer = row.get("issuer", row["symbol"])
            dates_seen.add(row["end"])
            before[issuer] += w
            after[issuer] += min(w, cap)

    def concentration(totals):
        mass = sum(totals.values())
        return dict(effective=mass**2 / sum(w*w for w in totals.values()) if mass else 0,
                    largest=max(totals.values()) / mass if mass else None)

    raw = concentration(before)
    return dict(dates=len(dates_seen), before=raw, after=concentration(after),
                supported=len(dates_seen) >= _MIN_DATES and raw["effective"] >= minimum)


def _feedback(cut, prior):
    d = day(cut)
    try:
        lag = dates.signal(d.year - (d.month <= 6), d.month + 6 if d.month <= 6 else d.month - 6)
    except MarketError:
        return None, None, None
    misses = defaultdict(list)
    for case in prior:
        point = case["predictions"]["incumbent"]["point"]
        if point is not None:
            misses[case["cut"]].append((case["actual"] - point) / case["price"])
    if lag not in misses:
        return lag, None, None
    return lag, fmean(misses[lag]), fmean(fmean(group) for group in misses.values())


def _scaled_ranges(inputs, history, forecasts):
    """Keep each blend price and size its range by that stock's own volatility."""
    sample = _sample(history, "blend", scaled=True)
    ready = []
    for row, predictions in zip(inputs, forecasts, strict=True):
        blend, unit = predictions["blend"], _unit(row)
        if blend["point"] is None:
            predictions["scaled"] = _withheld(blend["reason"], failed=bool(blend.get("failed")))
        elif unit is None:
            predictions["scaled"] = _withheld("No usable volatility reading")
        else:
            ready.append((predictions, row["price"], blend["point"], unit))
    if ready:
        targets, *columns = zip(*ready)
        prices, points, units = (np.array(c, dtype=float) for c in columns)
        for predictions, result in zip(targets, _calibrate(prices, points, sample, units), strict=True):
            predictions["scaled"] = result
    return len(sample[0]) if ready else 0


def development_window(train, inputs, history, forecasts, details):
    """Add research points after the strict fit, before any outcome join."""
    exact = [r for r in train if _exact_endpoints(r)]
    clean = [r for r in exact if r["features"].get("vol") is not None]
    for row in inputs:
        vol = row["features"].get("vol")
        if vol is not None and (type(vol) not in (int, float) or not isfinite(vol) or vol < 0):
            raise ValueError("Invalid annualized volatility.")
    reference = median(r["features"]["vol"] for r in clean) if clean else None
    prior = [r for r in history if _exact_endpoints(r)]
    lag, lag_error, bias = _feedback(inputs[0]["cut"], prior)
    recent_dates = sorted({r["end"] for r in exact})[-RECENT_DATES:]
    recent_train = [r for r in exact if r["end"] in recent_dates]
    recent = forecasts
    if len(recent_train) < len(exact):
        recent, _ = forecast_window(recent_train, inputs, prior)
    traces, positions, prices = [], [], []
    values = {name: [] for name in (*DEVELOPMENT, *WINDOW_ARMS)}
    for index, (row, predictions) in enumerate(zip(inputs, forecasts, strict=True)):
        blend = predictions["blend"]
        vol = row["features"].get("vol")
        if blend["point"] is None or (reference is None and vol is not None):
            reason = blend["reason"] if blend["point"] is None else "No settled volatility reference"
            predictions.update({k: _withheld(reason, failed=bool(blend.get("failed"))) for k in values})
            traces.append(None)
            continue
        if any(predictions[key]["point"] is None for key in BLEND_COMPONENTS):
            predictions.update({k: _withheld("Active component price unavailable", failed=True)
                                for k in values})
            traces.append(None)
            continue
        price, point = row["price"], blend["point"]
        horizon = _horizon(row["cut"])
        factor = volatility_discount(vol, reference, horizon)
        amounts = discount_points(price, point, factor)
        components = {k: predictions[k]["point"] / price - 1 for k in BLEND_COMPONENTS}
        omissions = {}
        for key in BLEND_COMPONENTS:
            ratio = 1 + sum(r for k, r in components.items() if k != key) / 4
            omissions[key] = ratio * factor
            amounts["omit_" + key] = price * _bounded(ratio * factor)
        raw = point * factor / price
        recent_point = recent[index]["blend"]["point"]
        amounts["recent"] = (discount_points(price, recent_point, factor)["incumbent"]
                             if recent_point is not None else None)
        amounts["window_midpoint"] = (amounts["incumbent"]/2 + amounts["recent"]/2
                                      if amounts["recent"] is not None else None)
        for arm, error in (("feedback", lag_error), ("historical_bias", bias)):
            amounts[arm] = amounts["incumbent"] if error is None else price * _bounded(raw + error / 2)
        traces.append(dict(reference=reference, volatility=vol, sessions=horizon,
                           blend=point / price, factor=factor, raw=raw, capped=_bounded(raw),
                           components=components, omitted_raw=omissions, lag_cut=lag,
                           lag_error=lag_error, historical_error=bias))
        positions.append(index)
        prices.append(price)
        for name, amount in amounts.items():
            values[name].append(amount)
    for name, points in values.items():
        sample = _sample(prior, name)
        valid = np.array([v is not None for v in points], dtype=bool)
        calibrated = iter(_calibrate(np.asarray(prices)[valid], np.asarray(points, dtype=float)[valid], sample))
        for index, ok in zip(positions, valid, strict=True):
            forecasts[index][name] = next(calibrated) if ok else _withheld("Recent blend unavailable")
        if details is not None:
            used = recent_train if name == "recent" else exact
            if not valid.any():
                details[name] = dict(_bounds(), calibration=0)
            else:
                details[name] = dict(_bounds(len(used), [r["end"] for r in used]), calibration=len(sample[0]))
    support = _scaled_ranges(inputs, prior, forecasts)
    if details is not None:
        details["scaled"] = dict(_bounds(), calibration=support)
    return traces


def _bounded(point, start=1.):
    return max(start * (1 - _POINT_CAP), min(start * (1 + _POINT_CAP), point))


def forecast_window(train, test, history, *, details=None):
    """Fit a settled window, keeping strict combined points for later correction."""
    valid, exact = [], []
    results = [None] * len(test)
    strict = [None] * len(test)
    for i, row in enumerate(test):
        if reason := start_gap(row):
            results[i] = {name: _withheld(reason) for name in manifest()["models"]}
        else:
            valid.append(i)
            if not challenger_gap(row):
                exact.append(i)
    if details is not None:
        details.update({name: dict(_bounds(), calibration=0) for name in manifest()["models"]})
    if not valid:
        return results, strict

    clean = [r for r in train if _exact_endpoints(r)]
    past = [dict(c, predictions=c.get("strict_predictions", c["predictions"]))
            for c in history if _exact_endpoints(c)]
    if exact:
        fitted = _forecast_cut(clean, [test[i] for i in exact], past, details)
        for i, forecast in zip(exact, fitted, strict=True):
            strict[i] = results[i] = forecast
    if len(clean) != len(train) or len(past) != len(history) or valid != exact:
        controls = _forecast_cut(train, [test[i] for i in valid], history, details, controls_only=True)
        for i, control in zip(valid, controls, strict=True):
            candidates = strict[i]
            if candidates is None:
                gap = challenger_gap(test[i])
                candidates = {name: _withheld(gap) for name in manifest()["models"]}
            results[i] = {name: control[name] if name in CONTROLS else result
                          for name, result in candidates.items()}
    if details is not None:
        for name, counts in details.items():
            counts["calibration"] = max(result[name]["n"] for result in results)
    return results, strict


def predict(train: list[dict], test: list[dict], history: list[dict]) -> list[dict]:
    """Fit one expanding window per signal day and preserve input order."""
    groups = defaultdict(list)
    results = [{} for _ in test]
    for i, row in enumerate(test):
        groups[row["cut"]].append(i)
    for cut, indices in groups.items():
        eligible, past = settled_window(train, history, cut)
        forecasts, _ = forecast_window(eligible, [test[i] for i in indices], past)
        for i, forecast in zip(indices, forecasts, strict=True):
            results[i] = forecast
    return results
