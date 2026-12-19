import json
from datetime import datetime
from hashlib import sha256

import pytest

from research.forecast import archive, example
from research.forecast.signals import enrich
from research.journal import IntegrityError


def test_corrupt_archive(tmp_path):
    data = example.dataset()
    identity = archive.save(tmp_path, data)
    assert archive.load(tmp_path, identity) == data
    assert archive.save(tmp_path, data) == identity
    (tmp_path / f"{identity}.json").write_bytes(b"{}")
    with pytest.raises(IntegrityError):
        archive.load(tmp_path, identity)
    with pytest.raises(ValueError):
        archive.load(tmp_path, "../some-other-dataset")


def test_mismatched_bytes_rejected_before_parsing(tmp_path, monkeypatch):
    identity = "0" * 64
    (tmp_path / f"{identity}.json").write_bytes(b"{}")
    monkeypatch.setattr(archive, "decode", lambda raw: pytest.fail("parsed unverified bytes"))
    with pytest.raises(IntegrityError):
        archive.load(tmp_path, identity)


def test_rehashed_noncanonical_alias_is_not_an_archive(tmp_path):
    raw = json.dumps(example.dataset()).encode()
    identity = sha256(raw).hexdigest()
    (tmp_path / f"{identity}.json").write_bytes(raw)
    with pytest.raises(IntegrityError):
        archive.load(tmp_path, identity)


def test_cannot_claim_as_of_or_inject_a_label(tmp_path):
    data = example.dataset()
    with pytest.raises(ValueError):
        archive.save(tmp_path, {**data, "mode": "as_of"})
    data["rows"][0]["features"]["actual"] = 10
    with pytest.raises(ValueError):
        archive.save(tmp_path, data)


@pytest.mark.parametrize("notes", [{"flat": None}, {"flat": {"cause": [], "reference": 1}}, []])
def test_malformed_attributions_are_rejected_before_a_holdout_can_be_claimed(notes):
    data = example.dataset()
    data["outcomes"][0]["attributions"] = notes
    with pytest.raises(ValueError):
        archive.validate(data)


def test_example_has_all_dates_and_an_open_horizon():
    from research.forecast.example import dataset
    data = dataset()
    assert data["mode"] == "fictional"
    assert len({r["cut"] for r in data["rows"]}) >= 20
    assert max(r["end"] for r in data["outcomes"]) == "2026-09-30"
    assert max(r["end"] for r in data["rows"]) == "2027-03-31"


def observation(key, kind, value, period, stamp, unit="fraction", **fields):
    record = dict(id=key, kind=kind, instrument="DEMO", source="fiction", locator=key,
                  version="1", rights="use-retain", revision=1, period=period, unit=unit,
                  value=value, available_at=stamp, retrieved_at=stamp) | fields
    raw = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return dict(record, digest=sha256(raw.encode()).hexdigest())


def receipt(*args, **fields):
    record = observation(*args, **fields)
    return dict(record, sha256=record["digest"], use=True, retain=True)


def reviewed():
    start = receipt("start", "close", 55, "2026-06-18", "2026-06-18T20:01:00Z",
                    "USD", basis="as_traded")
    end = receipt("end", "close", 60, "2026-09-30", "2026-09-30T20:01:00Z",
                  "USD", basis="as_traded", retrieved_at="2026-09-30T21:00:00Z")
    key = dict(symbol="DEMO", cut=start["period"], end=end["period"])
    row = dict(key, price=55, source="start", available_at=start["available_at"],
               entered="2026-01-02", known_at="2026-01-02T12:00:00Z",
               features={}, evidence=[], reason=None)
    outcome = dict(key, actual=60, source="end", available_at=end["retrieved_at"])
    return dict(version=1, name="Demo", mode="as_of", reviewed=True, basis="as_traded",
                sources=[start, end], rows=[row], outcomes=[outcome])


def reconstruction():
    data = reviewed()
    data.update(mode="reconstruction", sources=[dict(id="pilot", version=1)], outcomes=[])
    data["rows"][0].pop("source")
    return data


def test_reviewed_closes_round_trip(tmp_path):
    data = reviewed()
    assert archive.load(tmp_path, archive.save(tmp_path, data)) == data


@pytest.mark.parametrize("dataset", [reviewed, reconstruction])
def test_real_evidence_cannot_supply_its_own_fictional_grading_key(dataset):
    data = dataset()
    data["rows"][0]["rubric"] = {"support": ["F01"], "contradiction": ["F06"]}
    with pytest.raises(ValueError):
        archive.validate(data)


@pytest.mark.parametrize("dataset", [reviewed, reconstruction])
def test_only_a_confirmed_retrospective_identity_break_may_override_signal_eligibility(dataset):
    data = dataset()
    row = data["rows"][0]
    row.update(reason="Missing filing", signal_reason=None)
    with pytest.raises(ValueError):
        archive.validate(data)
    row.update(reason="Security identity break")
    with pytest.raises(ValueError):
        archive.validate(data)
    data["identity_breaks"] = {"DEMO": ["2026-07-20"]}
    if data["mode"] == "as_of":
        with pytest.raises(ValueError):
            archive.validate(data)
    else:
        archive.validate(data)


@pytest.mark.parametrize("change", ["2024-01-16", "2024-03-28", "2024-03-31"])
def test_declared_break_requires_abstention_even_without_signal_override(change):
    data = reconstruction()
    row = data["rows"][0]
    key = dict(symbol="DEMO", cut="2023-12-18", end="2024-03-28")
    row.update(key, available_at="2023-12-18T21:01:00Z")
    data["outcomes"] = [dict(key, actual=60, available_at=None)]
    data["identity_breaks"] = {"DEMO": [row["cut"], "2024-04-01"]}
    archive.validate(data)
    data["identity_breaks"]["DEMO"].append(change)
    with pytest.raises(ValueError):
        archive.validate(data)
    row["reason"] = "Security identity break"
    archive.validate(data)
    row.update(reason="Missing close", price=None)
    archive.validate(data)


@pytest.mark.parametrize("mode", ["as_of", "reconstruction", "fictional"])
@pytest.mark.parametrize("explicit", [False, True])
def test_one_row_per_instrument_and_signal_date(mode, explicit):
    data = reviewed() if mode == "as_of" else reconstruction() | {"mode": mode}
    row = data["rows"][0]
    if explicit:
        row["instrument"] = "DEMO"
    data["rows"].append(dict(row, symbol="ALIAS", instrument="DEMO"))
    with pytest.raises(ValueError):
        archive.validate(data)


@pytest.mark.parametrize("instrument", [None, 42, "", "  ", "DEMO "])
def test_only_an_absent_instrument_defaults_to_symbol(instrument):
    data = reconstruction()
    data["rows"][0]["instrument"] = instrument
    with pytest.raises(ValueError):
        archive.validate(data)


def test_instrument_can_change_symbol_between_dates_but_symbol_must_be_unambiguous():
    data = reconstruction()
    row = data["rows"][0]
    data["rows"].append(dict(row, symbol="NEW", instrument="DEMO",
                             cut="2026-09-18", end="2026-12-31"))
    archive.validate(data)
    data["rows"].append(dict(row, instrument="OTHER"))
    with pytest.raises(ValueError):
        archive.validate(data)


@pytest.mark.parametrize(("table", "change"), [
    ("rows", dict(price=54)), ("rows", dict(source="end")),
    ("rows", dict(available_at="2026-06-18T20:00:00Z")),
    ("rows", dict(entered="")), ("rows", dict(exit="unknown")),
    ("rows", dict(observed_cut="2026-06-17")),
    ("outcomes", dict(actual=61)), ("outcomes", dict(source="start")),
    ("outcomes", dict(available_at="2026-09-30T20:01:00Z")),
    ("outcomes", dict(observed_end="2026-09-29")),
    ("sources", dict(sha256="a" * 64, digest="a" * 64)),
    ("sources", dict(locator="another file")),
])
def test_unbound_price_is_not_evidence(table, change):
    data = reviewed()
    data[table][0].update(change)
    with pytest.raises(ValueError):
        archive.validate(data)


@pytest.mark.parametrize("change", [
    dict(version=True), dict(version=" "), dict(rights="view"), dict(unit="index"),
    dict(instrument="OTHER"), dict(basis="adjusted"), dict(revision=2),
    dict(retrieved_at="2026-06-18T22:00:00.001Z"),
    dict(retrieved_at="2026-06-18T20:00:59Z"),
])
def test_rehashed_ineligible_close(change):
    data = reviewed()
    fields = dict(unit="USD", basis="as_traded") | change
    data["sources"][0] = receipt("start", "close", 55, "2026-06-18",
                                 "2026-06-18T20:01:00Z", **fields)
    with pytest.raises(ValueError):
        archive.validate(data)


def with_control(**changes):
    data = reviewed()
    fields = dict(kind="margin", value=.4, period="2026-03-31",
                  stamp="2026-05-01T10:00:00Z") | changes
    control = receipt("control", **fields)
    data["sources"].append(control)
    key = control["kind"]
    row = data["rows"][0]
    row["features"][key] = control["value"]
    row["evidence"].append(dict(id=key, label=key, source="control", value=control["value"],
                                period=control["period"], unit=control["unit"],
                                available_at=control["available_at"]))
    return data


@pytest.mark.parametrize("change", [
    dict(period="2025-03-24"), dict(period="2026-06-19"), dict(period="2026-05-02"),
    dict(kind="mom", period="2026-06-17", stamp="2026-06-17T21:00:00Z"),
    dict(kind="mom", period="2026-06-18", stamp="2026-06-18T19:59:59Z"),
    dict(kind="macro_rate"), dict(instrument="OTHER"), dict(unit="USD"),
    dict(retrieved_at="2026-06-18T22:00:01Z"), dict(version=""), dict(revision=True),
    dict(revision=2, supersedes="missing"), dict(inputs=["missing"]),
])
def test_invalid_control_even_if_evidence_matches(change):
    with pytest.raises(ValueError):
        archive.validate(with_control(**change))


@pytest.mark.parametrize("change", [
    dict(label=" "), dict(value=.5), dict(unit="points"), dict(period="2026-03-30"),
    dict(available_at="2026-04-01T00:00:00Z"), dict(inputs=["control", "lost"]),
    dict(source="start"), dict(lag_days=[0]),
])
def test_control_evidence_cannot_misrepresent_source(change):
    data = with_control()
    row = data["rows"][0]
    row["evidence"][0].update(change)
    if "value" in change:
        row["features"]["margin"] = change["value"]
    with pytest.raises(ValueError):
        archive.validate(data)


def test_cutoff_and_age_are_inclusive_and_revision_ancestors_must_be_eligible():
    data = with_control(period="2025-03-25", stamp="2026-06-18T22:00:00Z",
                        revision=2, supersedes="prior")
    prior = receipt("prior", "margin", .3, "2025-03-25", "2025-04-01T10:00:00Z")
    data["sources"].append(prior)
    archive.validate(data)
    prior["retain"] = False
    with pytest.raises(ValueError):
        archive.validate(data)


def test_cannot_select_superseded_close():
    data = reviewed()
    data["sources"].append(receipt("later", "close", 58, "2026-06-18", "2026-06-18T21:00:00Z",
                                   "USD", basis="as_traded", revision=2, supersedes="start"))
    with pytest.raises(ValueError):
        archive.validate(data)
    data["rows"][0].update(source="later", price=58, available_at="2026-06-18T21:00:00Z")
    archive.validate(data)


def enriched(mode="as_of", **extra):
    data = reconstruction() if mode == "reconstruction" else reviewed()
    return enrich(data, [
        observation("old", "rate", .01, "2026-05-15", "2026-05-16T12:00:00Z",
                    instrument="rate", **extra),
        observation("prior", "rate", .02, "2026-05-15", "2026-05-17T12:00:00Z",
                    revision=2, supersedes="old", instrument="rate"),
        observation("latest", "rate", .04, "2026-06-01", "2026-06-02T12:00:00Z", instrument="rate"),
    ])


@pytest.mark.parametrize("flags", [{}, {"use": True}, {"retain": True}, {"use": True, "retain": True}])
def test_enrichment_replays_with_original_digest(tmp_path, flags):
    data = enriched(**flags)
    restored = archive.load(tmp_path, archive.save(tmp_path, data))
    assert restored["rows"][0]["features"]["macro_rate_change"] == .02


@pytest.mark.parametrize("mode", ["as_of", "reconstruction"])
@pytest.mark.parametrize(("key", "change"), [
    ("old", None), ("prior", None), ("old", dict(retain=False)),
    ("prior", dict(use=False)), ("latest", dict(rights="view")),
    ("old", dict(expires_at="2026-05-30T22:00:00Z")),
    ("old", dict(value=0)), ("prior", dict(digest="0"*64, sha256="0"*64)),
])
def test_recheck_all_enrichment_receipts(mode, key, change):
    data = enriched(mode)
    archive.validate(data)
    source = next(s for s in data["sources"] if s["id"] == key)
    if change is None:
        data["sources"].remove(source)
    else:
        source.update(change)
    with pytest.raises(ValueError):
        archive.validate(data)


@pytest.mark.parametrize("mode", ["as_of", "reconstruction"])
@pytest.mark.parametrize("change", [
    dict(inputs=["latest"]), dict(inputs=["latest", "missing"]), dict(source="old"),
    dict(inputs=["latest", "prior", "old"]),
    dict(value=.99), dict(lag_days=[17, 2]), dict(policy="unreviewed"),
])
def test_recompute_derived_values_and_lineage(mode, change):
    data = enriched(mode)
    archive.validate(data)
    row = data["rows"][0]
    e = next(e for e in row["evidence"] if e["id"] == "macro_rate_change")
    e.update(change)
    row["features"][e["id"]] = e["value"]
    with pytest.raises(ValueError):
        archive.validate(data)


@pytest.mark.parametrize("value", [.99, None])
def test_reconstruction_binds_feature_to_signal_evidence(value):
    data = enriched("reconstruction")
    data["rows"][0]["features"]["macro_rate"] = value
    with pytest.raises(ValueError):
        archive.validate(data)


@pytest.mark.parametrize("feature", ["macro_rate", "text_sentiment", "fund_surprise",
                                      "fund_annual_pe", "tech_drawdown", "lag2", "fund_new"])
@pytest.mark.parametrize("unmarked", [False, True])
def test_reconstruction_cannot_bypass_signal_validation_by_omitting_policy(feature, unmarked):
    data = reconstruction()
    row = data["rows"][0]
    row["features"][feature] = .1
    if unmarked:
        row["evidence"].append(dict(id=feature, source="pilot", label=feature, value=.1))
    with pytest.raises(ValueError):
        archive.validate(data)


@pytest.mark.parametrize("fault", ["filed", "absent_period", "price_receipt", "unit", "future_lag"])
def test_reconstruction_verifies_pilot_units_dates_and_both_pe_receipts(fault):
    data = reconstruction()
    row = data["rows"][0]
    price, filing = "yahoo/DEMO.json", "sec/DEMO.facts.json.gz"
    data["sources"] = [dict(id=name, version=1, raw_sha256="a"*64, sha256="a"*64)
                       for name in (price, filing)]
    row.update(features={"fund_annual_pe": 11, "lag1": .2})
    pe = dict(id="pilot:DEMO:2026-06-18:fund_annual_pe", label="fund_annual_pe", unit="multiple",
              period="2025-12-31", filed="2026-02-02", accession="F1", source=filing,
              price_source=price, value=11)
    lag = dict(id="pilot:DEMO:2026-06-18:lag1", label="lag1", unit="fraction",
               period="2026-06-18", source=price, value=.2)
    row["evidence"] = [pe, lag]
    archive.validate(data)
    if fault == "filed":
        pe["filed"] = ""
    elif fault == "absent_period":
        del pe["period"]
    elif fault == "price_receipt":
        row["evidence"].remove(lag)
        del row["features"]["lag1"]
        data["sources"][0] = dict(id=price)
    elif fault == "unit":
        lag["unit"] = "USD"
    else:
        lag["period"] = "2026-06-19"
    with pytest.raises(ValueError):
        archive.validate(data)


def test_reconstruction_replays_even_a_rehashed_source():
    data = enriched("reconstruction")
    latest = next(s for s in data["sources"] if s["id"] == "latest")
    latest.update(receipt("latest", "rate", .09, "2026-06-01", "2026-06-02T12:00:00Z",
                          instrument="rate"))
    with pytest.raises(ValueError):
        archive.validate(data)


def test_reconstruction_rejects_duplicate_signal_claims():
    data = enriched("reconstruction")
    evidence = data["rows"][0]["evidence"]
    evidence.append(dict(evidence[0]))
    with pytest.raises(ValueError):
        archive.validate(data)


def test_reconstruction_keeps_pilot_evidence_and_date_only_filings(tmp_path):
    data = reconstruction()
    row = data["rows"][0]
    row["split"] = "A"
    row["features"]["mom"] = .1
    row["evidence"].append(dict(id="pilot:DEMO:mom", label="mom", source="pilot", value=.1))
    earnings = dict(key="eps", kind="eps_ttm", value=5, period="2026-03-31", unit="USD/share",
                    retrieved_at="2026-06-18T12:00:00Z", basis="diluted", split="A")
    data = enrich(data, [observation(**earnings, stamp="2026-06-17")])
    restored = archive.load(tmp_path, archive.save(tmp_path, data))
    assert restored == data
    assert restored["rows"][0]["features"]["fund_pe"] == 11
    data["sources"][-1] = receipt(**earnings, stamp="2026-06-18")
    with pytest.raises(ValueError):
        archive.validate(data)


def test_future_observation_cannot_hide_in_an_earlier_archive():
    data = reviewed()
    data["sources"].append(receipt("future", "rate", .06, "2026-06-19", "2026-06-19T10:00:00Z",
                                   instrument="rate"))
    with pytest.raises(ValueError):
        archive.validate(data)


def test_future_outcome_cannot_authorize_its_own_retrieval():
    data = reviewed()
    future = "2099-01-01T00:00:00Z"
    data["sources"][1] = receipt("end", "close", 60, "2026-09-30", "2026-09-30T20:01:00Z",
                                 "USD", basis="as_traded", retrieved_at=future)
    data["outcomes"][0]["available_at"] = future
    with pytest.raises(ValueError):
        archive.validate(data)


def test_no_hidden_dependency_on_a_raw_signal():
    with pytest.raises(ValueError):
        archive.validate(enriched(inputs=["missing"]))


def test_reconstruction_receipts_are_not_all_signals():
    data = enriched("reconstruction")
    data["sources"][0]["digest"] = "legacy"
    archive.validate(data)
    data["sources"].append(dict(id="prior", version=1))
    with pytest.raises(ValueError):
        archive.validate(data)


def test_settlement_gate_keeps_its_two_argument_contract():
    quote = dict(use=True, retain=True, version="1", locator="practice", sha256="a"*64)
    at = datetime.fromisoformat("2026-09-30T22:00:00Z")
    archive.check_source(quote, at)
    with pytest.raises(ValueError):
        archive.check_source(dict(quote, retain=False), at)


def test_reject_ambiguous_control_metadata():
    data = with_control()
    data["rows"][0]["evidence"][0].update(retrieved_at="2026-07-01T00:00:00Z", revision=7)
    with pytest.raises(ValueError):
        archive.validate(data)


def test_missing_close_receipt_preserves_abstention():
    data = reviewed()
    data["rows"][0].update(price=None, reason="Missing close")
    data["sources"][0] = receipt("start", "close", None, "2026-06-18", "2026-06-18T20:01:00Z",
                                 "USD", basis="as_traded")
    archive.validate(data)
    data["rows"][0].update(price=55, reason=None)
    with pytest.raises(ValueError):
        archive.validate(data)
