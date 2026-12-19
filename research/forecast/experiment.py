"""Walk-forward fits: forecast before looking up any target price."""

from collections import defaultdict
from operator import itemgetter

from ..journal import canonical
from . import evidence, metrics, models

case_key = itemgetter("symbol", "cut")


def _errors(case):
    return {m: metrics.errors(case, m) for m in case["predictions"]}


def score(cases):
    for case in cases:
        case["errors"] = _errors(case)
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


def _panel(data, cuts):
    groups = defaultdict(list)
    for row in data["rows"]:
        groups[row["cut"]].append(row)
    if not cuts or cuts != sorted(set(cuts)) or not set(cuts) <= groups.keys():
        raise ValueError("Select distinct, ordered signal dates in the dataset.")
    for rows in groups.values():
        rows.sort(key=itemgetter("symbol"))
    outcomes = {case_key(o): o for o in data["outcomes"]}
    through = data.get("through", max([max(groups)] + [o["end"] for o in data["outcomes"]]))
    return groups, outcomes, through


def _attach_references(data, outcomes, cases, include_attributions):
    archived = {case_key(r): r["prices"] for r in data.get("originals", [])}
    for case in cases:
        key = case_key(case)
        if key in archived:
            case["original"] = archived[key]
        outcome = outcomes.get(key)
        if include_attributions and outcome and outcome.get("attributions"):
            case["attributions"] = outcome["attributions"]


def verify_cases(data: dict, cuts: list[str], cases: list[dict]) -> None:
    """Rebuild the ordered outcome joins from the snapshot without fitting models."""
    try:
        groups, outcomes, through = _panel(data, cuts)
        arms = models.manifest()["models"].keys()
        if not isinstance(cases, list) or any(c["predictions"].keys() != arms for c in cases):
            raise ValueError("Expected a complete forecast for every member.")
        rows = (row for cut in cuts for row in groups[cut])
        expected = [_join(row, case["predictions"], outcomes.get(case_key(row)), through)
                    for row, case in zip(rows, cases, strict=True)]
        # Early v1 receipts never joined notes, even if the archive supplied them.
        _attach_references(data, outcomes, expected, any("attributions" in c for c in cases))
        for rebuilt, case in zip(expected, cases, strict=True):
            for name, prediction in rebuilt["predictions"].items():
                models.verify_prediction(name, rebuilt["price"], prediction)
            rebuilt["errors"] = _errors(rebuilt)
            if canonical(rebuilt) != canonical(case):
                raise ValueError("Forecast case does not match the snapshot.")
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("Malformed forecast case or snapshot.") from exc


def evaluate(data: dict, cuts: list[str], *, progress=None, holdout=False, include_attributions=True) -> dict:
    groups, outcomes, through = _panel(data, cuts)
    past, train, results, windows = [], [], [], []
    for cut in sorted(groups):
        if cut > cuts[-1]:
            break
        # Never use holdout labels, even for a subsequent date in the same test.
        boundary = min(cut, cuts[0]) if holdout else cut
        eligible, history = models.settled_window(train, past, boundary)
        rows = groups[cut]
        # A later identity change affects the outcome join, never what was known at the cut.
        inputs = [dict({k: r[k] for k in ("symbol", "cut", "end", "price", "features",
                                         "observed_cut") if k in r},
                       reason=evidence.signal_reason(r) if data.get("mode") == "reconstruction"
                       else r.get("reason")) for r in rows]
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
                results.append(case)
        if cut in cuts:
            windows.append(dict(cut=cut, training=len(eligible), calibration=len(history),
                                latest=max((t["end"] for t in eligible), default=None)))
            if progress:
                progress(len(windows), len(cuts))
    _attach_references(data, outcomes, results, include_attributions)
    return dict(cases=results, summary=score(results), manifest=models.manifest(), windows=windows)
