"""Walk-forward fits: forecast before looking up any target price."""

from collections import defaultdict
from operator import itemgetter

from ..journal import canonical
from ..market_calendar import day
from ..market_review import instant
from . import direction, evidence, metrics, models, scenarios, transfer

case_key = itemgetter("symbol", "cut")


class IneligiblePanel(ValueError):
    """A valid receipt that cannot be used for this development comparison."""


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


def _vintages(outcome, sources):
    """Follow only the reviewed outcome's own revision chain."""
    chain = [outcome]
    source = sources.get(outcome.get("source"))
    seen = set()
    while source and source.get("supersedes"):
        if source["id"] in seen:
            raise ValueError("Cyclic outcome revision chain.")
        seen.add(source["id"])
        source = sources[source["supersedes"]]
        chain.append(dict(source=source["id"], actual=source["value"], available_at=source["retrieved_at"]))
    return reversed(chain)


def _panel(data, cuts, legacy):
    groups = defaultdict(list)
    for row in data["rows"]:
        groups[row["cut"]].append(row)
    if not cuts or cuts != sorted(set(cuts)) or not set(cuts) <= groups.keys():
        raise ValueError("Select distinct, ordered signal dates in the dataset.")
    for rows in groups.values():
        rows.sort(key=itemgetter("symbol"))
    if legacy:
        outcomes = {case_key(o): o for o in data["outcomes"]}
        through = data.get("through", max([max(groups)] + [o["end"] for o in data["outcomes"]]))
        versions = {key: [(o["actual"], o["available_at"])] for key, o in outcomes.items()}
        return groups, outcomes, through, versions
    through = max(groups)
    for o in data["outcomes"]:
        through = max(through, o["end"], (o["available_at"] or "")[:10])
    if "through" in data:
        through = day(data["through"]).isoformat()
    sources = {s["id"]: s for s in data["sources"]} if data.get("mode") == "as_of" else {}
    outcomes, versions = {}, {}
    for o in data["outcomes"]:
        if o["end"] > through:
            continue
        key = case_key(o)
        ready = None
        for version in _vintages(o, sources):
            if (version["available_at"] or "")[:10] > through:
                break
            # A successor cannot be used until every ancestor has arrived.
            ready = (version["available_at"] if ready is None
                     else max(ready, version["available_at"], key=instant))
            versions.setdefault(key, []).append((version["actual"], ready))
            outcomes[key] = version if version["actual"] is not None else None
    return groups, outcomes, through, versions


def _attach_references(data, outcomes, cases, include_attributions):
    archived = {case_key(r): r["prices"] for r in data.get("originals", [])}
    supplied = {case_key(o): o for o in data["outcomes"]}
    for case in cases:
        key = case_key(case)
        if key in archived:
            case["original"] = archived[key]
        outcome = outcomes.get(key)
        if outcome and outcome is not supplied[key]:
            case["outcome_source"] = outcome["source"]
        if include_attributions and outcome and outcome.get("attributions"):
            case["attributions"] = outcome["attributions"]


def verify_cases(data: dict, cuts: list[str], cases: list[dict], *, legacy=False) -> None:
    """Rebuild the ordered outcome joins from the snapshot without fitting models."""
    try:
        groups, outcomes, through, _ = _panel(data, cuts, legacy)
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


def evaluate(data: dict, cuts: list[str], *, progress=None, holdout=False, include_attributions=True,
             legacy=False, development=False) -> dict:
    if development and legacy:
        raise ValueError("Legacy receipts cannot be development runs.")
    groups, outcomes, through, versions = _panel(data, cuts, legacy)
    if development:
        roles = {}
        for row in data["rows"]:
            role = row.get("extension", False)
            issuer = row.get("issuer", row["symbol"])
            if type(role) is not bool or roles.setdefault(issuer, role) != role:
                raise IneligiblePanel("A training-only issuer must keep one role across dates and share classes.")
        if any(all(r.get("extension") for r in groups[cut]) for cut in cuts):
            raise IneligiblePanel("Each evaluation date needs a target issuer.")
    samples, results, windows = [], [], []
    for cut in sorted(groups):
        if cut > cuts[-1]:
            break
        # Never use holdout labels, even for a subsequent date in the same test.
        boundary = min(cut, cuts[0]) if holdout else cut
        eligible, history = models.settled_window(samples, samples, boundary)
        rows = groups[cut]
        # A later identity change affects the outcome join, never what was known at the cut.
        inputs = [dict({k: r[k] for k in ("symbol", "cut", "end", "price", "features",
                                         "observed_cut") if k in r},
                       reason=evidence.signal_reason(r) if data.get("mode") == "reconstruction"
                       else r.get("reason")) for r in rows]
        details = {} if cut in cuts and not legacy else None
        fitted, strict = models.forecast_window(eligible, inputs, history, details=details)
        if development:
            traces = models.development_window(eligible, inputs, history, fitted, details)
            if cut in cuts:
                probabilities = direction.window(history, traces)
                distributions = scenarios.window(eligible, inputs)
                transfers = transfer.window(history, inputs, traces)
        for i, (row, prediction, candidate) in enumerate(zip(rows, fitted, strict, strict=True)):
            outcome = outcomes.get(case_key(row))
            case = _join(row, prediction, outcome, through)
            if development:
                case["stages"] = traces[i]
                case["issuer"] = row.get("issuer", row["symbol"])
                case["extension"] = row.get("extension", False)
                breaks = data.get("identity_breaks", {}).get(row["symbol"], [])
                if not isinstance(breaks, list):
                    raise ValueError("Invalid security identity breaks.")
                if any(cut < day(d).isoformat() <= row["end"] for d in breaks):
                    case.update(status="missing", reason="Security identity break", actual=None,
                                available_at=None, challenger_eligible=False,
                                challenger_reason="Security identity break")
                    versions.pop(case_key(row), None)
            if case["status"] != "abstained" and (not holdout or cut < cuts[0]):
                replaced = None
                for actual, available in reversed(versions.get(case_key(row), [])):
                    if actual is not None:
                        sample = dict(case, actual=actual, available_at=available, superseded_at=replaced,
                                      status="resolved", features=row["features"], strict_predictions=candidate,
                                      reason=None, y=actual / row["price"] - 1)
                        samples.append(sample)
                    replaced = available
            if cut in cuts and not (development and case["extension"]):
                if development:
                    case["rise"] = probabilities[i]
                    case["transfer"] = transfers[i]
                    distributions_i = distributions[i] if traces[i] else {}
                    case["scenarios"] = {k: {field: value for field, value in dist.items()
                                              if field not in ("gross", "mass", "spread")}
                                         for k, dist in distributions_i.items()}
                    case["scenario_losses"] = {}
                    if case["status"] == "resolved" and case["challenger_eligible"]:
                        case["scenario_losses"] = {k: scenarios.loss(dist, case["actual"]/case["price"])
                                                   for k, dist in distributions_i.items()}
                results.append(case)
        if cut in cuts:
            windows.append(dict(cut=cut, training=len(eligible), calibration=len(history),
                                latest=max((t["end"] for t in eligible), default=None)))
            if details is not None:
                windows[-1]["models"] = details
            if progress:
                progress(len(windows), len(cuts))
    _attach_references(data, outcomes, results, include_attributions)
    return dict(cases=results, summary=score(results), manifest=models.manifest(development=development),
                windows=windows)
