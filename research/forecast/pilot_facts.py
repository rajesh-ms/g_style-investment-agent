"""Compatibility ratios from filing-local contexts, in frozen tag order."""

from collections import defaultdict
from datetime import date
from math import isfinite


_TAGS = {
    "sales": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
              "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax",
              "Revenue", "RevenuesNetOfInterestExpense"),
    "profit": ("NetIncomeLoss", "ProfitLoss"),
    "operating": ("OperatingIncomeLoss",),
    "assets": ("Assets",),
    "equity": ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
               "Equity"),
    "cash": ("CashAndCashEquivalentsAtCarryingValue", "CashAndCashEquivalents"),
    "cfo": ("NetCashProvidedByUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivities"),
}
RATIOS = ("growth", "margin", "capital", "roa", "flow", "liquidity")


def age(later, earlier):
    return (date.fromisoformat(later) - date.fromisoformat(earlier)).days


def _duration(key, record):
    if key in ("assets", "equity", "cash"):
        return 0
    if "start" not in record:
        return None
    days = age(record["end"], record["start"]) + 1
    if record["form"].startswith("10-Q"):
        valid = 75 <= days <= 105 or (key == "cfo" and 150 <= days <= 290)
    else:
        valid = 340 <= days <= 385
    return days if valid else None


def _summarize(contexts, filed, acc, form):
    period = max(end for series in contexts.values() for end, _, _ in series)
    values, tags, prior = {}, {}, {}
    for key, options in _TAGS.items():
        for tag in options:
            series = contexts.get(tag, ())
            current = {(length, val) for end, length, val in series if end == period}
            if not current:
                continue
            if len(current) != 1:
                break  # ambiguous preferred tag; no lower-priority substitution
            days, values[key] = current.pop()
            tags[key] = tag
            if key == "cfo":
                cfo_days = days
            matches = {v for end, length, v in series
                       if abs(days - length) <= 10 and 350 <= age(period, end) <= 380}
            if len(matches) == 1:
                prior[key] = matches.pop()
            break
    if len(tags) < 2:
        return None
    ratios = dict.fromkeys(RATIOS)
    if values.get("sales", 0) > 0:
        if prior.get("sales", 0) > 0:
            ratios["growth"] = values["sales"] / prior["sales"] - 1
        if "profit" in values:
            ratios["margin"] = values["profit"] / values["sales"]
    assets = values.get("assets", 0)
    if assets > 0:
        if "equity" in values:
            ratios["capital"] = values["equity"] / assets
        if "profit" in values:
            ratios["roa"] = values["profit"] / assets * (4 if form.startswith("10-Q") else 1)
        if "cfo" in values:
            ratios["flow"] = values["cfo"] * 365 / cfo_days / assets
        if "cash" in values:
            ratios["liquidity"] = values["cash"] / assets
    trend = None
    if prior.get("cfo") and "cfo" in values:
        trend = (values["cfo"] - prior["cfo"]) / abs(prior["cfo"])
    return dict(filing=filed, accession=acc, form=form, period=period, tags=tags, ratios=ratios,
                trend=trend)


def filings(taxonomy):
    groups = defaultdict(lambda: defaultdict(list))
    for key, options in _TAGS.items():
        for tag in options:
            for r in taxonomy.get(tag, {}).get("units", {}).get("USD", []):
                if r["form"] not in ("10-K", "10-Q", "20-F", "40-F", "10-K/A", "10-Q/A"):
                    continue
                days = _duration(key, r)
                if days is None or r["filed"] < "2014-01-01":
                    continue
                if not isfinite(r["val"]):
                    raise ValueError("Non-finite SEC value")
                group = groups[r["filed"], r["accn"], r["form"]]
                group[tag].append((r["end"], days, r["val"]))
    # EPS must never change the compatibility filing selection or its period.
    eps = defaultdict(set)
    for tag in ("EarningsPerShareDiluted", "DilutedEarningsLossPerShare"):
        for r in taxonomy.get(tag, {}).get("units", {}).get("USD/shares", []):
            if r["form"] in ("10-K", "10-K/A", "20-F", "40-F") and _duration("eps", r):
                eps[r["filed"], r["accn"], r["form"], r["end"]].add(r["val"])
    result = []
    for identity, contexts in groups.items():
        if item := _summarize(contexts, *identity):
            values = eps.get((*identity, item["period"]), ())
            item["eps"] = next(iter(values)) if len(values) == 1 else None
            result.append(item)
    return result


def latest(records, cut):
    eligible = (r for r in records if r["filing"] < cut and r["period"] <= cut)
    return max(eligible, key=lambda r: (r["period"], r["filing"]), default=None)
