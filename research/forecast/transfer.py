"""Development controls for reference drift and exposure to rare volatility levels."""
from collections import Counter
from statistics import fmean, median, quantiles

from . import models

# Diagnostic settings only; select policy on development folds before a holdout.
WEIGHT_CAP = 3.
MIN_ISSUERS = 4


def reference_point(row, reference):
    factor = models.volatility_discount(row["volatility"], reference, row["sessions"])
    return models.discount_points(row["price"], row["blend"], factor)["incumbent"]


def _weight(rows, weights, reference):
    # MAPE along a segment is weighted absolute loss on its interpolation weight.
    candidates = []
    for row, weight in zip(rows, weights, strict=True):
        gap = row["blend"] - reference_point(row, reference)
        if gap > 0 and weight > 0:
            candidates.append(((row["blend"] - row["actual"]) / gap, weight * gap / row["actual"]))
    total = sum(w for _, w in candidates)
    running = 0.
    for value, w in sorted(candidates):
        running += w
        if running >= total / 2:
            return max(0., min(1., value))
    # No supported training point separated the two endpoints. Keep the
    # unmodified correction at this experiment's own reference.
    return 1.


def window(history, inputs, traces):
    """Approximate the target mix using only the last four *settled* dates."""
    rows = [dict(symbol=r["symbol"], issuer=r["issuer"], end=r["end"], price=r["price"],
                 actual=r["actual"], blend=r["predictions"]["blend"]["point"],
                 incumbent=r["predictions"].get("incumbent", {}).get("point"),
                 extension=r.get("extension", False),
                 volatility=r["stages"]["volatility"], sessions=r["stages"]["sessions"])
            for r in history if models._exact_endpoints(r) and r.get("stages")
            and r["stages"]["volatility"] is not None]
    original = [r for r in rows if not r["extension"]]
    common = {r["end"] for r in original}
    anchor_dates = sorted(common)[:4]
    anchor = median(r["volatility"] for r in original if r["end"] in anchor_dates) if common else None
    full = _fit_panel([r for r in rows if r["end"] in common], inputs, traces, anchor)
    if original and len(original) < len(rows):
        control = _fit_panel(original, inputs, traces, anchor)
        for expanded, restricted in zip(full, control, strict=True):
            if expanded is not None:
                expanded["original"] = restricted
    return full


def _stability(rows, anchor):
    """Check the two chronological halves without using this issuance's outcomes."""
    dates = sorted({r["end"] for r in rows})
    if len(dates) < 4:
        return dict(stable=None)
    split = dates[len(dates)//2]

    def interval(values):
        return quantiles(values, method="inclusive")[::2]

    def describe(group):
        return dict(gross=interval(r["actual"]/r["price"] for r in group),
                    mape_delta=interval((abs(reference_point(r, anchor) - r["actual"]) -
                                         abs(r["blend"] - r["actual"])) / r["actual"] for r in group))

    early = describe([r for r in rows if r["end"] < split])
    recent = describe([r for r in rows if r["end"] >= split])
    stable = all(early[k][0] <= recent[k][1] and recent[k][0] <= early[k][1] for k in early)
    return dict(stable=stable, early=early, recent=recent)


def _fit_panel(rows, inputs, traces, anchor):
    ends = sorted({r["end"] for r in rows})
    ready = models._sufficient(rows, ends)
    reference = median(r["volatility"] for r in rows) if ready else None
    recent = [r for r in rows if r["end"] in ends[-4:]]
    bins = Counter(r["volatility"] > anchor for r in rows) if ready else {}
    target = Counter(r["volatility"] > anchor for r in recent) if ready else {}
    weights = [(target[r["volatility"] > anchor] / len(recent)) /
               (bins[r["volatility"] > anchor] / len(rows)) for r in rows] if ready else []
    support = {}
    if ready:
        for high in bins:
            local = [w if (r["volatility"] > anchor) == high else 0.
                     for w, r in zip(weights, rows, strict=True)]
            members = [r for r, w in zip(rows, local, strict=True) if w]
            earlier = [r for r in members if r["end"] not in ends[-4:]]
            minimum = MIN_ISSUERS
            if _stability(earlier, anchor)["stable"] is False:
                previous = models.training_support(earlier, [1.] * len(earlier),
                                                   cap=WEIGHT_CAP, minimum=minimum)
                minimum = max(minimum, int(previous["before"]["effective"]) + 1)
            group = models.training_support(rows, local, cap=WEIGHT_CAP, minimum=minimum)
            group["minimum"] = minimum
            group["stability"] = _stability(members, anchor)
            group["supported"] = group["supported"] and group["stability"]["stable"] is True
            support[high] = group
    supported, bounded = [], []
    for r, w in zip(rows, weights):
        if w and support[r["volatility"] > anchor]["supported"]:
            supported.append(r)
            bounded.append(min(w, WEIGHT_CAP))
    limits = [r["volatility"] for r in supported]
    validation = None
    if ready and sum(weights) and all(r["incumbent"] is not None for r in rows):
        losses = [abs(r["incumbent"] / r["actual"] - 1) for r in rows]
        validation = dict(equal=fmean(losses), weighted=fmean(losses, weights=[min(w, WEIGHT_CAP)
                                                                             for w in weights]))
    issuers = len({r["issuer"] for r in rows})
    result, fits = [], {}
    for row, trace in zip(inputs, traces, strict=True):
        if trace is None:
            result.append(None)
            continue
        start, vol = row["price"], trace["volatility"]
        blend = start * trace["blend"]
        incumbent = start * trace["capped"]
        group = support.get(vol > anchor) if ready and vol is not None else None
        ok = bool(group and group["supported"] and limits and min(limits) <= vol <= max(limits))
        report = dict(supported=ok, support=group, fixed_reference=anchor, reference=reference,
                      issuers=issuers, ends=ends, validation=validation)
        for prefix, ref in (("fixed_", anchor), ("", reference)):
            if ok and ref not in fits:
                fits[ref] = dict(equal=_weight(supported, [1.] * len(supported), ref),
                                 weighted=_weight(supported, bounded, ref))
            correction = reference_point(dict(price=start, blend=blend, volatility=vol,
                                              sessions=trace["sessions"]), ref) if ok else incumbent
            for rule in ("equal", "weighted"):
                w = fits[ref][rule] if ok else None
                report[prefix + rule] = incumbent if w is None else blend + w * (correction - blend)
        report["flat_fallback"] = report["weighted"] if ok else start
        result.append(report)
    return result
