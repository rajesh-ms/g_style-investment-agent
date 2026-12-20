"""Local aggregate alarms. No new fits on holdouts, provider calls or actions."""

from datetime import datetime

from . import dates, development, ledger


def assess(study, now):
    comparison = study["comparison"]
    periods = comparison["dates"]
    review = comparison["probability"]["raw"]["review"]
    alerts = []
    # Settlement is two sessions past the end of the following quarter.
    # Don't ask the calendar for next year's sessions before they are due.
    due = [dates.signal(now.year-1, month) for month in (3, 6, 9, 12)]
    due.extend(dates.signal(now.year, month) for month in (3, 6) if month + 3 < now.month)
    latest_due = max(c for c in due if datetime.fromisoformat(dates.window(c)["deadline"]) <= now)
    if latest_due not in periods or not periods[latest_due]["n"]:
        alerts.append("stale")
    if review["unavailable"]:
        alerts.append("incomplete")
    if review["investigate"]:
        alerts.append("excess_brier")
    scored = [cut for cut, period in periods.items() if period["n"]]
    latest_scored = max(scored, default=None)
    if latest_scored:
        errors = periods[latest_scored]["paired_mape"]
        if errors["half"] > errors["incumbent"]:
            alerts.append("higher_mape")
    status = "investigate" if alerts else "pending" if review["pending"] else "current"
    return dict(mode=study["mode"], status=status, alerts=alerts, latest=max(periods),
                latest_due=latest_due, latest_scored=latest_scored, brier=review)


def check(lab, *, practice=False):
    space = "practice" if practice else "real"
    entries = lab.ledger.records()
    candidates = [r for r in entries.values() if r["action"] == "run" and r["status"] == "completed"
                  and r["request"]["space"] == space and len(r["request"]["cuts"]) >= 2]
    for entry in sorted(candidates, key=lambda r: (r["request"]["cuts"][-1], r["finished_at"]), reverse=True):
        if ledger.seen(entries, entry["request"]["cuts"], space=space):
            continue
        data = lab.data(entry["dataset_id"])
        try:
            development.check_panel(data, entry["request"]["cuts"])
        except ValueError:
            continue
        study = development.run(lab, entry["id"])
        return dict(assess(study, lab.ledger.clock()), parent=study["parent"])
    return dict(status="no_evidence", space=space, alerts=["no_eligible_receipt"])
