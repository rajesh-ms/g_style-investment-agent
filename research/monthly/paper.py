"""Paper decisions use server time. Settlement never changes a registered intent."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

from ..market_calendar import day
from ..market_review import instant
from ..studies import fingerprint
from . import execution, metrics, study
from .universe import Market, session_cutoff


def _opening(session):
    return datetime.combine(day(session), time(9, 30), ZoneInfo("America/New_York"))


def check_window(dates, now):
    if not instant(dates["cutoff"]) <= now < _opening(dates["first"]):
        raise ValueError("Outside the paper registration window.")


def _carry(previous, market, dates, policy, captures):
    prior = previous["result"]
    month, = prior["months"]
    if month["end"] != dates["first"] or prior["policy"] != policy:
        raise ValueError("Require consecutive months under the same policy.")
    if market.snapshot(month["cut"], policy["size"])["digest"] != month["digest"]:
        raise ValueError("Previous decision inputs changed.")
    bars = market.execution_bars(month)
    del bars[month["end"]]
    sources = _check_captures(bars, captures, previous["mode"] == "simulated") if month["mode"] == "as_of" else {}
    states, history = {}, {}
    for name, state in prior["states"].items():
        path = execution.execute(state, month, month["targets"][name], bars)
        if not path["complete"]:
            raise ValueError("Unreconciled account. Start a separate study.")
        states[name] = path["state"]
        path.update(cut=month["cut"], regime=month["regime"], index_return=None)
        history[name] = [*prior.get("history", {}).get(name, []), path]
    return states, history, _execution_digest(month, bars), sources


def _execution_digest(month, bars):
    # The exit auction is not known when the successor must freeze its intent.
    return fingerprint({s: {key: row["digest"] for key, row in bars[s].items()} for s in month["days"][:-1]})


def freeze(data, dates, size, top, previous, candidate, *, captures=()):
    if data["mode"] == "reconstruction" or not data["inactive_covered"]:
        raise ValueError("Paper registration needs reviewed dated evidence and inactive coverage.")
    study.check_sizes(size, top, data["mode"])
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
    if previous:
        states, paths, carried, sources = _carry(previous, market, dates, policy, captures)
    else:
        states = {n: execution.initial() for n in month["targets"]}
        paths, carried, sources = {}, None, {}
    intents = {n: execution.intent(states[n], month, targets) for n, targets in month["targets"].items()}
    return dict(source=study.source(data), policy=policy, months=[month],
                accounts={}, intents=intents, states=states, complete=False, history=paths,
                carried_digest=carried, daily_sources=sources,
                decision=dict(verdict="pending", reason="Awaiting the complete paper observation period."))


def _check_captures(bars, captures, simulated):
    witnessed = {}
    for entry in captures:
        request = entry["request"]
        if (entry["action"] != "monthly:import" or entry["status"] != "completed"
                or request.get("simulated") != simulated or not request.get("daily_digest")):
            continue
        session = request["through"]
        if instant(entry["finished_at"]) <= session_cutoff(day(session)):
            witnessed.setdefault((session, request["daily_digest"]), entry["dataset_id"])
    sources = {}
    for date, rows in bars.items():
        digest = fingerprint({key: r["digest"] for key, r in rows.items()})
        if (date, digest) not in witnessed:
            raise ValueError("Missing contemporaneous local capture of execution evidence.")
        sources[date] = witnessed[date, digest]
    return sources


def settle(data, registration, now, successor=None, *, captures, correction, history):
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
    if now < _opening(month["end"]):
        raise ValueError("The exit auction is pending.")
    bars = market.execution_bars(month)
    sources = {}
    if data["mode"] == "as_of":
        sources = _check_captures(bars, captures, registration["mode"] == "simulated")
    outcome = market.outcome(month, captured=bars if data["mode"] == "as_of" else None, correction=correction)
    execution_digest = _execution_digest(month, bars)
    if successor and successor["result"]["carried_digest"] != execution_digest:
        raise ValueError("The submitted execution differs from the carried paper account.")
    accounts = {}
    for name, state in prior["states"].items():
        if execution.intent(state, month, month["targets"][name]) != prior["intents"][name]:
            raise ValueError("The registered orders changed.")
        period = study.period(state, month, name, bars, outcome, policy["top"], first=not prior["history"])
        periods = []
        for carried in prior["history"].get(name, []):
            settled = history.get(carried["cut"])
            periods.append(settled["result"]["accounts"][name]["periods"][-1] if settled else carried)
        periods.append(period)
        accounts[name] = dict(periods=periods, summary=metrics.summary(periods),
                              latest=metrics.summary([period], starting_equity=prior["intents"][name]["equity"]))
    complete = all(a["periods"][-1]["complete"] for a in accounts.values())
    auctions = {day: fingerprint({key: row["digest"] for key, row in bars[day].items()})
                for day in (month["first"], month["end"])}
    return dict(source=study.source(data), policy=policy, months=[dict(month, outcome=outcome)],
                accounts=accounts, complete=complete, intents=prior["intents"], daily_sources=sources,
                execution_digest=execution_digest, auctions=auctions,
                decision=dict(verdict="observed" if complete else "incomplete",
                              reason="Paper observation only." if complete else "Unresolved group evidence."))
