"""Fictional offline copies of the private export formats."""

import gzip
import json
from datetime import date
from hashlib import sha256

import pytest

from research.market_calendar import sessions


def export(root, *, price=120, facts=None, missing=(), cik=42, report=None,
           document=None, splits=(), start=date(2024, 1, 1)):
    (root / "sec").mkdir(exist_ok=True)
    (root / "yahoo").mkdir(exist_ok=True)
    (root / "company_tickers_exchange.json").write_text(json.dumps({
        "fields": ["cik", "name", "ticker", "exchange"],
        "data": [[42, "Fictional", "FICT", "Nasdaq"]],
    }))
    quotes, filings = [], []

    def save(name, obj, url="https://source.invalid/data"):
        raw = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        receipt = dict(sha256=sha256(raw).hexdigest(), url=url, retrieved="2026-12-18T23:00:00Z")
        if name.endswith(".gz"):
            (root / "sec" / name).write_bytes(gzip.compress(raw))
            filings.append(dict(receipt, path=name))
        else:
            (root / "yahoo" / f"{name}.json").write_bytes(raw)
            quotes.append(dict(receipt, ticker=name))

    calendar = sessions(start, date(2025, 12, 31))
    for symbol in ("FICT", "QQQ"):
        closes = [100] * len(calendar)
        if symbol == "FICT":
            closes[-1] = price
            for offset in missing:
                closes[list(calendar).index("2025-09-18") - offset] = None
        save(symbol, {"chart": {"result": [{
            "meta": {"symbol": symbol, "currency": "USD"},
            "timestamp": [int(t.timestamp()) for t in calendar.values()],
            "indicators": {"quote": [{"close": closes}]},
            "events": {"splits": {str(i): s for i, s in enumerate(splits)}},
        }]}})
    save("FICT.facts.json.gz", {"cik": cik, "facts": {"us-gaap": facts or {}}})
    save("FICT.sub.json.gz", {"cik": "0000000042", "tickers": ["FICT"],
                              "filings": {"recent": report or {"form": []}}})
    if document:
        save("FICT.10-K.htm.gz", document,
             "https://source.invalid/Archives/edgar/data/42/000000004225000001/test.htm")
    for path, log in [("provenance.jsonl", quotes), ("sec/log.jsonl", filings)]:
        (root / path).write_text("".join(json.dumps(r) + "\n" for r in log))


@pytest.mark.parametrize("path", ["yahoo/FICT.json", "yahoo/QQQ.json",
                                  "sec/FICT.facts.json.gz", "sec/FICT.sub.json.gz"])
def test_changed_source_is_rejected(tmp_path, path):
    from research.forecast.pilot import load_pilot

    export(tmp_path)
    (tmp_path / path).write_bytes(gzip.compress(b"{}") if path.endswith("gz") else b"{}")
    with pytest.raises(ValueError, match="digest"):
        load_pilot(tmp_path, {})


def test_verified_bytes_from_wrong_issuer_are_rejected(tmp_path):
    from research.forecast.pilot import load_pilot

    export(tmp_path, cik=43)
    with pytest.raises(ValueError, match="issuer"):
        load_pilot(tmp_path, {})
    export(tmp_path)
    with pytest.raises(ValueError, match="break"):
        load_pilot(tmp_path, {"OTHER": ["2024-01-01"]})


def test_orphan_receipt_cannot_silently_shrink_membership(tmp_path):
    from research.forecast.pilot import load_pilot

    export(tmp_path)
    with (tmp_path / "provenance.jsonl").open("a") as stream:
        stream.write(json.dumps({"ticker": "GONE", "sha256": "0" * 64}) + "\n")
    with pytest.raises(ValueError, match="inventory"):
        load_pilot(tmp_path, {})


def at(data, cut="2025-09-18", key="rows"):
    return next(r for r in data[key] if r["cut"] == cut)


def test_schedule_includes_abstentions_and_is_independent_of_targets(tmp_path):
    from research.forecast.pilot import load_pilot

    export(tmp_path)
    first = load_pilot(tmp_path, {})
    assert first["mode"] == "reconstruction"
    assert {r["symbol"] for r in first["rows"]} == {"FICT"}
    assert first["rows"][0]["cut"] == "2016-03-18"
    assert first["rows"][0]["price"] is None
    assert first["rows"][0]["reason"]
    assert at(first, "2026-12-18")["end"] == "2027-03-31"
    assert at(first, "2025-03-18")["end"] == "2025-06-30"
    assert at(first)["price"] == 100
    assert at(first)["reason"]
    assert (at(first).keys() & {"actual", "y"}) == set()
    assert at(first, key="outcomes")["actual"] == 120
    export(tmp_path, price=7)
    revised = load_pilot(tmp_path, {})
    assert at(first) == at(revised)
    assert at(revised, key="outcomes")["actual"] == 7
    assert first["sources"] != revised["sources"]
    json.dumps(first, allow_nan=False)


def test_compatibility_window_does_not_fill_challenger_endpoints(tmp_path):
    from research.forecast.pilot import load_pilot

    export(tmp_path, missing=[21, 22, 23, 24])
    features = at(load_pilot(tmp_path, {}))["features"]
    assert [features[k] for k in ("mom", "trend", "long", "vol", "rsi")] == [0, 0, 0, 0, 50]
    assert features.get("lag1") is None and features.get("lag2") is None
    assert features["lag3"] == features["lag4"] == features["tech_benchmark"] == 0
    export(tmp_path, missing=[21, 22, 23, 24, 25])
    assert "252" in at(load_pilot(tmp_path, {}))["reason"]
    export(tmp_path)
    assert "identity" in at(load_pilot(tmp_path, {"FICT": ["2025-12-01"]}))["reason"].lower()


def test_legacy_identity_window_includes_weekend_quarter_end(tmp_path):
    from research.forecast.pilot import load_pilot

    export(tmp_path, start=date(2023, 1, 1))
    row = at(load_pilot(tmp_path, {"FICT": ["2024-06-30"]}), "2024-03-18")
    assert row["end"] == "2024-06-28"
    assert "identity" in row["reason"].lower()


@pytest.mark.parametrize("missing,first,next_day", [
    ([], "2024-09-17", "2024-09-18"),
    ([21], "2024-09-16", "2024-09-17"),
    ([21, 22, 23, 24], "2024-09-11", "2024-09-12"),
])
def test_identity_window_starts_at_first_retained_close(tmp_path, missing, first, next_day):
    from research.forecast.pilot import load_pilot

    export(tmp_path, missing=missing, facts=annual())
    assert at(load_pilot(tmp_path, {"FICT": [first]}))["reason"] is None
    row = at(load_pilot(tmp_path, {"FICT": [next_day]}))
    assert row["reason"] == "Security identity break"
    assert not row["features"]


def annual():
    facts = {}
    for tag, amount in {
        "Assets": 200, "StockholdersEquity": 80, "CashAndCashEquivalentsAtCarryingValue": 40,
        "Revenues": 100, "NetIncomeLoss": 10, "NetCashProvidedByUsedInOperatingActivities": 30,
    }.items():
        fact = dict(form="10-K", accn="0000000042-25-000001", filed="2025-02-01",
                    end="2024-12-31", val=amount)
        if tag in ("Revenues", "NetIncomeLoss", "NetCashProvidedByUsedInOperatingActivities"):
            fact["start"] = "2024-01-01"
        records = [fact]
        if tag in ("Revenues", "NetCashProvidedByUsedInOperatingActivities"):
            records.append(dict(fact, start="2023-01-01", end="2023-12-31",
                                val=80 if tag == "Revenues" else 20))
        facts[tag] = {"units": {"USD": records}}
    return facts


@pytest.mark.parametrize("has_filing", [True, False])
def test_future_identity_exclusion_preserves_cutoff_inputs(tmp_path, has_filing):
    from research.forecast.pilot import load_pilot

    export(tmp_path, facts=annual() if has_filing else {})
    original = at(load_pilot(tmp_path, {}))
    excluded = at(load_pilot(tmp_path, {"FICT": ["2025-12-01"]}))
    assert excluded["reason"] == "Security identity break"
    assert excluded["features"] == original["features"]
    assert excluded["evidence"] == original["evidence"]
    assert excluded["signal_gaps"] == original["signal_gaps"]
    assert excluded["signal_reason"] == original["reason"]


def test_only_pre_cut_filing_and_its_own_comparatives_enter_controls(tmp_path):
    from research.forecast.pilot import load_pilot

    facts = annual()
    export(tmp_path, facts=facts)
    row = at(load_pilot(tmp_path, {}))
    assert row["reason"] is None
    assert row["filing"] == "2025-02-01"
    keys = ["growth", "margin", "capital", "roa", "flow", "liquidity"]
    assert [row["features"][k] for k in keys] == pytest.approx([.25, .1, .4, .05, 30/366*365/200, .2])
    for item in facts.values():
        records = item["units"]["USD"]
        records.append(dict(records[0], filed="2025-09-18", accn="new", form="10-K/A", val=1))
    export(tmp_path, facts=facts)
    data = load_pilot(tmp_path, {})
    assert at(data) == row
    assert at(data, "2025-12-18")["features"]["capital"] == 1
    assert at(data, "2025-12-18")["features"]["growth"] is None
    assert {e["source"] for e in row["evidence"]} >= {
        "yahoo/FICT.json", "sec/FICT.facts.json.gz", "yahoo/QQQ.json"}


def test_sparse_or_stale_filing_abstains(tmp_path):
    from research.forecast.pilot import load_pilot

    facts = annual()
    export(tmp_path, facts={k: facts[k] for k in ("Assets", "StockholdersEquity")})
    assert at(load_pilot(tmp_path, {}))["reason"] == "Fewer than two usable SEC ratios"
    for tag in ("Assets", "StockholdersEquity", "CashAndCashEquivalentsAtCarryingValue"):
        facts[tag]["units"]["USD"][0]["end"] = "2024-05-01"
    export(tmp_path, facts={k: v for k, v in facts.items() if "start" not in v["units"]["USD"][0]})
    assert "450" in at(load_pilot(tmp_path, {}))["reason"]


def annual_with_eps():
    facts = annual()
    eps = dict(facts["NetIncomeLoss"]["units"]["USD"][0], val=5)
    facts["EarningsPerShareDiluted"] = {"units": {"USD/shares": [eps]}}
    return facts


def test_annual_multiple_and_cash_flow_require_comparable_contexts(tmp_path):
    from research.forecast.pilot import load_pilot

    facts = annual_with_eps()
    export(tmp_path, facts=facts)
    row = at(load_pilot(tmp_path, {}))
    assert row["features"]["fund_annual_pe"] == 20
    assert row["features"]["fund_cfo_yoy"] == .5
    facts["NetCashProvidedByUsedInOperatingActivities"]["units"]["USD"][1]["start"] = "2023-07-01"
    export(tmp_path, facts=facts, splits=[{"date": 1743465600, "numerator": 2, "denominator": 1}])
    row = at(load_pilot(tmp_path, {}))
    assert row["reason"] is None
    assert row["features"].get("fund_annual_pe") is None
    assert "split" in row["signal_gaps"]["fund_annual_pe"]
    assert row["features"].get("fund_cfo_yoy") is None


@pytest.mark.parametrize("ratios,expected", [
    ([(2, 1)], 40),
    ([(1, 5)], 4),
    ([(3, 2), (1, 5)], 6),
])
def test_later_splits_restore_only_annual_pe_units(tmp_path, ratios, expected):
    from research.forecast.pilot import load_pilot

    facts = annual_with_eps()
    export(tmp_path, facts=facts)
    baseline = load_pilot(tmp_path, {})
    splits = [dict(date=stamp, numerator=n, denominator=d)
              for stamp, (n, d) in zip([1759276800, 1761955200], ratios)]
    export(tmp_path, facts=facts, splits=splits)
    data = load_pilot(tmp_path, {})
    row = at(data)
    assert row["features"] == {**at(baseline)["features"], "fund_annual_pe": expected}
    assert row["price"] == 100
    assert at(data, key="outcomes") == at(baseline, key="outcomes")
    receipt = next(e for e in row["evidence"] if e["label"] == "fund_annual_pe")
    assert receipt["value"] == expected
    assert receipt["price_source"] == "yahoo/FICT.json"
    assert "split" in at(data, "2025-12-18")["signal_gaps"]["fund_annual_pe"]


@pytest.mark.parametrize("events", [
    [{"date": 1759276800}],
    [{"date": 1759276800, "numerator": 2, "denominator": 0}],
    [{"date": 1759276800, "numerator": -1, "denominator": 2}],
    [{"date": 1759276800, "numerator": True, "denominator": 2}],
    [{"date": 1759276800, "numerator": 1e308, "denominator": 1}],
    [{"date": 1759276800, "numerator": 1e308, "denominator": 1e-30}],
    [{"date": 1759276800, "numerator": 1e-30, "denominator": 1e308}],
    [{"date": 1759276800, "numerator": 2, "denominator": 1, "splitRatio": "1:2"}],
    [{"date": 1759276800, "numerator": n, "denominator": 1} for n in (2, 3)],
    [{"numerator": 2, "denominator": 1}],
    [{"date": 1798761600, "numerator": 2, "denominator": 1}],  # Beyond the export.
])
def test_uncertain_split_basis_withholds_only_pe(tmp_path, events):
    from research.forecast.pilot import load_pilot

    export(tmp_path, facts=annual_with_eps(), splits=events)
    row = at(load_pilot(tmp_path, {}))
    assert row["reason"] is None and row["price"] == 100
    assert row["features"]["capital"] == .4
    assert row["features"].get("fund_annual_pe") is None
    assert "split" in row["signal_gaps"]["fund_annual_pe"]
    assert all(e["label"] != "fund_annual_pe" for e in row["evidence"])


def test_risk_section_must_be_dated_and_bound_to_the_submission(tmp_path):
    from research.forecast.pilot import load_pilot

    report = dict(form=["10-K"], filingDate=["2025-09-18"], reportDate=["2024-12-31"],
                  accessionNumber=["0000000042-25-000001"], primaryDocument=["test.htm"])
    document = (b"<html><body>Item 1A. Risk Factors<script>loss</script>" +
                b"Loss is possible under unusually difficult conditions for our business. " * 12 +
                b"Item 1B. Other loss loss loss</body></html>")
    export(tmp_path, facts=annual(), report=report, document=document)
    data = load_pilot(tmp_path, {})
    assert "text_risk_density" not in at(data)["features"]
    later = at(data, "2025-12-18")
    assert later["features"]["text_risk_density"] == pytest.approx(.1)
    evidence = next(e for e in later["evidence"] if e["label"] == "text_risk_density")
    assert evidence["filed"] == "2025-09-18"
    assert evidence["source"] == "sec/FICT.10-K.htm.gz"
    assert "possible" not in json.dumps(later)
    report["primaryDocument"] = ["other.htm"]
    export(tmp_path, facts=annual(), report=report, document=document)
    with pytest.raises(ValueError, match="document"):
        load_pilot(tmp_path, {})
