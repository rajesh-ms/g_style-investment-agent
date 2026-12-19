"""Offline checks at the reviewed import, snapshot and desk boundaries."""

import json
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from research import market


FIXTURE = Path(__file__).parents[1] / "fixtures/market/manifest.json"


def cli(archive, *args):
    return subprocess.run(
        [sys.executable, "-m", "research.market", *args, "--archive", archive],
        capture_output=True, text=True,
    )


def test_offline_import_reopens_daily_review_after_restart(archive):
    result = cli(archive, "import", FIXTURE)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "example-eod"
    review = cli(archive, "inspect", "example-eod", "EXAMPLE-02")
    assert review.returncode == 0, review.stderr
    data = json.loads(review.stdout)
    assert len(data["bars"]) == 88
    assert data["bars"][0]["session"] == "2025-01-02"
    assert data["bars"][-1]["session"] == "2025-05-09"


def test_transient_windows_directory_lock_does_not_lose_a_reviewed_import(archive, monkeypatch):
    rename = Path.rename
    blocked = True

    def locked_once(source, target):
        nonlocal blocked
        if source.name == "feed" and blocked:
            blocked = False
            error = PermissionError("Temporary directory lock")
            error.winerror = 5
            raise error
        return rename(source, target)

    monkeypatch.setattr(Path, "rename", locked_once)
    key = market.import_feed(FIXTURE, archive)
    assert len(market.inspect(archive, key, "EXAMPLE-02")["bars"]) == 88


def test_permanent_directory_lock_never_publishes_a_partial_feed(archive, monkeypatch):
    def locked(source, target):
        error = PermissionError("Directory access denied")
        error.winerror = 5
        raise error

    monkeypatch.setattr(Path, "rename", locked)
    with pytest.raises(PermissionError):
        market.import_feed(FIXTURE, archive)
    assert not (archive / "market" / "example-eod").exists()


@pytest.fixture
def root(archive):
    market.import_feed(FIXTURE, archive)
    return archive


def test_desk_lists_reviewed_symbols_and_coverage_only(root):
    app = FastAPI()
    router = APIRouter(prefix="/desk")
    market.install(router, root)
    app.include_router(router)
    response = TestClient(app).get("/desk/market/catalog")
    assert response.json() == {"feeds": [{
        "feed_id": "example-eod", "label": "Fictional daily prices",
        "symbols": ["EXAMPLE-02", "EXAMPLE-03", "EXAMPLE-04", "EXAMPLE-INDEX"],
        "first_session": "2025-01-02", "last_session": "2025-05-09",
    }]}


def pin(root, at="2025-05-07T22:00:00Z", **bounds):
    return market.pin(root, "example-eod", "EXAMPLE-02", at, **bounds)


def test_trigger_window_includes_cutoff_equality_and_excludes_outcomes(root):
    evidence = pin(root, start="2025-05-02")
    assert evidence["sessions"] == ["2025-05-02", "2025-05-05", "2025-05-06", "2025-05-07"]
    assert [(b["close"], b["volume"]) for b in evidence["bars"]] == [
        ("100", 850), ("102", 900), ("110", 1000), ("108", 1200),
    ]
    assert evidence["source_sha256"] == sha256(FIXTURE.with_name("bars.json").read_bytes()).hexdigest()
    assert evidence["manifest_sha256"] == sha256(FIXTURE.read_bytes()).hexdigest()
    assert market.verify(root, json.loads(json.dumps(evidence))) is None


@pytest.fixture
def submit(tmp_path):
    """Review a small fictional export with separate raw bytes and normalized bars."""
    def write(*, edit=lambda review, rows: None, history=False):
        review = json.loads(FIXTURE.read_bytes())
        review.update(symbols=["EXAMPLE-02"], first_session="2025-05-02", last_session="2025-05-05")
        rows = [r for r in json.loads(FIXTURE.with_name("bars.json").read_bytes())
                if r["symbol"] == "EXAMPLE-02" and r["session"] in ("2025-05-02", "2025-05-05")]
        raw = b"Example Exchange\n20250502,99,101,98,100,850\n20250505,100,103,99,102,900\n"
        (tmp_path / "raw.csv").write_bytes(raw)
        review["source"] = {"path": "raw.csv", "sha256": sha256(raw).hexdigest()}
        if history:
            review.update(mode="historical_reconstruction", availability_evidence="Unknown")
            for row in rows:
                row["available_at"] = None
        edit(review, rows)
        normalized = json.dumps(rows).encode()
        (tmp_path / "bars.json").write_bytes(normalized)
        review["bars"]["sha256"] = sha256(normalized).hexdigest()
        path = tmp_path / "manifest.json"
        path.write_text(json.dumps(review), encoding="utf-8")
        return path
    return write


def test_unknown_publication_is_inspectable_but_never_as_of(submit, archive):
    path = submit(history=True)
    feed = market.import_feed(path, archive)
    data = market.inspect(archive, feed, "EXAMPLE-02")
    assert data["source_sha256"] == sha256(path.with_name("raw.csv").read_bytes()).hexdigest()
    assert data["mode"] == "historical_reconstruction"
    assert [b["available_at"] for b in data["bars"]] == [None, None]
    assert market.catalog(archive) == []
    with pytest.raises(market.MarketError):
        pin(archive, "2025-05-05T22:00:00Z")
    with pytest.raises(market.MarketError):
        market.verify(archive, dict(data, decision_at="2025-05-05T22:00:00Z", start=None, end=None))


@pytest.mark.parametrize("name", ["raw.csv", "bars.json"])
def test_import_rejects_unreviewed_bytes_before_publication(submit, archive, name):
    path = submit()
    changed = path.with_name(name)
    changed.write_bytes(changed.read_bytes() + b" ")
    with pytest.raises(market.MarketError):
        market.import_feed(path, archive)
    assert market.catalog(archive) == []


@pytest.mark.parametrize("name", ["raw.csv", "bars.json", "manifest.json"])
@pytest.mark.parametrize("history", [True, False])
def test_replay_rechecks_every_archived_byte(submit, archive, name, history):
    manifest = submit(history=history)
    feed = market.import_feed(manifest, archive)
    payload = manifest.with_name(name).read_bytes()
    manifest.with_name(name).unlink()
    market.inspect(archive, feed, "EXAMPLE-02")
    if not history:
        frozen = pin(archive, "2025-05-05T22:00:00Z")
    # Locate the archived payload by content, not by private directory layout.
    copy, = [p for p in archive.rglob("*") if p.is_file() and p.read_bytes() == payload]
    copy.write_bytes(payload + b"\n")
    with pytest.raises(market.MarketError):
        market.inspect(archive, feed, "EXAMPLE-02")
    if not history:
        with pytest.raises(market.MarketError):
            market.verify(archive, frozen)


def test_retry_cannot_replace_a_published_feed(submit, archive):
    path = submit()
    market.import_feed(path, archive)
    frozen = pin(archive, "2025-05-05T22:00:00Z")
    assert market.import_feed(path, archive) == "example-eod"
    changed = submit(edit=lambda m, rows: rows[-1].update(volume=12))
    with pytest.raises(market.MarketError):
        market.import_feed(changed, archive)
    assert market.verify(archive, frozen) is None


@pytest.mark.parametrize("edit", [
    lambda m, r: m["license"].update(use=False),
    lambda m, r: m["license"].update(retain=1),
    lambda m, r: m["license"].update(terms=" "),
    lambda m, r: m["license"].update(cost="-1"),
    lambda m, r: m["license"].update(expires_at="2020-01-01T00:00:00Z"),
    lambda m, r: m.update(provider="", version=True),
    lambda m, r: m.update(calendar="weekdays"),
    lambda m, r: m.update(currency="EUR"),
    lambda m, r: m.update(basis="adjusted"),
    lambda m, r: m.update(mode="unknown"),
    lambda m, r: m.update(mode="historical_reconstruction"),
    lambda m, r: m.update(availability_evidence=""),
    lambda m, r: m.update(symbols=["EXAMPLE-02", "EXAMPLE-02"]),
    lambda m, r: m.update(other=True),
    lambda m, r: m["source"].update(path="../raw.csv"),
    lambda m, r: r[1].update(feed_id="another"),
    lambda m, r: r[1].update(symbol="EXAMPLE-03"),
    lambda m, r: r[1].update(basis="split_adjusted"),
    lambda m, r: r[1].update(currency="CAD"),
    lambda m, r: r[1].update(available_at=None),
    lambda m, r: r[1].update(available_at="2025-05-05T22:00:00"),
    lambda m, r: r[1].update(volume=True),
    lambda m, r: r[1].update(volume=-1),
    lambda m, r: r[1].update(open="0"),
    lambda m, r: r[1].update(low="102"),
    lambda m, r: r[1].update(close="104"),
    lambda m, r: r[1].update(low="NaN"),
    lambda m, r: r[1].update(high="1e5"),
    lambda m, r: r[1].update(close=102),
    lambda m, r: r[1].pop("open"),
    lambda m, r: r[1].update(adjusted_close="5"),
])
def test_invalid_review_never_becomes_evidence(submit, archive, edit):
    path = submit(edit=edit)
    with pytest.raises(market.MarketError):
        market.import_feed(path, archive)
    assert market.catalog(archive) == []


@pytest.mark.parametrize("edit", [
    lambda m, r: r.pop(0),
    lambda m, r: m.update(last_session="2025-05-06"),
    lambda m, r: m.update(first_session="2025-05-01"),
    lambda m, r: m["symbols"].append("EXAMPLE-04"),
    lambda m, r: r.append(dict(r[0], session="2025-05-03")),
    lambda m, r: r[1].update(session="2025-05-06"),
    lambda m, r: r[0].update(available_at="2025-05-02T19:59:59Z"),
    lambda m, r: r[0].update(session="20250502"),
])
def test_every_declared_session_must_be_complete_and_closed(submit, archive, edit):
    with pytest.raises(market.MarketError):
        market.import_feed(submit(edit=edit), archive)


@pytest.mark.parametrize(("at", "bounds"), [
    ("2025-05-05T21:59:59Z", {}),  # closed, but not published yet
    ("2025-05-12T20:00:00Z", {}),  # stale after Monday close
    ("2025-05-06T22:00:00Z", {"end": "2025-05-07"}),
    ("2025-05-06T22:00:00Z", {"start": "2025-05-07"}),
    ("2025-05-06T22:00:00Z", {"start": "2024-12-31"}),
    ("2025-05-06T22:00:00Z", {"start": "2025-05-03", "end": "2025-05-04"}),
    ("2025-05-06T22:00:00Z", {"end": "20250506"}),
    ("2025-05-06T22:00:00-04:00", {}),
    ("2025-05-06", {}),
])
def test_unavailable_or_out_of_range_never_falls_back(root, at, bounds):
    with pytest.raises(market.MarketError):
        pin(root, at, **bounds)


@pytest.mark.parametrize(("at", "last"), [
    ("2025-01-09T22:00:00Z", "2025-01-08"),  # national day of mourning
    ("2025-01-21T20:59:59Z", "2025-01-17"),  # winter close and MLK Day
    ("2025-04-20T21:00:00Z", "2025-04-17"),  # Good Friday
    ("2025-05-05T19:59:59+00:00", "2025-05-02"),
    ("2025-05-09T22:00:00Z", "2025-05-09"),
])
def test_default_end_tracks_exchange_calendar(root, at, last):
    evidence = pin(root, at)
    assert evidence["sessions"][0] == "2025-01-02"
    assert evidence["sessions"][-1] == last


def test_revision_only_enters_snapshot_at_publication(submit, archive):
    def revise(_, rows):
        rows.insert(0, dict(rows[0], close="101", revision=2, available_at="2025-05-05T22:00:00Z"))

    market.import_feed(submit(edit=revise), archive)
    early = pin(archive, "2025-05-02T22:00:00Z")
    later = pin(archive, "2025-05-05T22:00:00Z", end="2025-05-02")
    assert [r["close"] for r in early["bars"]] == ["100"]
    assert [r["close"] for r in later["bars"]] == ["101"]
    assert market.verify(archive, early) is None


@pytest.mark.parametrize("revision,at,history", [
    (1, "2025-05-03T22:00:00Z", False),
    (2, "2025-05-02T22:00:00Z", False),
    (2, "2025-05-02T21:59:59Z", False),
    (3, "2025-05-03T22:00:00Z", False),
    (2, None, True),
])
def test_ambiguous_revision_chain_is_not_importable(submit, archive, revision, at, history):
    def ambiguous(_, rows):
        rows.append(dict(rows[0], revision=revision, available_at=at))

    with pytest.raises(market.MarketError):
        market.import_feed(submit(edit=ambiguous, history=history), archive)


SPLIT = dict(symbol="EXAMPLE-02", session="2025-05-05", type="split", value="2",
             available_at="2025-05-01T21:00:00Z")


def test_no_future_actions_in_unadjusted_evidence(submit, archive):
    dividend = dict(SPLIT, type="dividend", value="0.25", available_at="2025-05-06T01:00:00Z")
    path = submit(edit=lambda m, rows: m.update(actions=[SPLIT, dividend]))
    market.import_feed(path, archive)
    assert pin(archive, "2025-05-02T22:00:00Z")["actions"] == []
    with pytest.raises(market.MarketError):
        pin(archive, "2025-05-05T22:00:00Z")
    evidence = pin(archive, "2025-05-06T01:00:00Z", start="2025-05-05")
    assert evidence["actions"] == [SPLIT, dividend]
    assert evidence["bars"][0]["open"] == "100"


@pytest.mark.parametrize("actions", [
    [SPLIT, SPLIT], [dict(SPLIT, type="merger")], [dict(SPLIT, symbol="EXAMPLE-03")],
    [dict(SPLIT, session="2025-05-04")], [dict(SPLIT, available_at=None)],
    [dict(SPLIT, value="0")], [dict(SPLIT, value=2)],
])
def test_invalid_corporate_actions_block_import(submit, archive, actions):
    with pytest.raises(market.MarketError):
        market.import_feed(submit(edit=lambda m, rows: m.update(actions=actions)), archive)


@pytest.mark.parametrize(("feed", "symbol"), [
    ("unknown", "EXAMPLE-02"), ("example-eod", "OTHER"), ("../example-eod", "EXAMPLE-02"),
])
def test_unknown_identity_raises_market_error(root, feed, symbol):
    with pytest.raises(market.MarketError):
        market.pin(root, feed, symbol, "2025-05-02T22:00:00Z")


@pytest.mark.parametrize("change", [
    lambda s: s.pop("decision_at"),
    lambda s: s.update(source_sha256="a" * 64),
    lambda s: s["bars"][0].update(revision=True),
    lambda s: s["bars"][0].update(close="666"),
    lambda s: s["bars"][0].update(volume=850.0),
    lambda s: s.update(sessions=[]),
    lambda s: s.update(actions=[SPLIT]),
])
def test_snapshot_replay_strictly_compares_types_and_content(root, change):
    snapshot = pin(root, start="2025-05-02")
    change(snapshot)
    with pytest.raises(market.MarketError):
        market.verify(root, snapshot)


def test_identity_must_match_archive_entry(root):
    folder = next(root.rglob("manifest.json")).parent
    shutil.copytree(folder, folder.with_name("another-feed"))
    with pytest.raises(market.MarketError):
        market.pin(root, "another-feed", "EXAMPLE-02", "2025-05-02T22:00:00Z")


def test_corrupt_catalog_is_a_visible_conflict(root):
    app = FastAPI()
    market.install(app, root)
    next(root.rglob("manifest.json")).unlink()
    assert TestClient(app, raise_server_exceptions=False).get("/market/catalog").status_code == 409


@pytest.mark.parametrize("name", ["manifest.json", "bars.json"])
def test_duplicate_json_fields_are_not_a_review(submit, archive, name):
    path = submit()
    file = path.with_name(name)
    raw = file.read_bytes()
    changed = raw.replace(b'"feed_id":', b'"feed_id":"different","feed_id":')
    file.write_bytes(changed)
    if name == "bars.json":
        review = json.loads(path.read_bytes())
        review["bars"]["sha256"] = sha256(changed).hexdigest()
        path.write_text(json.dumps(review), encoding="utf-8")
    with pytest.raises(market.MarketError):
        market.import_feed(path, archive)


def test_aliased_raw_export_is_not_an_independent_local_file(submit, archive):
    path = submit()
    path.with_name("alias.csv").hardlink_to(path.with_name("raw.csv"))
    with pytest.raises(market.MarketError):
        market.import_feed(path, archive)
