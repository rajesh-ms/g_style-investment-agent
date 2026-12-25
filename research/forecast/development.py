"""Read-only development comparison. Never register or consume a holdout."""

import os
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from statistics import fmean, quantiles

from ..studies import fingerprint
from . import direction, example, experiment, ledger, metrics, models, scenarios, transfer


def check_claims(rows, cuts, path):
    """Cross-check the separate historical trial ledger without consuming a claim."""
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            spent = {year for year, in db.execute("SELECT year FROM trials")}
            issuers = dict(db.execute("SELECT cik, ticker FROM issuers"))
    except sqlite3.Error as exc:
        raise ValueError("A readable historical trial ledger is required.") from exc
    tickers = set(issuers.values())
    spellings = {}
    for row in rows:
        cik = row["issuer"].removeprefix("CIK")
        if not cik.isascii() or not cik.isdigit() or not 0 < int(cik) < 10**10:
            raise ValueError("Expected a numeric SEC issuer identity.")
        if spellings.setdefault(int(cik), row["issuer"]) != row["issuer"]:
            raise ValueError("Use one representation of each numeric CIK across all share classes.")
        if int(cik) in issuers or row["symbol"] in tickers:
            raise ValueError("Previously tested company.")
        year = int(row["end"][:4])
        if row["cut"] in cuts and not row.get("extension") and (year in spent or 2021 <= year <= 2026):
            raise ValueError("Previously tested or excluded target year.")


def check_inputs(data):
    """Only previously exposed development data, never an unlabelled real roster."""
    if data["mode"] == "fictional":
        return
    if data.get("purpose") != "development":
        raise ValueError("Explicit development designation required.")
    identities, issuers = {}, {}
    for row in data["rows"]:
        key = row.get("instrument"), row.get("issuer")
        if not all(isinstance(s, str) and s.strip() and s == s.strip() for s in key):
            raise ValueError("Missing security or issuer identity.")
        if identities.setdefault(row["symbol"], key) != key:
            raise ValueError("Conflicting security identity.")
        if issuers.setdefault(key[0], key[1]) != key[1]:
            raise ValueError("Conflicting issuer identity for one instrument.")
    if data["mode"] != "as_of":
        raise ValueError("Real development comparisons require reviewed as_of receipts.")


def check_panel(data, cuts):
    check_inputs(data)
    if data["mode"] != "fictional":
        path = os.getenv("RESEARCH_FORECAST_CLAIMS")
        if not path:
            raise ValueError("Set RESEARCH_FORECAST_CLAIMS to the private historical trial ledger.")
        check_claims(data["rows"], cuts, Path(path))


def _probability(cases):
    by_date = defaultdict(list)
    for row in cases:
        if row["status"] == "resolved" and row["challenger_eligible"] and direction.complete(row["rise"]):
            by_date[row["cut"]].append(row)
    singletons = {cut for cut, rows in by_date.items() if len({r["issuer"] for r in rows}) < 2}
    matched_dates = by_date.keys() - singletons
    result = {}
    for key in ("reference", *direction.SCORES):
        losses = {cut: fmean((r["rise"][key] - (r["actual"] > r["price"]))**2 for r in rows)
                  for cut, rows in by_date.items()}
        bands = defaultdict(list)
        withheld = set()
        for rows in by_date.values():
            issuers = defaultdict(set)
            for r in rows:
                band = min(4, int(5*r["rise"][key]))
                bands[band].append(r)
                issuers[band].add(r["issuer"])
            # A pooled mean and a visible block can reveal a withheld contribution.
            withheld.update(band for band, names in issuers.items() if len(names) < 2)
        reliability = [dict(n=len(group), issuers=len({r["issuer"] for r in group}), withheld=band in withheld,
                            predicted=fmean(r["rise"][key] for r in group),
                            observed=fmean(r["actual"] > r["price"] for r in group))
                       for band, group in sorted(bands.items())]
        result[key] = dict(brier=fmean(losses.values()) if losses else None, by_date=losses,
                           reliability=reliability, singletons=singletons,
                           review=direction.review(cases, key, suppress_singletons=True, matched_dates=matched_dates))
    return result


def _scenarios(rows):
    names = ("pool", "quartile", "forest")
    observations = [r for r in rows if all(k in r["scenario_losses"] for k in names)]
    if not observations:
        return {}
    result = {}
    for name in names:
        errors = {k: fmean(r["scenario_losses"][name][k] for r in observations)
                  for k in ("crps", "brier", "severe_brier")}
        errors["severe_events"] = sum(r["actual"]/r["price"] <= .5 for r in observations)
        errors["dominant"] = sum(r["scenarios"][name]["largest_inverse"] > .5 for r in observations)
        groups = defaultdict(list)
        for r in observations:
            groups[r["cut"]].append(r)
        errors["by_date"] = {cut: dict(n=len(group),
                                       issuers=len({r["issuer"] for r in group}),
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
        if name != "pool":
            pool = result["pool"]
            errors["attribution"] = {}
            for loss in ("mape", "return_mae"):
                a, b = pool["median"][loss], pool["inverse"][loss]
                c, d = errors["median"][loss], errors["inverse"][loss]
                errors["attribution"][loss] = dict(
                    median_in_pool=a-b, model_at_inverse=b-d, model_at_median=a-c,
                    median_in_model=c-d, interaction=(c-d)-(a-b))
        result[name] = dict(n=len(observations), **errors)
    return result


def _scenario_screen(blocks):
    comparisons = [b["scenarios"] for b in blocks if b.get("scenarios")
                   and set(b["scenarios"]["pool"]["by_date"]) == set(b["dates"])]
    if len(comparisons) != 2:
        return None
    # One shock cannot establish repeated downside skill.
    repeated = all(sum(d["events"] > 0 for d in c["pool"]["by_date"].values()) >= 2
                   and c["pool"]["severe_events"] < c["pool"]["n"] for c in comparisons)
    result = {}
    for name in ("forest", "quartile"):
        def lower(key):
            if any(c[model][key] is None for c in comparisons for model in (name, "pool")):
                return None
            return all(c[name][key] < c["pool"][key] for c in comparisons)

        result[name] = dict(distribution=lower("crps"), rise=lower("brier"),
                            downside=lower("severe_brier") if repeated else None,
                            prices={rule: all(_beats(c[name][rule], c["pool"][rule]) for c in comparisons)
                                    for rule in ("median", "inverse")})
    return result


def _ranges(cases):
    """Today's shared width against each stock's own volatility, on identical rows."""
    arms = ("blend", "scaled")
    rows = [r for r in cases if r["stages"] and all(metrics.errors(r, k)["percentage"] is not None
                                                    and metrics.range_score(r, k) is not None for k in arms)]
    gains, groups = defaultdict(list), defaultdict(list)
    for r in rows:
        gains[r["cut"]].append(metrics.range_gain(r, "scaled", "blend"))
        groups[metrics._band(r)].append(r)
    by_date = {cut: fmean(values) for cut, values in gains.items()}
    return dict(n=len(rows), models={k: metrics._interval(rows, k) for k in arms}, by_date=by_date,
                by_volatility={band: {k: metrics._interval(group, k) for k in arms} for band, group in groups.items()},
                uncertainty=metrics._uncertainty(by_date.values()),
                sensitivity=metrics._sensitivity(rows, "scaled", "blend", metrics.range_gain))


def _range_screen(blocks):
    """Better in both periods without any one date or issuer, and no volatility group further from 80% coverage."""
    def distance(interval):
        """Zero when one outcome in five is outside. Whole numbers, so rounding cannot break a tie."""
        return abs(interval["n"] - 5 * (interval["below"] + interval["above"]))

    checks = []
    for block in blocks:
        ranges = block.get("ranges")
        if not ranges or ranges["n"] != block["matched"] or len(ranges["by_date"]) < 2:
            return None
        gains = ranges["by_date"].values()
        checks += [sum(gains) > max(0, *gains), _robust(ranges["sensitivity"])]
        checks += [distance(g["scaled"]) <= distance(g["blend"]) for g in ranges["by_volatility"].values()]
    return _verdict(checks)


def _paired(rows, name, base):
    pair = metrics._comparison(rows, name, base, suppress_singletons=True)
    pair["sensitivity"] = metrics._sensitivity(rows, name, base)
    for side, key in (("model", name), ("control", base)):
        pair[side]["return_mae"] = metrics._mean(abs(metrics.errors(r, key)["return_error"]) for r in rows)
    return pair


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
    groups = defaultdict(list)
    for row in rows:
        vol, anchor = row["stages"]["volatility"], row["transfer"]["fixed_reference"]
        key = "unknown" if vol is None or anchor is None else ("above" if vol > anchor else "at_or_below")
        groups[key].append(row)
    outcomes = {}
    for key, group in groups.items():
        gross = [r["actual"]/r["price"] for r in group]
        outcomes[key] = dict(n=len(group), gross_quartiles=quantiles(gross, method="inclusive")
                             if len(group) > 1 else None,
                             weighted_mape_delta=fmean(abs(r["transfer"]["weighted"]/r["actual"] - 1)
                                                       - abs(metrics.errors(r, "incumbent")["percentage"])
                                                       for r in group))
    pair = _paired(fallback, "incumbent", "flat")
    # A visible band minus its fallback subset must not isolate one supported issuer.
    if pair["model"]["brier"] is not None:
        supported = metrics._issuer_cells(r for r in rows if r["transfer"]["supported"]
                                          and metrics._probability(r, "incumbent") is not None)
        if any(len(supported[cell]) == 1 for cell in metrics._issuer_cells(fallback)):
            pair["model"]["brier"] = None
    return dict(n=len(rows), unsupported=len(fallback), models=scores, validation=validation,
                groups=outcomes, unsupported_share=metrics._rate(len(fallback), len(rows)),
                fallback=pair)


def _compare(cases):
    summary = metrics.development_summary(cases)
    summary["probability"] = _probability(cases)
    summary["scenarios"] = _scenarios(cases)
    summary["ranges"] = _ranges(cases)
    summary["transfer"] = _transfer_score(cases)
    summary["windows"] = {}
    comparisons = [(k, "incumbent") for k in models.WINDOW_ARMS]
    comparisons += [("feedback", "historical_bias"), ("window_midpoint", "recent")]
    for name, base in comparisons:
        matched = [r for r in cases if all(metrics.errors(r, k)["percentage"] is not None
                                            for k in (name, base))]
        key = name if base == "incumbent" else f"{name}_vs_{base}"
        summary["windows"][key] = _paired(matched, name, base)
    return summary


def _verdict(checks):
    checks = list(checks)
    if False in checks:
        return False
    return None if not checks or None in checks else True


def _beats(model, control):
    return model["mape"] < control["mape"] and model["return_mae"] <= control["return_mae"]


def _robust(sensitivity):
    return _verdict(sensitivity["positive_without_any_" + key] for key in ("date", "issuer"))


def _window_screen(blocks, name, alternative):
    checks = []
    for block in blocks:
        for key in (name, f"{name}_vs_{alternative}"):
            pair = block.get("windows", {}).get(key)
            if not pair or pair["n"] != block["matched"]:
                return None
            checks.append(_beats(pair["model"], pair["control"]))
            checks.append(_robust(pair["sensitivity"]))
    return _verdict(checks)


def decision(blocks):
    omissions = {"omit_" + name: None for name in models.BLEND_COMPONENTS}
    if len(blocks) != 2 or any(not b["matched"] or any(not d["n"] for d in b["dates"].values())
                               for b in blocks):
        return dict(half_beats_incumbent=None, recovers_rises=None, ordinary_accuracy=None,
                    omissions=omissions, window_midpoint=None, feedback=None, unchanged_fallback=None, scenarios=None,
                    scaled_range=None,
                    probability_supported=None, eligible_for_release=False)
    matched = [b["models"] for b in blocks]
    for key in omissions:
        if all(key in m for m in matched):
            omissions[key] = _verdict(check for m in matched for check in (
                _beats(m[key], m["incumbent"]), _robust(m[key]["sensitivity"])))
    probability = [_probability_screen(block) for block in blocks]
    fallback = [b["transfer"]["fallback"] for b in blocks if b.get("transfer", {}).get("unsupported")]
    return dict(
        scenarios=_scenario_screen(blocks),
        scaled_range=_range_screen(blocks),
        unchanged_fallback=all(p["control"][k] < p["model"][k] for p in fallback
                               for k in ("mape", "return_mae")) if len(fallback) == 2 else None,
        omissions=omissions,
        window_midpoint=_window_screen(blocks, "window_midpoint", "recent"),
        feedback=_window_screen(blocks, "feedback", "historical_bias"),
        half_beats_incumbent=_verdict(check for b in blocks for check in (
            b["models"]["half"]["mape"] < b["models"]["incumbent"]["mape"],
            b["sensitivity"]["positive_without_any_date"],
            b["sensitivity"]["positive_without_any_issuer"])),
        recovers_rises=all(any(d["extra_vs_incumbent"]["up"] for d in b["dates"].values()) for b in blocks),
        ordinary_accuracy=all(m["half"][k] <= m["flat"][k] for m in matched
                              for k in ("median_ape", "return_mae")),
        probability_supported=None if None in probability else all(probability),
        eligible_for_release=False,
    )


def _probability_screen(block):
    scores = block.get("probability")
    dates = block["dates"].keys()
    if not scores or len(dates) < 4:
        return None
    if any(s["brier"] is None or s["by_date"].keys() != dates
           or s["review"]["unavailable"] or s["review"]["pending"] for s in scores.values()):
        return None
    if any(sum(b["n"] for b in scores[key]["reliability"]) != block["matched"]
           for key in ("raw", "reference")):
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


def _suppress_singletons(summary):
    """Even a score, with a known outcome, can disclose a single forecast."""
    for score in summary["probability"].values():
        score["reliability"] = [b for b in score["reliability"] if not b.pop("withheld")]
        for cut in score.pop("singletons"):
            score["brier"] = None
            del score["by_date"][cut]
    for scenario in summary["scenarios"].values():
        for period in scenario["by_date"].values():
            if period["issuers"] < 2:
                scenario.update(crps=None, brier=None, severe_brier=None)
                period["severe_brier"] = None


def run(lab, identity=None, *, split=None, details=False):
    if identity is None:
        data = example.dataset()
        cuts = sorted({r["cut"] for r in data["outcomes"]})[-8:]
        if lab:
            entries = lab.ledger.records()
            ledger._protect(dict(action="run", space="practice", cuts=cuts), entries)
            if ledger.seen(entries, cuts, space="practice"):
                raise ValueError("Already exposed holdout interval.")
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
    try:
        check_panel(data, cuts)
    except ValueError as exc:
        raise experiment.IneligiblePanel(str(exc)) from exc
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
    # Company probabilities must be supported by the evidence the operator can see.
    for summary in (report["comparison"], *report["blocks"]):
        _suppress_singletons(summary)
    report["decision"] = decision(report["blocks"])
    report["settings"] = dict(scenario_trees=scenarios.TREES, depth=scenarios.DEPTH, seed=scenarios.SEED,
                              logistic_ridge=direction.RIDGE, weight_cap=transfer.WEIGHT_CAP,
                              minimum_effective_issuers=transfer.MIN_ISSUERS)
    if details:
        # Only the raw direction curve is screened. Keep the other probabilities
        # and reversible single-event losses in aggregate diagnostics only.
        for case in cases:
            case["rise"] = ({"raw": case["rise"]["raw"]} if report["decision"]["probability_supported"]
                            and "raw" in case["rise"] else {})
            for prediction in case["predictions"].values():
                prediction.pop("probability", None)
                prediction.pop("probability_call", None)
            for scenario in case["scenarios"].values():
                scenario.pop("rise", None)
                scenario.pop("severe", None)
            case["scenario_losses"] = {}
        report["cases"] = cases
    return report
