"""Walk-forward fits: forecast before looking up any target price."""

from collections import defaultdict
from operator import itemgetter

from . import metrics, models

case_key = itemgetter("symbol", "cut")


def score(cases):
    for case in cases:
        case["errors"] = {m: metrics.errors(case, m) for m in case["predictions"]}
    return metrics.summarize(cases)


def _join(row, prediction, observed, through):
    status, reason = "resolved", models.start_gap(row)
    gap = reason or models.challenger_gap(row, observed)
    if reason:
        status = "abstained"
    elif not observed:
        status = "pending" if row["end"] > through else "missing"
        reason = "Target close outstanding" if status == "pending" else "No eligible target close"
    return dict(symbol=row["symbol"], cut=row["cut"], end=row["end"], price=row["price"],
                evidence=row["evidence"], status=status, reason=reason, predictions=prediction,
                challenger_eligible=gap is None, challenger_reason=gap,
                actual=observed["actual"] if observed else None,
                available_at=observed.get("available_at") if observed else None)


def evaluate(data: dict, cuts: list[str], *, progress=None, holdout=False, include_attributions=True) -> dict:
    groups = defaultdict(list)
    for row in data["rows"]:
        groups[row["cut"]].append(row)
    if not cuts or cuts != sorted(set(cuts)) or not set(cuts) <= groups.keys():
        raise ValueError("Select distinct, ordered signal dates in the dataset.")
    outcomes = {case_key(o): o for o in data["outcomes"]}
    through = data.get("through", max([max(groups)] + [o["end"] for o in data["outcomes"]]))
    past, train, results, windows = [], [], [], []
    for cut in sorted(groups):
        if cut > cuts[-1]:
            break
        # Never use holdout labels, even for a subsequent date in the same test.
        boundary = min(cut, cuts[0]) if holdout else cut
        eligible, history = models.settled_window(train, past, boundary)
        rows = sorted(groups[cut], key=lambda r: r["symbol"])
        inputs = [{k: r[k] for k in ("symbol", "cut", "end", "price", "features", "reason",
                                     "observed_cut") if k in r}
                  for r in rows]
        fitted, strict = models.forecast_window(eligible, inputs, history)
        for row, prediction, candidate in zip(rows, fitted, strict, strict=True):
            outcome = outcomes.get(case_key(row))
            case = _join(row, prediction, outcome, through)
            if case["status"] == "resolved" and (not holdout or cut < cuts[0]):
                train.append(dict(symbol=row["symbol"], cut=cut, end=row["end"], price=row["price"],
                                  features=row["features"], available_at=outcome["available_at"],
                                  challenger_eligible=case["challenger_eligible"],
                                  y=outcome["actual"]/row["price"]-1))
                past.append(dict(case, strict_predictions=candidate))
            if cut in cuts:
                if include_attributions and outcome and outcome.get("attributions"):
                    case["attributions"] = outcome["attributions"]
                results.append(case)
        if cut in cuts:
            windows.append(dict(cut=cut, training=len(eligible), calibration=len(history),
                                latest=max((t["end"] for t in eligible), default=None)))
            if progress:
                progress(len(windows), len(cuts))
    archived = {case_key(r): r["prices"] for r in data.get("originals", [])}
    for case in results:
        key = case_key(case)
        if key in archived:
            case["original"] = archived[key]
    return dict(cases=results, summary=score(results), manifest=models.manifest(), windows=windows)
