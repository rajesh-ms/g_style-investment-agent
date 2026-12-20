"""Read-only development comparison. Never register or consume a holdout."""

from collections import defaultdict
from statistics import fmean

from ..studies import fingerprint
from . import direction, example, experiment, ledger, metrics, models, scenarios, transfer


def check_inputs(data):
    """Only previously exposed development data, never an unlabelled real roster."""
    if data["mode"] == "fictional":
        return
    if data.get("purpose") != "development":
        raise ValueError("Explicit development designation required.")
    identities = {}
    for row in data["rows"]:
        key = row.get("instrument"), row.get("issuer")
        if not all(isinstance(s, str) and s.strip() for s in key):
            raise ValueError("Missing security or issuer identity.")
        if identities.setdefault(row["symbol"], key) != key:
            raise ValueError("Conflicting security identity.")
    if data["mode"] != "as_of":
        raise ValueError("Real development comparisons require reviewed as_of receipts.")


def _probability(cases):
    by_date = defaultdict(list)
    for row in cases:
        if (row["status"] == "resolved" and row["challenger_eligible"]
                and all(k in row["rise"] for k in direction.SCORES)):
            by_date[row["cut"]].append(row)
    result = {}
    for key in ("reference", *direction.SCORES):
        losses = {cut: fmean((r["rise"][key] - (r["actual"] > r["price"]))**2 for r in rows)
                  for cut, rows in by_date.items()}
        bands = defaultdict(list)
        for rows in by_date.values():
            for r in rows:
                bands[min(4, int(5*r["rise"][key]))].append(r)
        reliability = [dict(n=len(group), predicted=fmean(r["rise"][key] for r in group),
                            observed=fmean(r["actual"] > r["price"] for r in group))
                       for _, group in sorted(bands.items())]
        result[key] = dict(brier=fmean(losses.values()) if losses else None, by_date=losses,
                           reliability=reliability,
                           review=direction.review(cases, key))
    return result


def _scenarios(rows):
    result = {}
    for name in ("pool", "quartile", "forest"):
        observations = [r for r in rows if name in r["scenario_losses"]]
        if not observations:
            continue
        errors = {k: fmean(r["scenario_losses"][name][k] for r in observations)
                  for k in ("crps", "brier", "severe_brier")}
        errors["severe_events"] = sum(r["actual"]/r["price"] <= .5 for r in observations)
        errors["dominant"] = sum(r["scenarios"][name]["largest_inverse"] > .5 for r in observations)
        groups = defaultdict(list)
        for r in observations:
            groups[r["cut"]].append(r)
        errors["by_date"] = {cut: dict(n=len(group),
                                       events=sum(r["actual"]/r["price"] <= .5 for r in group),
                                       severe_brier=fmean(r["scenario_losses"][name]["severe_brier"]
                                                         for r in group))
                             for cut, group in groups.items()}
        for action in ("median", "inverse"):
            errors[action] = dict(
                mape=fmean(abs(r["scenarios"][name][action] * r["price"] / r["actual"] - 1)
                           for r in observations),
                return_mae=fmean(abs(r["scenarios"][name][action] - r["actual"]/r["price"])
                                 for r in observations))
        result[name] = dict(n=len(observations), **errors)
    return result


def _transfer_score(cases):
    rows = [r for r in cases if r["transfer"] and metrics.errors(r, "incumbent")["percentage"] is not None]
    fallback = [r for r in rows if not r["transfer"]["supported"]]
    scores, periods = {}, defaultdict(list)
    for row in rows:
        if row["transfer"]["validation"]:
            periods[row["cut"]].append(row)
    validation = dict(dates=len(periods))
    for rule in ("equal", "weighted"):
        validation[rule+"_mae"] = metrics._mean(
            abs(group[0]["transfer"]["validation"][rule] -
                fmean(abs(metrics.errors(r, "incumbent")["percentage"]) for r in group))
            for group in periods.values())
    for prefix in ("", "original"):
        if prefix and (not rows or not all(prefix in r["transfer"] for r in rows)):
            continue
        for name in ("equal", "weighted", "fixed_equal", "fixed_weighted", "flat_fallback"):
            misses = [(abs(r["transfer"].get(prefix, r["transfer"])[name] - r["actual"]), r)
                      for r in rows]
            key = f"{prefix}_{name}" if prefix else name
            scores[key] = dict(mape=metrics._mean(miss / r["actual"] for miss, r in misses),
                               return_mae=metrics._mean(miss / r["price"] for miss, r in misses))
    return dict(n=len(rows), unsupported=len(fallback), models=scores, validation=validation,
                fallback=metrics._comparison(fallback, "incumbent", "flat"))


def _compare(cases):
    summary = metrics.development_summary(cases)
    summary["probability"] = _probability(cases)
    summary["scenarios"] = _scenarios(cases)
    summary["transfer"] = _transfer_score(cases)
    summary["windows"] = {}
    comparisons = [(k, "incumbent") for k in models.WINDOW_ARMS]
    comparisons += [("feedback", "historical_bias"), ("window_midpoint", "recent")]
    for name, base in comparisons:
        matched = [r for r in cases if all(metrics.errors(r, k)["percentage"] is not None
                                            for k in (name, base))]
        pair = metrics._comparison(matched, name, base)
        for side, key in (("model", name), ("control", base)):
            pair[side]["return_mae"] = metrics._mean(abs(metrics.errors(r, key)["return_error"])
                                                     for r in matched)
        key = name if base == "incumbent" else f"{name}_vs_{base}"
        summary["windows"][key] = pair
    return summary


def decision(blocks):
    if len(blocks) != 2 or any(not b["matched"] or any(not d["n"] for d in b["dates"].values())
                               for b in blocks):
        return dict(half_beats_incumbent=None, recovers_rises=None, ordinary_accuracy=None,
                    probability_supported=None, eligible_for_release=False)
    matched = [b["models"] for b in blocks]
    probability = [_probability_screen(block) for block in blocks]
    return dict(
        half_beats_incumbent=all(
            b["models"]["half"]["mape"] < b["models"]["incumbent"]["mape"]
            and b["sensitivity"]["positive_without_any_date"]
            and b["sensitivity"]["positive_without_any_issuer"] for b in blocks),
        recovers_rises=all(any(d["extra_vs_incumbent"]["up"] for d in b["dates"].values()) for b in blocks),
        ordinary_accuracy=all(m["half"][k] <= m["flat"][k] for m in matched
                              for k in ("median_ape", "return_mae")),
        probability_supported=None if None in probability else all(probability),
        eligible_for_release=False,
    )


def _probability_screen(block):
    scores = block.get("probability")
    if not scores or len(scores["raw"]["by_date"]) < 4:
        return None
    if any(s["review"]["unavailable"] or s["review"]["pending"] for s in scores.values()):
        return None
    hidden_separation = False
    for group in block["by_volatility"].values():
        order = group["ordering"]
        if any(x is None for x in order.values()):
            return None
        if order["raw"] <= max(.5, order["factor"], order["volatility"]) or order["raw"] < order["capped"]:
            return False
        hidden_separation |= order["raw"] > order["capped"]
    if not hidden_separation:
        return False

    def reliability_error(key):
        bands = scores[key]["reliability"]
        return sum(g["n"] * abs(g["observed"] - g["predicted"]) for g in bands) / sum(g["n"] for g in bands)

    if reliability_error("raw") > reliability_error("reference"):
        return False
    for control in ("reference", "factor", "capped"):
        gains = [scores[control]["by_date"][d] - v for d, v in scores["raw"]["by_date"].items()]
        if sum(gains) <= max(gains):
            return False
    return True


def run(lab, identity=None, *, split=None, details=False):
    if identity is None:
        data = example.dataset()
        cuts = sorted({r["cut"] for r in data["outcomes"]})[-8:]
        parent = None
    else:
        entries = lab.ledger.records()
        entry = entries[identity]
        if entry["action"] != "run" or entry["status"] != "completed":
            raise ValueError("Use a completed development run.")
        cuts = entry["request"]["cuts"]
        if ledger.seen(entries, cuts, space=entry["request"]["space"]):
            raise ValueError("Already exposed holdout interval.")
        saved = lab.read(identity)
        data = lab.data(saved["dataset_id"])
        parent = saved["digest"]
    check_inputs(data)
    if len(cuts) < 2:
        raise ValueError("Two or more development dates required.")
    split = cuts[len(cuts)//2] if split is None else split
    if split not in cuts[1:]:
        raise ValueError("Select a second period start in the development dates.")
    result = experiment.evaluate(data, cuts, development=True)
    cases = result["cases"]
    groups = ([c for c in cases if c["cut"] < split], [c for c in cases if c["cut"] >= split])
    report = dict(purpose="development", mode=data["mode"], parent=parent, split=split,
                  dataset=fingerprint(data), manifest=result["manifest"], windows=result["windows"],
                  comparison=_compare(cases), blocks=[_compare(group) for group in groups])
    report["decision"] = decision(report["blocks"])
    report["settings"] = dict(scenario_trees=scenarios.TREES, depth=scenarios.DEPTH, seed=scenarios.SEED,
                              logistic_ridge=direction.RIDGE, weight_cap=transfer.WEIGHT_CAP,
                              minimum_effective_issuers=transfer.MIN_ISSUERS)
    if details:
        report["cases"] = cases
    return report
