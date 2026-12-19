"""Registration and settlement rules for one complete quarterly cohort."""

from datetime import datetime
from decimal import Decimal, InvalidOperation

from ..market_calendar import close, day
from ..market_review import instant
from ..studies import fingerprint
from . import models
from .dates import window
from .evidence import check_source


def eligible(data: dict, cut: str, now: datetime, *, simulated=False) -> str:
    dates = window(cut)
    if not instant(dates["cutoff"]) <= now < instant(dates["next_open"]):
        raise ValueError("Outside the registration window.")
    if (day(data.get("through", cut)) > day(cut)
            or any(o["end"] >= dates["end"] for o in data["outcomes"])
            or any(r["cut"] > cut for r in data["rows"])):
        raise ValueError("Later evidence is already present.")
    if not any(r["cut"] == cut and models.start_gap(r) is None for r in data["rows"]):
        raise ValueError("Registration requires at least one pending forecast.")
    if simulated and data["mode"] == "fictional":
        return "simulated"
    if data["mode"] != "as_of":
        raise ValueError("A reconstruction cannot become a forward forecast.")
    return "simulated" if simulated else "forward"


def _mark(observation, end, now, instruments):
    if instruments is not None:
        instrument = instruments.get(observation["symbol"])
        if not instrument or observation.get("instrument") != instrument:
            raise ValueError("Settlement does not match the registered instrument.")
        terms = {key: value for key, value in observation.items() if key != "sha256"}
        if observation.get("reviewed") is not True or fingerprint(terms) != observation.get("sha256"):
            raise ValueError("Expected a reviewed settlement receipt matching the submitted terms.")
        check_source(observation, now)
    if (observation["session"] != end or observation["basis"] != "as_traded"
            or not observation["source"] or not close(day(end)) <= instant(observation["available_at"]) <= now):
        raise ValueError("Wrong price session, units or availability.")
    if observation["action"] not in ("none", "split"):
        return None
    try:
        price, ratio = Decimal(observation["close"]), Decimal(observation["split"])
        if (not price.is_finite() or not ratio.is_finite() or min(price, ratio) <= 0
                or (observation["action"] == "none") != (ratio == 1)):
            raise ValueError("Inconsistent settlement terms.")
        return float(price * ratio)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("Invalid settlement price.") from exc


def intake(cases, observations, now, *, instruments=None):
    dates = window(cases[0]["cut"])
    if not close(day(dates["end"])) <= now <= instant(dates["deadline"]):
        raise ValueError("Evidence intake is closed.")
    pending = {r["symbol"] for r in cases if r["status"] == "pending"}
    ids = {r["symbol"] for r in observations}
    if not ids or not ids <= pending or len(ids) != len(observations):
        raise ValueError("Expected distinct pending symbols.")
    for observation in observations:
        _mark(observation, dates["end"], now, instruments)


def resolve(cases: list[dict], observations: list[dict], now: datetime, *,
            admitted=(), correction=False, instruments=None) -> list[dict]:
    dates = window(cases[0]["cut"])
    if now < close(day(dates["end"])):
        raise ValueError("Target session still open.")
    late = not correction and now > instant(dates["deadline"])
    pending = {c["symbol"] for c in cases if c["status"] == "pending"}
    quotes = {r["symbol"]: r for r in [*admitted,*observations]}
    if (len(quotes) != len(observations)+len(admitted) or not pending or (late and observations)
            or not quotes.keys() <= pending
            or (not late and set(quotes) != pending)):
        raise ValueError("Confirm the entire cohort by the deadline, or expire without quotes.")
    results = []
    for case in cases:
        if case["status"] != "pending":
            results.append(case.copy())
        elif late and case["symbol"] not in quotes:
            results.append(dict(case, status="expired", reason="Evidence deadline missed"))
        else:
            quote = quotes[case["symbol"]]
            value = _mark(quote, case["end"], now, instruments)
            results.append(dict(case, actual=value, available_at=quote["available_at"],
                                status="resolved" if value else "abstained",
                                reason=None if value else "Unresolved corporate action"))
    return results
