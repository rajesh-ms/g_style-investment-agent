"""Attach display metadata after verifying a saved result, never during fitting."""

from .dates import window
from .experiment import case_key


def _price(label, value, period, source):
    return dict(id=label, label=label, value=value, unit="USD", period=period, source=source)


def annotate(cases, data, settlements=()):
    rows = {case_key(row): row for row in data["rows"]}
    outcomes = {case_key(row): row for row in data["outcomes"]}
    quotes = {q["symbol"]: q for q in settlements}
    locators = {s["id"]: s["locator"] for s in data["sources"]
                if isinstance(s, dict) and isinstance(s.get("id"), str) and isinstance(s.get("locator"), str)}
    for case in cases:
        key = case_key(case)
        row = rows[key]
        outcome = outcomes.get(key, {})
        case["cutoff"] = window(case["cut"])["cutoff"]
        case["observed_cut"] = row.get("observed_cut", case["cut"])
        case["observed_end"] = outcome.get("observed_end", case["end"])
        entries = case["evidence"]
        # Older pilot archives store a single quote history per symbol.
        history = f"yahoo/{case['symbol']}.json"
        fallback = history if data.get("name") == "pilot" and history in locators else None
        start = row.get("source", fallback)
        end = case.get("outcome_source", outcome.get("source", fallback))
        if start and case["price"] is not None:
            entries.append(_price("Starting close", case["price"], case["observed_cut"], start))
        if end and case["actual"] is not None and not settlements:
            entries.append(_price("Actual close", case["actual"], case["observed_end"], end))
        for entry in entries:
            source = entry.get("source") if isinstance(entry, dict) else None
            if isinstance(source, str) and source in locators:
                entry["locator"] = locators[source]
        # Settlement source IDs are independent of the registration archive.
        quote = quotes.get(case["symbol"])
        if quote and case["actual"] is not None and isinstance(quote["source"], str):
            label = "Actual close (starting share units)" if quote["action"] == "split" else "Actual close"
            price = _price(label, case["actual"], quote["session"], quote["source"])
            price["available_at"] = case["available_at"]
            if (isinstance(quote.get("locator"), str) and quote.get("reviewed") is True
                    and quote.get("use") is True and quote.get("retain") is True):
                price["locator"] = quote["locator"]
            entries.append(price)
