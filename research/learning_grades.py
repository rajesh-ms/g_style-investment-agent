"""Grade recorded checks, not an imagined model verdict or a realized return."""

from decimal import Decimal

SCENARIOS = ("base", "disputed")


def _checks(messages):
    selected = {message["claim"] for message in messages}
    return [s for s in SCENARIOS if s in selected or "both" in selected]


def grade(case, trial):
    messages = trial["exchange"]
    # Sealed parallel reports contribute together. A revision replaces the
    # initial recommendations; a question or reply isn't a final selection.
    initial = _checks([m for m in messages if m["kind"] == "initial"])
    selected = (_checks(messages[-1:]) if messages and messages[-1]["kind"] == "revision"
                else initial)
    failed = trial["status"] == "failed"
    if failed:
        selected = []
    missing = [s for s in SCENARIOS if s not in selected]
    dispute = case["base"] != case["disputed"]
    unsupported = bool(dispute and len(selected) == 1 and len(case[selected[0]]) == 1)
    cause = None
    if case["gap"]:
        cause, finding = "data", case["gap"]
    elif failed:
        cause, finding = "execution", f"Protocol stopped: {trial['reason']}."
    elif not selected:
        cause, finding = "unresolved", "No final check selected. The record does not establish why."
    elif missing:
        if set(missing) & set(initial):
            cause, finding = "reasoning", "Revision dropped a check present in the sealed reports."
        else:
            cause, finding = "retrieval", "An available scenario was never selected for review."
    elif dispute:
        finding = "Both checks expose a change of leaders. Withhold a unique leader."
    else:
        finding = "Both checks retained. The leader set is unchanged."
    return {
        "selected": selected, "missing": missing, "cause": cause, "finding": finding,
        "covered": not missing, "abstained": trial["status"] == "completed" and not selected,
        "unsupported": unsupported, "dispute": dispute, "resolved": dispute and not missing,
    }


def _metrics(row):
    grade = row["grade"]
    return {"covered": grade["covered"], "failed": row["status"] == "failed",
            "unsupported": grade["unsupported"], "abstained": grade["abstained"],
            "resolved": grade["resolved"], **row["usage"]}


def _pair(row, base):
    current, before = _metrics(row), _metrics(base)
    change = {key: None if None in (value, before[key]) else int(value) - int(before[key])
              for key, value in current.items()}
    introduced = change["unsupported"] > 0 or (
        change["covered"] < 0 and row["grade"]["cause"] in ("retrieval", "reasoning"))
    regression = introduced or change["covered"] < 0 or change["failed"] > 0
    row.update(baseline_id=base["run_id"], difference=change, regression=regression,
               introduced_error=introduced)


def _summary(rows):
    def count(key):
        return sum(t["grade"][key] for t in rows)

    def usage(key):
        values = [t["usage"][key] for t in rows]
        return None if None in values else sum(values)

    return {
        "attempts": len(rows), "failures": sum(t["status"] == "failed" for t in rows),
        "blocked": sum(t["status"] == "blocked" for t in rows),
        "covered": count("covered"), "coverage": str(Decimal(count("covered")) / len(rows)),
        "abstentions": count("abstained"), "unsupported": count("unsupported"),
        "disputes": count("dispute"), "resolved_disputes": count("resolved"),
        "gained_disputes": sum(t["difference"]["resolved"] > 0 for t in rows),
        "lost_disputes": sum(t["difference"]["resolved"] < 0 for t in rows),
        "introduced_errors": sum(t["introduced_error"] for t in rows),
        "regressions": sum(t["regression"] for t in rows),
        "calls": usage("calls"), "tokens": usage("tokens"), "repairs": usage("repairs"),
        "latency_ms": usage("latency_ms"),
        "cost": None if any(t["usage"]["cost"] is None for t in rows) else "0",
    }


def report(plan, rows, protocols):
    baselines = {(t["case"], t["repetition"]): t for t in rows if t["protocol"] == "single"}
    for row in rows:
        row["grade"] = grade(plan["cases"][row["case"] - 1], row)
    for row in rows:
        _pair(row, baselines[row["case"], row["repetition"]])
    arms = {p: _summary([t for t in rows if t["protocol"] == p]) for p in protocols}
    return {**_summary(rows), "trials": rows, "protocols": arms}
