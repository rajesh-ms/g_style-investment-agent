"""Fictional, offline checks at the two M13 boundaries."""

import json
from copy import deepcopy
from hashlib import sha256
from datetime import date

import pytest

from research.forecast.signals import enrich, technical
from research.market_calendar import sessions


def dataset(**fields):
    row = dict(symbol="EXAMPLE", cut="2026-12-18", end="2027-03-31", price=55,
               features={"mom": .2}, evidence=[], reason=None, split="A", sector="tools")
    return dict(version=1, name="Example", mode="fictional", sources=[{"id": "pilot"}],
                rows=[row | fields], outcomes=[])


def obs(key, kind, value, period="2026-12-01", at="2026-12-02T13:00:00Z", **changes):
    record = dict(id=key, kind=kind, instrument="EXAMPLE", period=period, value=value,
                  unit="fraction", available_at=at, retrieved_at=at, rights="use-retain",
                  version="1", source="fiction", locator=key, revision=1) | changes
    encoded = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return record | {"digest": sha256(encoded.encode()).hexdigest()}


def test_frozen_release():
    data = dataset()
    first = obs("initial", "inflation", .02, instrument="inflation")
    second = obs("update", "inflation", .04, at="2026-12-18T22:00:00Z",
                 instrument="inflation", revision=2, supersedes="initial")
    future = obs("late", "inflation", .99, at="2026-12-18T22:00:00.001Z",
                 instrument="inflation", revision=3, supersedes="update")
    frozen = enrich(data, [first, second])
    assert frozen == enrich(data, [future, second, first, first])
    row = frozen["rows"][0]
    assert row["features"]["macro_inflation"] == .04
    assert "macro_inflation" not in row["signal_gaps"]
    assert row["evidence"][0]["inputs"] == ["update"]
    assert row["evidence"][0]["unit"] == "fraction"
    assert row["evidence"][0]["lag_days"] == [17]
    assert [s["id"] for s in frozen["sources"]] == ["pilot", "initial", "update"]
    assert frozen["sources"][-1]["available_at"] == second["available_at"]
    json.dumps(frozen, allow_nan=False)


def test_enriched_as_of_evidence_resolves_in_archive():
    from research.forecast.archive import validate

    data = dataset(features={}, entered="2026-01-02", known_at="2026-01-02T14:00:00Z",
                   available_at="2026-12-18T21:01:00Z", source="pilot")
    data.update(mode="as_of", reviewed=True, basis="as_traded")
    price = obs("pilot", "close", 55, period="2026-12-18", at="2026-12-18T21:01:00Z",
                unit="USD", basis="as_traded")
    data["sources"] = [dict(price,use=True,retain=True,sha256=price["digest"])]
    validate(data)
    updated = enrich(data, [obs("r", "rate", .03, instrument="rate")])
    validate(updated)
    assert updated["rows"][0]["evidence"][0]["source"] == "r"


def test_repeated_enrichment_cannot_duplicate_or_rebind_an_id():
    report = event("n", "growth")
    data = enrich(dataset(), [report])
    assert enrich(data, [report]) == data
    with pytest.raises(ValueError, match="source"):
        enrich(dataset(), [event("pilot", "decline")])
    with pytest.raises(ValueError, match="source"):
        enrich(dataset(), [report, obs("n", "rate", .02, instrument="rate")])
    with pytest.raises(ValueError, match="feature"):
        enrich(dataset(features={"text_sentiment": -1}), [report])


@pytest.mark.parametrize(("change", "reason"), [
    (dict(period="2026-08-01"), "stale"),
    (dict(rights="view"), "rights"),
    (dict(version=""), "metadata"),
    (dict(at="2026-12-02T13:00:00"), "timestamp"),
    (dict(retrieved_at="2026-12-20T12:00:00Z"), "missing"),
    (dict(retrieved_at="2026-12-02T12:00:00Z"), "timestamp"),
    (dict(period="2026-12-03"), "period"),
    (dict(revision=2, supersedes="lost"), "revision"),
    (dict(unit="USD"), "unit"),
    (dict(instrument="different"), "missing"),
    (dict(value=True), "value"),
    (dict(tamper=True), "digest"),
    (dict(conflicting=True), "revision"),
])
def test_ineligible_vintage(change, reason):
    options = dict(value=.03, instrument="inflation") | change
    conflict = options.pop("conflicting", False)
    tamper = options.pop("tamper", False)
    release = obs("r", "inflation", **options)
    if tamper:
        release["value"] = .8
    observations = [release]
    if conflict:
        observations.append(obs("r2", "inflation", .07, instrument="inflation"))
    snapshot = enrich(dataset(), observations)
    row = snapshot["rows"][0]
    assert row["signal_gaps"]["macro_inflation"] == reason
    assert "macro_inflation" not in row["features"]
    assert snapshot["sources"] == [{"id": "pilot"}]


def test_absent_is_not_neutral():
    data = dataset(reason="missing control")
    original = deepcopy(data)
    new = enrich(data, [])
    row = new["rows"][0]
    assert row["features"] == {"mom": .2}
    assert row["reason"] == "missing control"
    assert set(row["signal_gaps"]) >= {
        "text_sentiment", "fund_surprise", "macro_rate", "tech_relative", "lag4"
    }
    row["features"].clear()
    assert data == original


def test_pilot_gaps_survive_and_fallback_price_is_not_contemporaneous():
    data = dataset(signal_gaps={"fund_annual_pe": "price basis"}, observed_cut="2026-12-17")
    row = enrich(data, [dollars("annual", "eps_ttm", 5)])["rows"][0]
    assert row["signal_gaps"]["fund_annual_pe"] == "price basis"
    assert row["signal_gaps"]["fund_pe"] == "price"
    assert "fund_pe" not in row["features"]


def test_rate_change_compares_periods_not_revisions():
    releases = [
        obs("old", "rate", .04, period="2026-11-30", instrument="rate"),
        obs("new", "rate", .03, instrument="rate"),
        obs("spread", "spread", .017, "2026-12-04", "2026-12-04T20:00:00Z", instrument="spread"),
    ]
    features = enrich(dataset(), releases)["rows"][0]["features"]
    assert features["macro_rate"] == .03
    assert features["macro_rate_change"] == pytest.approx(-.01)
    assert features["macro_spread"] == .017
    old = obs("old-spread", "spread", .017, instrument="spread")
    assert enrich(dataset(), [old])["rows"][0]["signal_gaps"]["macro_spread"] == "stale"


def dollars(key, kind, value, **changes):
    fields = dict(unit="USD/share", basis="diluted", split="A", period="2026-09-30")
    return obs(key, kind, value, **(fields | changes))


@pytest.mark.parametrize(("changes", "expected"), [
    ({}, .25),
    ({"at": "2026-12-02T13:00:00Z"}, None),
    ({"retrieved_at": "2026-12-02T13:01:00Z"}, None),
    ({"basis": "adjusted"}, None),
    ({"split": "B"}, None),
    ({"period": "2026-06-30"}, None),
    ({"sector": "banks"}, None),
    ({"instrument": "EXAMPLE-OLD"}, None),
])
def test_consensus_must_be_recorded_before_original_release(changes, expected):
    terms = {"at": "2026-12-01T13:00:00Z"} | changes
    records = [
        dollars("eps", "eps", 2.5),
        dollars("prior", "consensus", 2, **terms),
        dollars("after", "consensus", 4, at="2026-12-03T13:00:00Z",
                revision=2, supersedes="prior", period=terms.get("period", "2026-09-30")),
    ]
    row = enrich(dataset(), records)["rows"][0]
    assert row["features"].get("fund_surprise") == expected
    if expected is not None:
        assert row["evidence"][0]["inputs"] == ["eps", "prior"]
    else:
        assert row["signal_gaps"]["fund_surprise"] != "missing"


@pytest.mark.parametrize(("value", "changes", "expected"), [
    (5, {}, 11), (-5, {}, None), (0, {}, None), (5, {"split": "other"}, None),
    (5, {"period": "2026-06-30"}, None), (5, {"basis": "basic"}, None),
])
def test_pe_needs_compatible_positive_trailing_earnings(value, changes, expected):
    record = dollars("annual", "eps_ttm", value, **changes)
    row = enrich(dataset(), [record])["rows"][0]
    assert row["features"].get("fund_pe") == expected
    if expected:
        assert row["evidence"][0]["price"] == 55
        assert row["evidence"][0]["unit"] == "multiple"


@pytest.mark.parametrize(("changes", "expected"), [
    ({}, -.25), ({"basis": "inverse"}, None), ({"period": "2027-03-31"}, None),
    ({"split": "B"}, None), ({"value": [5, 1]}, None),
])
def test_guidance_revision_rejects_inverted_or_incomparable_ranges(changes, expected):
    base = dollars("g1", "guidance", [3, 5], period="2026-12-31")
    terms = dict(value=[2, 4], period="2026-12-31", at="2026-12-12T13:00:00Z",
                 revision=2, supersedes="g1") | changes
    update = dollars("g2", "guidance", **terms)
    row = enrich(dataset(), [update, base])["rows"][0]
    assert row["features"].get("fund_guidance") == expected
    if expected is None:
        assert row["signal_gaps"]["fund_guidance"] in ("basis", "revision", "split", "value")


@pytest.mark.parametrize(("mode", "filing", "basis", "expected"), [
    ("reconstruction", "2026-12-17", "quarter", .5),
    ("reconstruction", "2026-12-18", "quarter", None),
    ("as_of", "2026-12-17", "quarter", None),
    ("reconstruction", "2026-12-17", "annual", None),
])
def test_cash_flow_needs_comparable_filings(mode, filing, basis, expected):
    old = obs("old", "cash_flow", 20, "2025-09-30", "2025-11-01T13:00:00Z",
              unit="USD", basis=basis)
    recent = obs("new", "cash_flow", 30, "2026-09-30", filing, unit="USD", basis="quarter",
                 retrieved_at="2026-12-18T12:00:00Z")
    new = enrich(dataset() | {"mode": mode}, [old, recent])
    assert new["rows"][0]["features"].get("fund_cash_flow") == expected
    if expected:
        assert next(s for s in new["sources"] if s["id"] == "new")["available_at"] == filing


@pytest.mark.parametrize("stock_closes", [0, 1])
def test_benchmark_replays_without_a_stock_return(tmp_path, stock_closes):
    from research.forecast import archive

    days = list(sessions(date(2026, 11, 1), date(2026, 12, 18)))[-22:]
    window = dict(period=days[-1], at="2026-12-18T21:05:00Z", basis="adjusted")
    records = [obs("b", "benchmark", [100]*21 + [104], unit="index",
                   instrument="benchmark", sessions=days, **window)]
    if stock_closes:
        records.append(obs("p", "prices", [55], unit="USD", split="A", sessions=days[-1:], **window))
    snapshot = enrich(dataset() | {"mode": "reconstruction"}, records)
    row = snapshot["rows"][0]
    assert row["features"]["tech_benchmark"] == pytest.approx(.04)
    assert row["evidence"][0]["inputs"] == ["b"]
    assert "lag1" not in row["features"] and "tech_relative" not in row["features"]
    assert archive.load(tmp_path, archive.save(tmp_path, snapshot)) == snapshot


@pytest.mark.parametrize(("change", "reason"), [
    ("valid", None), ("other", "sector"), ("split", "split"), ("gap", "sessions"),
    ("late", "missing"), ("stale", "stale"), ("wrong-close", "price"),
])
def test_sector_strength_requires_dated_membership_and_aligned_closes(change, reason):
    days = list(sessions(date(2026, 8, 1), date(2026, 12, 18)))[-85:]
    window = dict(period=days[-1], at="2026-12-18T21:05:00Z", sessions=days, basis="adjusted")
    membership = obs("member", "membership", "other" if change == "other" else "tools",
                     unit="sector", period="2025-11-01" if change == "stale" else "2026-12-01")
    prices = obs("p", "prices", [50]*84 + [56 if change == "wrong-close" else 55],
                 unit="USD", split="B" if change == "split" else "A", **window)
    market = obs("b", "benchmark", [100]*84 + [101], unit="index", instrument="benchmark", **window)
    if change == "gap":
        window["sessions"] = days[:-5] + days[-4:]
    if change == "late":
        window["at"] = "2026-12-18T22:00:01Z"
    sector = obs("s", "sector", [100]*84 + [103], unit="index", instrument="tools", **window)
    row = enrich(dataset(), [prices, membership, market, sector])["rows"][0]
    if reason:
        assert row["signal_gaps"]["tech_sector"] == reason
        assert "tech_sector" not in row["features"]
    else:
        assert row["features"]["tech_sector"] == pytest.approx(.07)
        assert row["features"]["tech_relative"] == pytest.approx(.09)
        assert row["features"]["lag4"] == 0
        assert next(e for e in row["evidence"] if e["id"] == "tech_sector")["inputs"] == ["p", "member", "s"]


def event(key, text, **changes):
    fields = dict(kind="news", unit="text", event=key) | changes
    return obs(key, value=text, **fields)


def test_duplicates_do_not_hide_contradictory_evidence():
    reports = [
        event("a", "strong growth"),
        event("b", "Strong growth!"),
        event("c", "weak decline", kind="transcript"),
        event("late", "weak", at="2026-12-18T22:00:01Z"),
    ]
    result = enrich(dataset(), reports)
    assert result == enrich(dataset(), reports[::-1])
    row = result["rows"][0]
    assert row["features"]["text_sentiment"] == 0
    assert row["features"]["text_conflict"] == 1
    assert row["features"]["text_novelty"] == pytest.approx(2/3)
    evidence = next(e for e in row["evidence"] if e["id"] == "text_sentiment")
    assert evidence["scores"] == {"a": 1, "c": -1}
    assert evidence["method"] == "lexicon-v1"
    assert evidence["inputs"] == ["a", "b", "c"]
    assert "strong growth" not in json.dumps(row).lower()
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(("changes", "reason"), [
    (dict(rights="view"), "rights"),
    (dict(retain=False), "rights"),
    (dict(expires_at="2026-12-18T21:59:00Z"), "rights"),
    (dict(period="2026-10-01"), "stale"),
    (dict(at="2026-12-20T10:00:00Z"), "missing"),
])
def test_refused_story_cannot_zero_or_hide_an_independent_neutral_report(changes, reason):
    refused = event("refused", "strong", **changes)
    alone = enrich(dataset(), [refused])["rows"][0]
    assert alone["signal_gaps"]["text_sentiment"] == reason
    assert "text_sentiment" not in alone["features"]
    combined = enrich(dataset(), [refused, event("allowed", "meeting scheduled")])
    assert combined["rows"][0]["features"]["text_sentiment"] == 0
    assert [s["id"] for s in combined["sources"]] == ["pilot", "allowed"]


@pytest.mark.parametrize(("basis", "expected"), [("annual", .5), ("quarter", None)])
def test_risk_changes_compare_like_sections(basis, expected):
    prior = obs("old", "risk", "supply risk", "2025-09-30", "2025-11-01T18:00:00Z",
                unit="text", basis=basis)
    latest = obs("now", "risk", "supply risk credit loss", "2026-09-30",
                 unit="text", basis="annual")
    row = enrich(dataset(), [prior, latest])["rows"][0]
    assert row["features"].get("text_risk_change") == expected
    if expected is None:
        assert row["signal_gaps"]["text_risk_change"] == "incomparable period"


def test_lags_are_consecutive_not_cumulative():
    prices = [100] * 21 + [125] * 21 + [100] * 21 + [50] * 21 + [55]
    features = technical(prices, [100] * 84 + [104])
    assert [features[f"lag{i}"] for i in range(1, 5)] == pytest.approx([.1, -.5, -.2, .25])
    assert features["tech_benchmark"] == pytest.approx(.04)
    assert features["tech_relative"] == pytest.approx(.06)
    assert features["tech_drawdown"] == pytest.approx(-.56)
    assert features["tech_reversal"] == 1
    assert features["tech_vol_change"] == pytest.approx(-2.0206, abs=.001)
    json.dumps(features, allow_nan=False)


@pytest.mark.parametrize("bad", [None, 0, -2, float("inf"), float("nan"), True])
def test_missing_endpoint_is_not_compressed(bad):
    prices = [10] * 85
    prices[-22] = bad
    assert technical(prices, []) == {"lag3": 0, "lag4": 0}
    assert technical([10] * 22, [10] * 21) == {"lag1": 0}
