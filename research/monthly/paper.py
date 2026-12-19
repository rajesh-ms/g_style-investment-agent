"""Paper decisions use server time. Settlement never changes a registered intent."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

from ..market_calendar import day
from ..market_review import instant
from . import execution, metrics, study
from .universe import Market


def check_window(dates, now):
    opening = datetime.combine(day(dates["first"]), time(9, 30), ZoneInfo("America/New_York"))
    if not instant(dates["cutoff"]) <= now < opening:
        raise ValueError("Outside the paper registration window.")


def _carry(previous, market, dates, policy):
    prior = previous["result"]
    month, = prior["months"]
    if month["end"] != dates["first"] or prior["policy"] != policy:
        raise ValueError("Require consecutive months under the same policy.")
    if market.snapshot(month["cut"], policy["size"])["digest"] != month["digest"]:
        raise ValueError("Previous decision inputs changed.")
    bars = market.bars(month["first"], month["days"][-2], dates["cutoff"])
    states = {}
    for name, state in prior["states"].items():
        path = execution.execute(state, month, month["targets"][name], bars)
        if not path["complete"]:
            raise ValueError("Unreconciled account. Start a separate study.")
        states[name] = path["state"]
    return states


def freeze(data, dates, size, top, previous, candidate):
    if (data["mode"] == "reconstruction" or not data["inactive_covered"]
            or data["mode"] == "as_of" and (size, top) != (500, 50)):
        raise ValueError("Paper registration needs reviewed dated evidence and inactive coverage.")
    if type(size) is not int or type(top) is not int or not 1 <= top < size <= 500:
        raise ValueError("Choose valid portfolio sizes.")
    if any(r["session"] > dates["cut"] or instant(r["retrieved_at"]) > instant(dates["cutoff"])
           for r in data["bars"] + data["listings"]):
        raise ValueError("Use only observations available by the decision cutoff.")
    policy = dict(size=size, top=top, candidate=candidate["id"] if candidate else None)
    market = Market(data)
    snapshot = market.snapshot(dates["cut"], size)
    names, history = ["momentum"], []
    if candidate:
        scored = candidate["result"]
        if (candidate["action"] != "evaluate" or candidate["mode"] != "as_of"
                or scored["decision"]["verdict"] != "paper" or candidate["rules"] != study.rules()
                or scored["months"][-1]["end"] >= dates["cut"]):
            raise ValueError("Require a completed passing evaluation before the paper month.")
        names += [n for n in (scored["leader"], scored["comparator"]) if n != "momentum"]
        for cut in scored["policy"]["cuts"]:
            prior = market.snapshot(cut, size)
            history.append((prior, market.outcome(prior, dates["cutoff"])))
    month = study.selection(snapshot, history, names, top)
    if snapshot["complete"] and any(not v for v in month["targets"].values()):
        raise ValueError("Missing training evidence for the registered model.")
    states = (_carry(previous, market, dates, policy) if previous
              else {n: execution.initial() for n in month["targets"]})
    intents = {n: execution.intent(states[n], month, targets) for n, targets in month["targets"].items()}
    return dict(source=study.source(data), policy=policy, months=[month],
                accounts={}, intents=intents, states=states, complete=False,
                decision=dict(verdict="pending", reason="Awaiting the complete paper observation period."))


def settle(data, registration, now):
    prior = registration["result"]
    month, = prior["months"]
    policy = prior["policy"]
    if data["mode"] != month["mode"]:
        raise ValueError("Cannot mix evidence origins.")
    if any(instant(row["retrieved_at"]) > now for row in data["bars"] + data["listings"]):
        raise ValueError("Later evidence is not eligible for settlement.")
    market = Market(data)
    if market.snapshot(month["cut"], policy["size"])["digest"] != month["digest"]:
        raise ValueError("Settlement does not match the decision snapshot.")
    if now.date().isoformat() < month["end"]:
        raise ValueError("The exit auction is pending.")
    outcome = market.outcome(month)
    bars = market.bars(month["first"], month["end"])
    accounts = {}
    for name, state in prior["states"].items():
        if execution.intent(state, month, month["targets"][name]) != prior["intents"][name]:
            raise ValueError("The registered orders changed.")
        period = study.period(state, month, name, bars, outcome, policy["top"])
        accounts[name] = dict(periods=[period], summary=metrics.summary([period]))
    complete = all(a["periods"][0]["complete"] for a in accounts.values())
    return dict(source=study.source(data), policy=policy, months=[dict(month, outcome=outcome)],
                accounts=accounts, complete=complete, intents=prior["intents"],
                decision=dict(verdict="observed" if complete else "incomplete",
                              reason="Paper observation only." if complete else "Unresolved group evidence."))
