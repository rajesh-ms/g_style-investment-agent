"""Chronological contests. Each partition starts in cash."""

from statistics import fmean

from ..market_review import instant
from . import execution, metrics, ranking
from .universe import Market, window


def rules():
    return dict(version=3, models=ranking.settings(), cash=100000, fee=1, slippage_bps=5,
                participation=.001, limit=1.01, shuffles=[11, 29, 47], blocks=[3, 6, 12],
                resamples=10000, min_gain=.0005, extra_drawdown=.05, recovery_bounds=[0., 1.])


def check_sizes(size, top, mode):
    if (type(size) is not int or type(top) is not int or not 1 <= top < size <= 500
            or mode == "as_of" and (size, top) != (500, 50)):
        raise ValueError("Choose valid portfolio sizes; as-of research requires 50 of 500.")


def validate(policy, mode):
    required = {"cuts", "validation", "development", "locked"}
    if not isinstance(policy, dict) or not required <= policy.keys() <= required | {"size", "top"}:
        raise ValueError("Expected monthly dates and portfolio sizes.")
    cuts = policy["cuts"]
    if not isinstance(cuts, list) or not cuts or not all(isinstance(c, str) for c in cuts):
        raise ValueError("Specify one ordered monthly calendar.")
    windows = [window(c) for c in cuts]
    if any(a["end"] != b["first"] for a, b in zip(windows, windows[1:])):
        raise ValueError("Decision months must be consecutive.")
    start, dev, lock = (cuts.index(policy[k]) for k in ("validation", "development", "locked"))
    if start < 2 or dev - start < 2 or lock - dev < 2:
        raise ValueError("Allow at least two months for each development stage.")
    size, top = policy.get("size", 500), policy.get("top", 50)
    check_sizes(size, top, mode)
    if mode == "as_of" and policy["locked"] <= "2026-12-19":
        raise ValueError("Previously inspected dates are development evidence only.")
    return dict(policy, size=size, top=top)


def source(data):
    return {k: data[k] for k in ("name", "locator", "source", "release", "inactive_covered")}


def selection(snapshot, history, names, top, shuffle=None):
    history = [(s, o) for s, o in history if s["complete"] and o["complete"]
               and o["available_at"] and instant(o["available_at"]) <= instant(snapshot["cutoff"])]
    ranks = ranking.rank(snapshot, history, names, shuffle=shuffle)
    targets = {name: [r["id"] for r in order[:top]] if len(order) >= top else None
               for name, order in ranks.items()}
    targets["equal_weight"] = [r["id"] for r in snapshot["members"]] if snapshot["complete"] else None
    return dict(snapshot, rankings=ranks, targets=targets,
                training=[s["cut"] for s, _ in history])


def _decisions(market, policy, start, stops, names, *, shuffle=None):
    snapshots, selected = [], []
    for cut in policy["cuts"]:
        if stops and cut >= stops:
            break
        snapshot = market.snapshot(cut, policy["size"])
        if cut >= start and (not stops or snapshot["end"] < stops):
            history = [(s, market.outcome(s, snapshot["cutoff"])) for s in snapshots if s["end"] <= cut]
            selected.append(selection(snapshot, history, names, policy["top"], shuffle))
        snapshots.append(snapshot)
    return selected


def _account_index(month, bars, first, liquidate):
    def level(session, field):
        bar = bars[session].get("INDEX")
        return bar[field] if bar and not bar.get("halted") else None

    start = level(month["first"], "open") if first else month["index_close"]
    end = level(month["end"], "open") if liquidate else level(month["days"][-2], "close")
    return end / start - 1 if start and end else None


def period(state, month, name, bars, outcome, top, *, first, liquidate=False, **terms):
    row = execution.execute(state, month, month["targets"][name], bars, liquidate=liquidate, **terms)
    row.update(cut=month["cut"], index_return=_account_index(month, bars, first, liquidate),
               regime=month["regime"])
    if name in month["rankings"]:
        row["quality"] = metrics.quality(month["rankings"][name], month["members"], outcome["returns"], top)
    if not outcome["complete"] or not month["complete"]:
        row["complete"] = False
        row["issues"].append("Incomplete original cohort")
    return row


def _accounts(market, months, top, through, names=None, **terms):
    accounts = {name: [] for name in (names or months[0]["targets"])}
    for m in months:
        # Score only after the entire batch of intended positions has been frozen.
        outcome = market.outcome(m, through)
        m["outcome"] = outcome
        m["ideal_equal_return"] = fmean(outcome["returns"].values()) if outcome["complete"] else None
        bars = market.execution_bars(m)
        final = m is months[-1]
        instructions = dict(m, exit_liquidity=market.liquidity(m["days"][-2])) if final else m
        for name, periods in accounts.items():
            state = periods[-1]["state"] if periods else execution.initial()
            periods.append(period(state, instructions, name, bars, outcome, top,
                                  first=not periods, liquidate=final, **terms))
    return {n: dict(periods=ps, summary=metrics.summary(ps)) for n, ps in accounts.items()}


def _gain(accounts, first, second):
    pairs = list(zip(accounts[first]["periods"], accounts[second]["periods"], strict=True))
    if not pairs or not all(a["complete"] and b["complete"] and a["cut"] == b["cut"] for a, b in pairs):
        return None
    return fmean(a["net_return"] - b["net_return"] for a, b in pairs)


def _trials(stage, accounts):
    return [dict(stage=stage, model=model, mean_excess=_gain(accounts, model, "equal_weight"))
            for model in accounts if model != "equal_weight"]


def _best(trials, prefix=""):
    # Dict insertion order follows the frozen grid, simplest setting first.
    choices = [t for t in trials if t["model"].startswith(prefix) and t["mean_excess"] is not None]
    return max(choices, key=lambda t: t["mean_excess"])["model"] if choices else None


def develop(data, policy):
    market = Market(data)
    top, dev, lock = policy["top"], policy["development"], policy["locked"]
    validation = _decisions(market, policy, policy["validation"], dev, list(ranking.settings()))
    validation_accounts = _accounts(market, validation, top, window(dev)["cutoff"])
    trials = _trials("validation", validation_accounts)
    finalists = ["momentum", _best(trials, "ridge_"), _best(trials, "tree_")]
    names = [name for name in finalists if name]
    months = _decisions(market, policy, dev, lock, names)
    accounts = _accounts(market, months, top, window(lock)["cutoff"])
    comparisons = _trials("development", accounts)
    leader = _best(comparisons)
    comparator = _best(comparisons[:names.index(leader)]) if leader else None
    shuffles = []
    for seed in rules()["shuffles"]:
        randomized = _decisions(market, policy, dev, lock, names, shuffle=seed)
        placebo = _accounts(market, randomized, top, window(lock)["cutoff"])
        gains = {name: _gain(placebo, name, "momentum") for name in names[1:]}
        shuffles.append(dict(seed=seed, gains=gains))
    flagged = [name for name in names[1:] if all(
        s["gains"][name] is not None and s["gains"][name] > 0 for s in shuffles)]
    eligible = all(finalists) and all(t["mean_excess"] is not None for t in trials + comparisons)
    return dict(policy=policy, source=source(data), months=months, accounts=accounts,
                validation=dict(months=validation, accounts=validation_accounts),
                trials=trials + comparisons, leader=leader if eligible else None,
                comparator=comparator if eligible else None, complete=eligible,
                negative_control=dict(repetitions=len(shuffles), flagged=bool(flagged),
                                      flagged_models=flagged, runs=shuffles),
                decision=dict(verdict="development" if eligible else "inconclusive",
                              reason="Selection only. No locked result." if eligible
                              else "Incomplete validation or development evidence."))


def _liquid_half(months, top):
    result = []
    for m in months:
        members = m["members"][:len(m["members"]) // 2]
        eligible = {r["id"] for r in members}
        targets = {n: [r["id"] for r in order if r["id"] in eligible][:top]
                   for n, order in m["rankings"].items()}
        targets["equal_weight"] = [r["id"] for r in members]
        result.append(dict(m, members=members, targets=targets,
                           complete=m["complete"] and len(eligible) >= top))
    return result


def _stresses(market, months, accounts, top, leader, other):
    def replay(sample, **terms):
        if not sample or not all(m["complete"] for m in sample):
            return None
        runs = _accounts(market, sample, top, None, [leader, other], **terms)
        return _gain(runs, leader, other)

    gains = [a["net_return"] - b["net_return"] for a, b in
             zip(accounts[leader]["periods"], accounts[other]["periods"], strict=True)
             if a["complete"] and b["complete"]]
    without_best = fmean(sorted(gains)[:-1]) if len(gains) == len(months) > 1 else None
    return dict(double_cost=replay(months, fee=2., slippage_bps=10.), delay=replay(months, delay=1),
                liquid_half=replay(_liquid_half(months, top)), shift_start=replay(months[1:]),
                remove_best=without_best)


def _bounds(market, months, top, names, stresses):
    scenarios = []
    for recovery in rules()["recovery_bounds"]:
        runs = _accounts(market, months, top, None, set(names), recovery=recovery)
        # Payout assumptions may change portfolio value, never the observed labels.
        paths = [[dict(p, complete=all("unknown recovery" in issue or issue == "Incomplete original cohort"
                                      for issue in p["issues"]) and months[i]["complete"])
                  for i, p in enumerate(runs[n]["periods"])] for n in names]
        test = metrics.judge(*paths, stresses)
        scenarios.append(dict(recovery=recovery, verdict=test["verdict"],
                              equity={n: run["periods"][-1]["equity"] for n, run in runs.items()}))
    return scenarios


def evaluate(data, development):
    market = Market(data)
    policy = development["policy"]
    leader = development["leader"]
    # A development win by momentum can only test that control against equal weight.
    other = development["comparator"] or "equal_weight"
    names = [n for n in dict.fromkeys(["momentum", leader, other]) if n != "equal_weight"]
    months = _decisions(market, policy, policy["locked"], None, names)
    accounts = _accounts(market, months, policy["top"], None)
    stresses = _stresses(market, months, accounts, policy["top"], leader, other)
    compared = (leader, other, "equal_weight")
    periods = [accounts[n]["periods"] for n in compared]
    decision = metrics.judge(*periods, stresses)
    bounds = []
    if any(p["unknown_recovery"] for ps in periods for p in ps):
        bounds = _bounds(market, months, policy["top"], compared, stresses)
        if bounds[0]["verdict"] != bounds[1]["verdict"]:
            decision.update(verdict="invalid", reason="The result depends on unknown recovery.")
        else:
            decision.update(verdict="inconclusive", reason="Unresolved payout; estimated bounds only.")
    if leader == "momentum" or data["mode"] != "as_of" or development["negative_control"]["flagged"]:
        if decision["verdict"] == "paper":
            decision.update(verdict="inconclusive", reason="No eligible fitted model for paper promotion.")
    return dict(policy=policy, source=source(data), months=months, accounts=accounts, leader=leader,
                comparator=other, stresses=stresses, decision=decision, recovery_bounds=bounds,
                complete=all(p["complete"] for periods_ in periods for p in periods_),
                negative_control=development["negative_control"], trials=development["trials"])
