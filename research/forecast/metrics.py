"""Deterministic, post-outcome scoring for Forecast Lab."""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from math import isfinite, sqrt
from statistics import correlation, fmean, median, stdev

from .models import BLEND_COMPONENTS, CONTROLS, DEVELOPMENT

_UNSCORED = ("missing", "pending", "failed", "expired", "abstained")


def _price(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _status(case, model):
    if case["status"] != "resolved":
        return case["status"], case["reason"] or case["status"]
    if model not in CONTROLS and case.get("challenger_eligible") is False:
        return "missing", case.get("challenger_reason") or "Missing scheduled close"
    if not _price(case["price"]) or not _price(case["actual"]):
        return "missing", "missing or invalid close"
    result = case["predictions"].get(model)
    if not result:
        return "failed", "missing prediction"
    if result["point"] is None:
        # Unmarked v1 receipts retain their original score, regardless of reason text.
        status = "failed" if result.get("failed") is True else "abstained"
        return status, result["reason"] or "point withheld"
    if not _price(result["point"]):
        return "failed", "invalid point"
    return "scored", None


def errors(case: dict, model: str) -> dict:
    """Signed forecast errors, without display rounding."""
    if _status(case, model)[0] != "scored":
        return dict(dollars=None, percentage=None, return_error=None)
    dollars = case["predictions"][model]["point"] - case["actual"]
    return dict(dollars=dollars, percentage=dollars / case["actual"],
                return_error=dollars / case["price"])


def _mean(values):
    sample = list(values)
    return fmean(sample) if sample else None


def _rate(count, total):
    return count / total if total else None


def _sign(value, start):
    return "up" if value > start else "down" if value < start else "flat"


def _directions(scored, model):
    labels = ("down", "flat", "up")
    matrix = {actual: dict.fromkeys(labels, 0) for actual in labels}
    downside = []
    for case in scored:
        actual = _sign(case["actual"], case["price"])
        predicted = _sign(case["predictions"][model]["point"], case["price"])
        matrix[actual][predicted] += 1
        if actual == "down":
            downside.append(errors(case, model)["percentage"])
    up, down = matrix["up"], matrix["down"]
    rises, falls = sum(up.values()), len(downside)
    up_recall, down_recall = _rate(up["up"], rises), _rate(down["down"], falls)
    return {
        "confusion": matrix,
        "direction": _rate(up["up"] + down["down"], rises + falls),
        "predicted_up": _rate(sum(row["up"] for row in matrix.values()), len(scored)),
        "observed_up": _rate(rises, len(scored)),
        "up_recall": up_recall, "down_recall": down_recall,
        "balanced_accuracy": (up_recall + down_recall) / 2 if rises and falls else None,
        "false_bull": _rate(down["up"], falls),
        "down_bias": _mean(downside), "down_mape": _mean(map(abs, downside)),
    }


def _prices(scored, model):
    misses = [errors(case, model) for case in scored]
    absolute = [abs(e["percentage"]) for e in misses]
    return {
        "mean_dollars": _mean(e["dollars"] for e in misses),
        "mae_dollars": _mean(abs(e["dollars"]) for e in misses),
        "mean_return_error": _mean(e["return_error"] for e in misses),
        "bias": _mean(e["percentage"] for e in misses),
        "mape": _mean(absolute), "median_ape": median(absolute) if absolute else None,
        "within10": _mean(value <= .10 for value in absolute),
    }


def _probability(case, model):
    value = case["predictions"][model].get("probability")
    if type(value) in (int, float) and 0 <= value <= 1:
        return value
    return None


def _calibration(scored, model):
    bands = defaultdict(list)
    losses, calls, correct, widths, covered = [], [], [], [], []
    disagreements = 0
    for case in scored:
        result = case["predictions"][model]
        probability = _probability(case, model)
        if probability is not None:
            up = case["actual"] > case["price"]
            call = probability > .5
            calls.append(call)
            correct.append(call == up)
            disagreements += call != (result["point"] > case["price"])
            losses.append((probability - up) ** 2)
            bands[min(4, int(probability * 5))].append((probability, up))
        bear, base, bull = (result.get(key) for key in ("bear", "base", "bull"))
        if all(map(_price, (bear, base, bull))) and bear <= base <= bull:
            widths.append(bull - bear)
            covered.append(bear <= case["actual"] <= bull)
    return {
        "probability_n": len(losses), "brier": _mean(losses),
        "probability_up": _mean(calls), "probability_accuracy": _mean(correct),
        "probability_disagreements": disagreements,
        "reliability": [
            dict(lower=i / 5, upper=(i + 1) / 5, count=len(values),
                 mean_probability=fmean(p for p, _ in values),
                 hit_rate=fmean(up for _, up in values))
            for i, values in sorted(bands.items())
        ],
        "interval_n": len(widths), "interval_width": _mean(widths),
        "interval_coverage": _mean(covered),
    }


def _score(cases, model):
    reasons = {key: Counter() for key in _UNSCORED}
    scored = []
    for case in cases:
        status, reason = _status(case, model)
        if status == "scored":
            scored.append(case)
        else:
            reasons[status][reason] += 1
    prices = _prices(scored, model)
    mape, within = prices["mape"], prices["within10"]
    directions = _directions(scored, model)
    accuracy = directions["direction"]
    return {
        "attempted": len(cases), "scored": len(scored),
        "coverage": _rate(len(scored), len(cases)),
        **{key: counts.total() for key, counts in reasons.items()},
        "reasons": {key: dict(counts) for key, counts in reasons.items()},
        **prices, **directions, **_calibration(scored, model),
        "hypotheses": {
            "mape": {"below": .15, "met": mape < .15 if mape is not None else None},
            "direction": {"above": .60, "met": accuracy > .60 if accuracy is not None else None},
            "within10": {"above": .55, "met": within > .55 if within is not None else None},
        },
    }


def _condition(rows):
    # Same realized watchlist proxy for every pair, including model abstentions.
    change = _mean((r["actual"] - r["price"]) / r["price"] for r in rows
                   if r["status"] == "resolved" and _price(r["actual"]) and _price(r["price"]))
    if change is None:
        return "unknown"
    return "rising" if change > 0 else "falling" if change < 0 else "flat"


def _gain(case, model, control):
    return abs(errors(case, control)["percentage"]) - abs(errors(case, model)["percentage"])


def _issuer_cells(rows):
    cells = defaultdict(set)
    for row in rows:
        cells[row["cut"], _band(row)].add(row.get("issuer", row["symbol"]))
    return cells


def _comparison(rows, model, control, *, suppress_singletons=False):
    probabilities = [r for r in rows if _probability(r, model) is not None
                     and _probability(r, control) is not None]
    # Window totals overlap volatility bands. Protect every date-band contribution.
    disclose = not suppress_singletons or all(len(names) >= 2 for names in _issuer_cells(probabilities).values())

    def side(name):
        return {
            **_prices(rows, name), **_directions(rows, name),
            "brier": _mean((_probability(r, name) - (r["actual"] > r["price"])) ** 2
                           for r in probabilities) if disclose else None,
        }

    gains = [_gain(r, model, control) for r in rows]
    return {
        "n": len(rows), "probability_n": len(probabilities),
        "model": side(model), "control": side(control),
        "wins": sum(g > 0 for g in gains), "losses": sum(g < 0 for g in gains),
        "ties": gains.count(0), "mape_gain": _mean(gains),
    }


def _uncertainty(gains):
    gains = list(gains)
    n = len(gains)
    return {
        "dates": n, "mean_gain": _mean(gains),
        "standard_error": stdev(gains) / sqrt(n) if n >= 4 else None,
        "status": "date blocks" if n >= 4 else "insufficient independent periods",
    }


def _matched(periods, conditions, model, control):
    common = []
    by_cut = {}
    by_condition = defaultdict(list)
    for cut, rows in periods.items():
        pairs = [r for r in rows if _status(r, model)[0] == _status(r, control)[0] == "scored"]
        common.extend(pairs)
        by_condition[conditions[cut]].extend(pairs)
        by_cut[cut] = _comparison(pairs, model, control)
    return {
        **_comparison(common, model, control),
        "periods": by_cut,
        "uncertainty": _uncertainty(block["mape_gain"] for block in by_cut.values() if block["n"]),
        "conditions": {key: _comparison(rows, model, control)
                       for key, rows in by_condition.items()},
    }


def _promising(model, matched, scores):
    if model in CONTROLS or "combined" not in scores:
        return False
    flat, combined = matched["flat"], matched["combined"]
    candidate, previous = combined["model"], combined["control"]
    # A replacement observation cannot make up for skipping a hard control case.
    return (
        flat["mape_gain"] is not None and flat["mape_gain"] > 0
        and combined["n"] == scores["combined"]["scored"]
        and combined["probability_n"] == scores["combined"]["probability_n"] > 0
        and candidate["down_recall"] is not None
        and candidate["down_recall"] > previous["down_recall"]
        and candidate["mape"] <= previous["mape"]
        and candidate["brier"] <= previous["brier"]
    )


_PROPOSALS = {
    "missing_evidence": "Test explicit feature availability flags.",
    "incorrect_evidence": "Test independently verified source reconciliation.",
    "timing": "Test a stricter publication lag.",
    "model": "Test a prior-window bias correction.",
    "review": "Test a contradiction checklist against a frozen review rubric.",
    "execution": "Test a preflight check for incomplete runs.",
    "unresolved": "Audit the linked cases independently before proposing a change.",
}


def _learning(cases, matched):
    counts = {model: Counter() for model in matched}
    examples = {}
    regressions = []
    for case in cases:
        for model, controls in matched.items():
            miss = errors(case, model)["percentage"]
            if miss is None or miss == 0:
                continue
            note = case.get("attributions", {}).get(model, {})
            cause, reference = note.get("cause"), note.get("reference")
            if cause not in _PROPOSALS or not reference:
                cause, reference = "unresolved", None
            counts[model][cause] += 1
            item = dict(symbol=case["symbol"], cut=case["cut"], end=case["end"],
                        model=model, percentage=miss, cause=cause, reference=reference)
            key = model, cause
            if key not in examples or abs(miss) > abs(examples[key]["percentage"]):
                examples[key] = item
            for control in controls:
                if _status(case, control)[0] == "scored":
                    gain = _gain(case, model, control)
                    if gain < 0:
                        regressions.append(dict(item, control=control, mape_gain=gain))
    return {
        "counts": {model: dict(totals) for model, totals in counts.items()},
        "exemplars": list(examples.values()), "regressions": regressions,
        "proposals": [dict(model=model, cause=cause, version=1, proposal=_PROPOSALS[cause])
                      for model, cause in examples],
    }


def summarize(cases: list[dict]) -> dict:
    """Report full-universe scores for every observed model ID."""
    models = sorted({model for case in cases for model in case["predictions"]})
    if cases and not models:
        models = list(CONTROLS)
    periods = defaultdict(list)
    for case in cases:
        periods[case["cut"]].append(case)
    conditions = {cut: _condition(rows) for cut, rows in periods.items()}
    scores = {model: _score(cases, model) for model in models}
    matched = {
        model: {control: _matched(periods, conditions, model, control)
                for control in ("flat", "combined") if control != model}
        for model in models
    }
    for model, score in scores.items():
        score["promising"] = _promising(model, matched[model], scores)
    return {
        "models": scores,
        "periods": {cut: {model: _score(rows, model) for model in models}
                    for cut, rows in sorted(periods.items())},
        "conditions": conditions, "matched": matched,
        "learning": _learning(cases, matched),
    }


def _orders(up, down):
    """Count correctly and incorrectly ordered pairs without a quadratic matrix."""
    down = sorted(down)
    wins = sum(bisect_left(down, x) for x in up)
    losses = sum(len(down) - bisect_right(down, x) for x in up)
    total = len(up) * len(down)
    return wins, losses, .5 + (wins - losses) / (2 * total) if total else None


def _budget_hits(scores, rises, count):
    if not count:
        return 0.
    boundary = sorted(scores, reverse=True)[count - 1]
    share = (count - sum(x > boundary for x in scores)) / scores.count(boundary)
    return sum(1. if x > boundary else share if x == boundary else 0.
               for x, up in zip(scores, rises, strict=True) if up)


def _separation(rows, *, flats=False, rounded=False):
    up = [r for r in rows if r["actual"] > r["price"]]
    down = [r for r in rows if r["actual"] < r["price"] or (flats and r["actual"] == r["price"])]
    result = {}
    for key in ("blend", "raw", "capped", "factor", "volatility"):
        def values(group):
            for r in group:
                value = r["stages"][key]
                if value is not None:
                    value = -value if key == "volatility" else value
                    yield round(value, 10) if rounded else value

        result[key] = _orders(list(values(up)), list(values(down)))
    ties = dict(wins=result["raw"][0] - result["capped"][0],
                losses=result["raw"][1] - result["capped"][1])
    return {k: order[2] for k, order in result.items()}, ties


def _transitions(rows):
    up = [(r["stages"], _band(r)) for r in rows if r["actual"] > r["price"]]
    down = [(r["stages"], _band(r)) for r in rows if r["actual"] < r["price"]]
    cross = dict.fromkeys(("blend", "raw", "capped"), 0.)
    pairs = 0
    lost = gained = 0
    for a, group in up:
        for b, other in down:
            lost += a["blend"] > b["blend"] and a["raw"] < b["raw"]
            gained += a["blend"] < b["blend"] and a["raw"] > b["raw"]
            if group != other and "unknown" not in (group, other):
                pairs += 1
                for k in cross:
                    cross[k] += .5 if a[k] == b[k] else float(a[k] > b[k])
    return dict(lost=lost, gained=gained), {k: _rate(v, pairs) for k, v in cross.items()}


def _omission(rows, component):
    key = "omit_" + component
    erased = 0
    for row in rows:
        trace = row["stages"]
        raw = trace.get("omitted_raw", {}).get(component)
        if raw is not None and raw != trace["raw"] and max(raw, trace["raw"]) <= .65:
            erased += 1
    return dict(
        erased_by_clipping=erased,
        mape_delta=_mean(_gain(r, "incumbent", key) for r in rows),
        return_mae_delta=_mean(abs(errors(r, key)["return_error"]) -
                               abs(errors(r, "incumbent")["return_error"]) for r in rows))


def _development_date(rows):
    ordering, new_ties = _separation(rows)
    reversals, cross = _transitions(rows)
    actual = [r["actual"] / r["price"] for r in rows]
    rises = [r["actual"] > r["price"] for r in rows]
    ratios = {name: [r["stages"][name] for r in rows] for name in ("blend", "capped")}
    ratios["half"] = [r["predictions"]["half"]["point"] / r["price"] for r in rows]
    budget = sum(x > 1 for x in ratios["half"])
    calls = dict(budget=budget, half_hits=sum(x > 1 and up for x, up in zip(ratios["half"], rises)),
                 blend_hits=_budget_hits(ratios["blend"], rises, budget),
                 incumbent_hits=_budget_hits(ratios["capped"], rises, budget),
                 original_hits=sum(x > 1 and up for x, up in zip(ratios["capped"], rises)))
    ranks = {name: correlation(x, actual, method="ranked") if len(set(x)) > 1 and len(set(actual)) > 1 else None
             for name, x in ratios.items()}
    result = dict(n=len(rows), ordering=ordering, new_ties=new_ties, calls=calls, rank_correlation=ranks,
                  discount_reversals=reversals, cross_group=cross, rounded_ordering=_separation(rows, rounded=True)[0],
                  omissions={"omit_" + k: _omission(rows, k) for k in BLEND_COMPONENTS},
                  including_flats=_separation(rows, flats=True)[0],
                  paired_mape={name: _mean(abs(errors(r, name)["percentage"]) for r in rows)
                               for name in ("flat", "blend", *DEVELOPMENT)})
    for base in ("incumbent", "protected"):
        extra = dict(up=0, down=0, flat=0)
        for r in rows:
            if r["predictions"][base]["point"] <= r["price"] < r["predictions"]["half"]["point"]:
                extra[_sign(r["actual"], r["price"])] += 1
        result["extra_vs_" + base] = extra
    return result


def _sensitivity(rows, name="half", control="incumbent", gain=_gain):
    result = {}
    for field in ("cut", "issuer"):
        contribution = Counter()
        for r in rows:
            contribution[r.get(field, r["symbol"])] += gain(r, name, control)
        label = "date" if field == "cut" else "issuer"
        net = contribution.total()
        result["positive_without_any_" + label] = (
            net > max(contribution.values()) if len(contribution) > 1 else None)
        result["largest_" + label + "_share"] = max(contribution.values()) / net if net > 0 else None
    return result


def _band(row):
    vol, ref = row["stages"]["volatility"], row["stages"].get("reference")
    if vol is None or ref is None:
        return "unknown"
    return "above_reference" if vol > ref else "at_or_below_reference"


def range_score(row, name):
    """80% interval score: the width plus ten times any miss, over the starting price. Lower is better."""
    p = row["predictions"][name]
    lo, mid, hi = (p.get(k) for k in ("bear", "base", "bull"))
    if not all(map(_price, (lo, mid, hi))) or not lo <= mid <= hi:
        return None
    return (hi - lo + 10 * max(lo - row["actual"], row["actual"] - hi, 0)) / row["price"]


def range_gain(row, model, control):
    return range_score(row, control) - range_score(row, model)


def _interval(rows, name):
    scored = [(r, r["predictions"][name], s) for r in rows if (s := range_score(r, name)) is not None]
    n = len(scored)
    below = sum(r["actual"] < p["bear"] for r, p, _ in scored)
    above = sum(r["actual"] > p["bull"] for r, p, _ in scored)
    return dict(n=n, below=below, above=above, coverage=_rate(n-below-above, n),
                relative_width=_mean((p["bull"] - p["bear"]) / r["price"] for r, p, _ in scored),
                score=_mean(s for *_, s in scored))


def development_summary(cases):
    """Same-row comparisons only. This never qualifies or promotes a candidate."""
    arms = ("flat", "blend", *DEVELOPMENT)
    rows = [r for r in cases if all(_status(r, k)[0] == "scored" for k in arms)]
    models = {k: dict(**_prices(rows, k), **_directions(rows, k), interval=_interval(rows, k),
                      return_mae=_mean(abs(errors(r, k)["return_error"]) for r in rows)) for k in arms}
    for name in BLEND_COMPONENTS:
        key = "omit_" + name
        models[key]["sensitivity"] = _sensitivity(rows, key)
    periods = {r["cut"]: [] for r in cases}
    bands = defaultdict(list)
    lost = dict(floor=0, above=0)
    for r in rows:
        periods[r["cut"]].append(r)
        bands[_band(r)].append(r)
        trace = r["stages"]
        if trace["blend"] > 1 >= trace["capped"] and r["actual"] > r["price"]:
            lost["floor" if trace["capped"] == .65 else "above"] += 1
    dates = {cut: _development_date(group) for cut, group in periods.items()}
    by_volatility = {}
    for band, group in bands.items():
        within = [_separation([r for r in period if _band(r) == band])[0] for period in periods.values()]
        by_volatility[band] = dict(
            matched=len(group), comparison=_comparison(group, "half", "incumbent", suppress_singletons=True),
            ordering={k: _mean(d[k] for d in within if d[k] is not None) for k in within[0]})
    ordering = {key: _mean(d["ordering"][key] for d in dates.values() if d["ordering"][key] is not None)
                for key in ("blend", "raw", "capped", "factor", "volatility")}
    return dict(attempted=len(cases), matched=len(rows), models=models, dates=dates,
                ordering=ordering, lost_rises=lost, by_volatility=by_volatility, sensitivity=_sensitivity(rows),
                floor_hits=sum(r["stages"]["capped"] == .65 for r in rows),
                floor_contribution=_rate(sum(_gain(r, "half", "after_cap")
                                             for r in rows if r["stages"]["raw"] < .65), len(rows)))
