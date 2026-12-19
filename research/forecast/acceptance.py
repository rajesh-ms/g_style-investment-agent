"""Reconcile an independently frozen pilot. No oracle ever enters a model."""

from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from ..journal import Journal
from . import archive, experiment, pilot, ledger, models

CONTROLS = ("flat","technical","sec","combined")
_HALF_CENT = Decimal("0.005")


def _prices_match(a, b, *, exact=False):
    if a is None or b is None:
        return a is b
    if any(type(value) not in (int, float, Decimal) for value in (a, b)):
        return False
    left, right = Decimal(str(a)), Decimal(str(b))
    if not left.is_finite() or not right.is_finite():
        return False
    return left == right if exact else abs(left - right) < _HALF_CENT


def reconcile(cases, expected, abstentions):
    seen, missing = set(), set()
    pending = 0
    for case in cases:
        key = case["symbol"], case["cut"]
        if key in seen or key in missing:
            raise ValueError("Duplicate forecast.")
        if key in abstentions:
            ref = abstentions[key]
            if (case["status"] != "abstained" or not case["reason"]
                    or case["reason"] != ref["reason"] or case["end"] != ref["end"]
                    or not _prices_match(case["price"], ref["price"], exact=True)
                    or not _prices_match(case["actual"], ref["actual"], exact=True)):
                raise ValueError("Expected an abstention.")
            missing.add(key)
            continue
        original = expected.get(key)
        if not original or case.get("status") in ("failed", "abstained", "missing"):
            raise ValueError("Unexpected eligibility.")
        observed = [case["price"],case["actual"],*[case["predictions"][m]["point"] for m in CONTROLS]]
        saved = [original["price"],original["actual"],*original["forecast"]]
        for a, b in zip(observed, saved, strict=True):
            if not _prices_match(a, b):
                raise ValueError("Price parity failure.")
        if "end" in original and case["end"] != original["end"]:
            raise ValueError("Target mismatch.")
        pending += case["actual"] is None
        seen.add(key)
    if seen != set(expected) or missing != set(abstentions):
        raise ValueError("Missing controls.")
    return dict(matched=len(seen),pending=pending,abstained=len(missing))


def verify_pilot(config: Path, destination: Path, *, book=None) -> dict:
    cfg = archive.decode(config.read_bytes())
    root = config.parent
    files = ("forecast.py","replay_year.py","year-review/verified.json","forecast.json",
             "provenance.jsonl","sec/log.jsonl","company_tickers_exchange.json")
    for name in files:
        if sha256((root/name).read_bytes()).hexdigest() != cfg["pins"][name].lower():
            raise ValueError("Source version changed.")
    book = book or ledger.Ledger(Journal(destination/"verification.sqlite3"))
    key = str(uuid4())
    cuts = ["2025-09-18","2025-12-18","2026-03-18","2026-06-18","2026-12-18"]
    with book.writer(key):
        book.begin(key,dict(action="pilot",space="real",cuts=cuts,pins=cfg["pins"],
                            breaks=cfg["breaks"],models=models.manifest()))
        try:
            report = _check(root,cfg,destination,cuts)
        except Exception:
            book.finish(key,{"reason":"Pilot verification failed."},"failed")
            raise
        book.finish(key,report)
        return report


def _check(root,cfg,destination,cuts):
    data = pilot.load_pilot(root,cfg["breaks"])
    data["through"] = "2026-12-18"
    data["acceptance_pins"] = cfg["pins"]
    result = experiment.evaluate(data,cuts)
    prior = archive.decode((root/"year-review/verified.json").read_bytes(), parse_float=Decimal)
    pending = archive.decode((root/"forecast.json").read_bytes(), parse_float=Decimal)["stocks"]
    skipped = {(r["symbol"],r["cut"]):r for r in prior["missing"]}
    if sorted([s,c,r["end"]] for (s,c),r in skipped.items()) != sorted(cfg["abstentions"]):
        raise ValueError("Expected missing records changed.")
    expected = {(r["symbol"],r["cut"]):r for r in prior["rows"]}
    if len(expected) != cfg["historical"] or len(pending) != cfg["pending"]:
        raise ValueError("Coverage changed.")
    for symbol,r in pending.items():
        close = Decimal(str(r["close"]))
        expected[symbol,cuts[-1]] = dict(price=r["close"],actual=None,end="2027-03-31",
                                         forecast=[close * (1 + Decimal(str(p))) for p in r["p"]])
    report = reconcile(result["cases"],expected,skipped)
    # Join the frozen comparison only after the acceptance fit succeeds.
    for row in expected.values():
        row["forecast"] = [float(p) if isinstance(p, Decimal) else p for p in row["forecast"]]
    data["originals"] = [dict(symbol=k[0],cut=k[1],prices=dict(zip(CONTROLS,r["forecast"],strict=True)))
                         for k,r in expected.items()]
    report["dataset_id"] = archive.save(destination,data)
    report["windows"] = result["windows"]
    report["models"] = result["summary"]["models"]
    return report
