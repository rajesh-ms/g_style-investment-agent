from datetime import datetime
from itertools import groupby

import pytest

from research.journal import IntegrityError, Journal
from research.monthly import Desk, example
from research.studies import fingerprint


def through(data, session):
    return dict(data, bars=[r for r in data["bars"] if r["session"] <= session])


@pytest.fixture
def rehearsal(tmp_path):
    now = [datetime.fromisoformat("2022-01-31T23:00:00Z")]
    desk = Desk(Journal(tmp_path / "paper.db"), clock=lambda: now[0])
    data = example.dataset(4, 2)
    return now, desk, data, desk.ingest(through(data, "2022-01-31"))


def test_paper_registration_is_timestamped_and_contains_only_preauction_intent(rehearsal):
    now, desk, data, key = rehearsal
    saved = desk.register(key, "2022-01-31", size=4, top=2)
    assert saved["mode"] == "simulated"
    assert saved["origin"] == desk.history()[0]["origin"] == "fictional"
    assert saved["created_at"] == "2022-01-31T23:00:00Z"
    result = saved["result"]
    assert result["decision"]["verdict"] == "pending"
    assert len(result["intents"]["momentum"]["orders"]) == 2
    assert "outcome" not in result["months"][0]
    assert desk.read(saved["id"]) == saved
    with pytest.raises(ValueError, match="registered"):
        desk.register(key, "2022-01-31", size=4, top=2)


@pytest.mark.parametrize("stamp", ["2022-01-31T22:59:59Z", "2022-02-01T14:30:00Z"])
def test_outside_window_is_not_registered(tmp_path, stamp):
    desk = Desk(Journal(tmp_path / "demo.db"), clock=lambda: datetime.fromisoformat(stamp))
    data = through(example.dataset(4, 2), "2022-01-31")
    with pytest.raises(ValueError, match="window"):
        desk.register(desk.ingest(data), "2022-01-31", size=4, top=2)


def test_prior_execution_exposure_blocks_an_alias_even_if_the_export_disappears(rehearsal):
    _, desk, data, key = rehearsal
    future = desk.ingest(data)
    (desk.root / f"{future}.json").unlink()
    with pytest.raises(ValueError, match="exposed"):
        desk.register(key, "2022-01-31", size=4, top=2)


def test_carry_at_close_then_resolve_and_link_an_actual_correction(rehearsal):
    now, desk, data, key = rehearsal
    first = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-02-28T23:00:00Z")
    next_key = desk.ingest(through(data, "2022-02-28"))
    with pytest.raises(ValueError, match="pending"):
        desk.settle(first["id"], next_key)
    second = desk.register(next_key, "2022-02-28", previous=first["id"], size=4, top=2)
    assert second["result"]["states"]["momentum"]["shares"]
    now[0] = datetime.fromisoformat("2022-03-01T23:00:00Z")
    finish = through(data, "2022-03-01")
    final_key = desk.ingest(finish)
    saved = desk.settle(first["id"], final_key)
    assert saved["result"]["complete"] and saved["mode"] == "simulated"
    assert saved["result"]["accounts"]["momentum"]["periods"][0]["state"] == second["result"]["states"]["momentum"]
    with pytest.raises(ValueError):
        desk.settle(first["id"], final_key)
    with pytest.raises(ValueError):
        desk.settle(saved["id"], final_key, correction=True)
    original = next(b for b in finish["bars"] if b["session"] == "2022-03-01" and b["id"] == "DEMO-0001")
    revised = dict(original, revision=2, open=60, supersedes=original["digest"],
                   available_at="2022-03-01T22:00:00Z", retrieved_at="2022-03-01T22:01:00Z")
    del revised["digest"]
    finish["bars"].append(dict(revised, digest=fingerprint(revised)))
    correction = desk.settle(saved["id"], desk.ingest(finish), correction=True)
    assert correction["parent_id"] == saved["id"]
    assert correction["result"]["months"][0]["outcome"] != saved["result"]["months"][0]["outcome"]
    assert desk.read(saved["id"]) == saved
    assert desk.read(first["id"]) == first


def test_a_gap_in_registration_breaks_the_chain(rehearsal):
    now, desk, data, key = rehearsal
    first = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-03-31T22:00:00Z")
    later = desk.ingest(through(data, "2022-03-31"))
    with pytest.raises(ValueError, match="consecutive"):
        desk.register(later, "2022-03-31", previous=first["id"], size=4, top=2)


def test_fitted_candidates_require_a_real_passing_evaluation(rehearsal):
    _, desk, _, key = rehearsal
    with pytest.raises((ValueError, LookupError)):
        desk.register(key, "2022-01-31", candidate="tree_2_50", size=4, top=2)


def test_as_of_cannot_import_tomorrows_receipts(rehearsal):
    _, desk, data, _ = rehearsal
    with pytest.raises(ValueError, match="future"):
        desk.ingest(dict(data, mode="as_of"))


def test_exit_calendar_date_alone_is_not_evidence_of_opening(rehearsal):
    now, desk, data, key = rehearsal
    registration = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-03-01T14:29:59Z")
    before_exit = desk.ingest(through(data, "2022-02-28"))
    with pytest.raises(ValueError, match="pending"):
        desk.settle(registration["id"], before_exit)


def test_settlement_cannot_replace_the_execution_already_carried_into_next_month(rehearsal):
    now, desk, data, key = rehearsal
    first = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-02-28T23:00:00Z")
    desk.register(desk.ingest(through(data, "2022-02-28")), "2022-02-28",
                  previous=first["id"], size=4, top=2)
    now[0] = datetime.fromisoformat("2022-03-01T23:00:00Z")
    bar = next(r for r in data["bars"] if r["session"] == "2022-02-01" and r["id"] == "DEMO-0001")
    bar["open"] = 999
    del bar["digest"]
    bar["digest"] = fingerprint(bar)
    changed = desk.ingest(through(data, "2022-03-01"))
    with pytest.raises(ValueError, match="carried"):
        desk.settle(first["id"], changed)


def test_correction_cannot_reprice_a_completed_fill_without_a_successor(rehearsal):
    now, desk, data, key = rehearsal
    first = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-03-01T23:00:00Z")
    finish = through(data, "2022-03-01")
    original = desk.settle(first["id"], desk.ingest(finish))
    bar = next(b for b in finish["bars"] if b["session"] == "2022-02-01" and b["id"] == "DEMO-0001")
    bar["open"] = 999
    del bar["digest"]
    bar["digest"] = fingerprint(bar)
    with pytest.raises(ValueError, match="execution"):
        desk.settle(original["id"], desk.ingest(finish), correction=True)
    assert desk.read(original["id"]) == original


@pytest.mark.parametrize("reverse", [False, True])
def test_adjacent_settlements_must_agree_on_the_shared_opening_auction(rehearsal, reverse):
    now, desk, data, key = rehearsal
    first = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-02-28T23:00:00Z")
    second = desk.register(desk.ingest(through(data, "2022-02-28")), "2022-02-28",
                           previous=first["id"], size=4, top=2)
    now[0] = datetime.fromisoformat("2022-04-01T22:00:00Z")
    earlier = first["id"], desk.ingest(through(data, "2022-03-01"))
    bar = next(b for b in data["bars"] if b["session"] == "2022-03-01" and b["id"] == "DEMO-0001")
    bar["open"] = 999
    del bar["digest"]
    bar["digest"] = fingerprint(bar)
    later = second["id"], desk.ingest(through(data, "2022-04-01"))
    accepted, conflict = (later, earlier) if reverse else (earlier, later)
    desk.settle(*accepted)
    with pytest.raises(ValueError, match="shared auction"):
        desk.settle(*conflict)


def test_adjacent_month_cannot_settle_while_its_neighbor_is_running(rehearsal):
    from research.journal import SubmissionConflict

    now, desk, data, key = rehearsal
    first = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-02-28T23:00:00Z")
    second = desk.register(desk.ingest(through(data, "2022-02-28")), "2022-02-28",
                           previous=first["id"], size=4, top=2)
    now[0] = datetime.fromisoformat("2022-04-01T22:00:00Z")
    final = desk.ingest(through(data, "2022-04-01"))
    desk.ledger.begin("busy", dict(action="monthly:settle", mode="simulated", dataset_id=final,
                                   parent_id=first["id"]))
    with pytest.raises(SubmissionConflict, match="Adjacent"):
        desk.settle(second["id"], final)


def test_second_paper_month_preserves_the_entire_risk_path_and_ancestor_sources(rehearsal):
    now, desk, data, key = rehearsal
    first = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-02-28T23:00:00Z")
    second = desk.register(desk.ingest(through(data, "2022-02-28")), "2022-02-28",
                           previous=first["id"], size=4, top=2)
    now[0] = datetime.fromisoformat("2022-04-01T22:00:00Z")
    result = desk.settle(second["id"], desk.ingest(through(data, "2022-04-01")))
    account = result["result"]["accounts"]["momentum"]
    assert len(account["periods"]) == 2
    assert account["summary"]["total_return"] == pytest.approx(account["periods"][-1]["equity"] / 100000 - 1)
    (desk.root / f"{key}.json").unlink()
    with pytest.raises(IntegrityError):
        desk.read(result["id"])


def test_cumulative_ranking_and_beta_include_settled_months_without_changing_intent(rehearsal):
    now, desk, data, key = rehearsal
    first = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-02-28T23:00:00Z")
    second = desk.register(desk.ingest(through(data, "2022-02-28")), "2022-02-28",
                           previous=first["id"], size=4, top=2)
    now[0] = datetime.fromisoformat("2022-03-01T23:00:00Z")
    original = desk.settle(first["id"], desk.ingest(through(data, "2022-03-01")))
    now[0] = datetime.fromisoformat("2022-04-01T22:00:00Z")
    final = desk.ingest(through(data, "2022-04-01"))
    archive = desk.root / f"{original['dataset_id']}.json"
    raw = archive.read_bytes()
    archive.unlink()
    with pytest.raises(IntegrityError):
        desk.settle(second["id"], final)
    archive.write_bytes(raw)
    saved = desk.settle(second["id"], final)
    account = saved["result"]["accounts"]["momentum"]
    assert account["periods"][0] == original["result"]["accounts"]["momentum"]["periods"][0]
    assert account["summary"]["coverage"] == 1
    assert account["summary"]["mean_rho"] is not None
    assert account["summary"]["beta"] is not None
    assert desk.read(second["id"]) == second
    archive.unlink()
    with pytest.raises(IntegrityError):
        desk.read(saved["id"])


def test_loss_of_parent_archive_prevents_replay_even_if_child_data_is_valid(rehearsal):
    now, desk, data, key = rehearsal
    first = desk.register(key, "2022-01-31", size=4, top=2)
    now[0] = datetime.fromisoformat("2022-03-01T23:00:00Z")
    settled = desk.settle(first["id"], desk.ingest(through(data, "2022-03-01")))
    (desk.root / f"{key}.json").unlink()
    with pytest.raises(IntegrityError):
        desk.read(settled["id"])


def test_declared_dates_do_not_replace_a_contemporaneous_local_receipt(rehearsal):
    now, desk, data, _ = rehearsal
    now[0] = datetime.fromisoformat("2022-02-01T00:01:00Z")
    key = desk.ingest(dict(through(data, "2022-01-31"), mode="as_of"))
    with pytest.raises(ValueError, match="capture"):
        desk.register(key, "2022-01-31")


def test_backfilled_daily_prices_cannot_be_called_observed(rehearsal):
    now, desk, data, _ = rehearsal
    market = dict(data, mode="as_of")
    key = desk.ingest(through(market, "2022-01-31"))
    first = desk.register(key, "2022-01-31")
    assert first["mode"] == "simulated"
    now[0] = datetime.fromisoformat("2022-08-31T21:00:00Z")
    retrospective = desk.ingest(through(market, "2022-03-01"))
    with pytest.raises(ValueError, match="capture"):
        desk.settle(first["id"], retrospective)


def test_backfilled_daily_prices_cannot_fund_a_successor(rehearsal):
    now, desk, _, _ = rehearsal
    market = dict(example.dataset(500, 1), mode="as_of")
    first = desk.register(desk.ingest(through(market, "2022-01-31")), "2022-01-31")
    now[0] = datetime.fromisoformat("2022-02-28T23:00:00Z")
    cumulative = desk.ingest(through(market, "2022-02-28"))
    with pytest.raises(ValueError, match="capture"):
        desk.register(cumulative, "2022-02-28", previous=first["id"])


def capture_month(now, desk, market):
    first = desk.register(desk.ingest(through(market, "2022-01-31")), "2022-01-31")
    keys = []
    for day, rows in groupby(market["bars"], key=lambda r: r["session"]):
        if "2022-02-01" <= day <= "2022-03-01":
            now[0] = datetime.fromisoformat(day + "T22:00:00Z")
            keys.append(desk.ingest(dict(market, listings=[], bars=list(rows))))
    now[0] = datetime.fromisoformat("2022-03-02T22:00:00Z")
    return first, keys


def test_late_exit_price_does_not_complete_an_unwitnessed_outcome(rehearsal):
    now, desk, data, _ = rehearsal
    market = dict(through(data, "2022-03-01"), mode="as_of")
    late = next(b for b in market["bars"] if b["session"] == "2022-03-01" and b["id"] == "DEMO-0001")
    market["bars"].remove(late)
    first, _ = capture_month(now, desk, market)
    late["retrieved_at"] = "2022-03-02T15:00:00Z"
    del late["digest"]
    market["bars"].append(dict(late, digest=fingerprint(late)))
    saved = desk.settle(first["id"], desk.ingest(market))
    outcome = saved["result"]["months"][0]["outcome"]
    assert outcome["missing"] == ["DEMO-0001"]
    assert len(outcome["returns"]) == 3


def test_late_revision_of_a_captured_exit_only_changes_a_linked_correction(rehearsal):
    now, desk, data, _ = rehearsal
    market = dict(through(data, "2022-03-01"), mode="as_of")
    first, _ = capture_month(now, desk, market)
    old = next(b for b in market["bars"] if b["session"] == "2022-03-01" and b["id"] == "DEMO-0001")
    revision = dict(old, revision=2, open=60, supersedes=old["digest"],
                    available_at="2022-03-02T15:00:00Z", retrieved_at="2022-03-02T15:00:00Z")
    del revision["digest"]
    market["bars"].append(dict(revision, digest=fingerprint(revision)))
    key = desk.ingest(market)
    saved = desk.settle(first["id"], key)
    assert saved["origin"] == desk.history()[0]["origin"] == "as_of"
    corrected = desk.settle(saved["id"], key, correction=True)
    entry = next(b["open"] for b in market["bars"] if b["session"] == "2022-02-01" and b["id"] == old["id"])
    for record, price in [(saved, old["open"]), (corrected, 60)]:
        outcome = desk.read(record["id"])["result"]["months"][0]["outcome"]
        assert outcome["returns"][old["id"]] == pytest.approx(price / entry - 1)


def test_daily_archive_required_for_new_and_saved_paper_results(rehearsal):
    now, desk, data, _ = rehearsal
    market = dict(through(data, "2022-03-01"), mode="as_of")
    first, daily = capture_month(now, desk, market)
    key = desk.ingest(market)
    source = desk.root / f"{daily[2]}.json"
    raw = source.read_bytes()
    source.unlink()
    with pytest.raises(IntegrityError):
        desk.settle(first["id"], key)
    source.write_bytes(raw)
    saved = desk.settle(first["id"], key)
    source.write_bytes(b"{}")
    with pytest.raises(IntegrityError):
        desk.read(saved["id"])


@pytest.mark.parametrize("action", ["register", "settle"])
@pytest.mark.parametrize("version", [1, 2])
def test_prior_execution_rules_are_read_only(rehearsal, monkeypatch, action, version):
    from research.monthly import study

    now, desk, data, key = rehearsal
    old_rules = dict(study.rules(), version=version)
    with monkeypatch.context() as legacy:
        legacy.setattr(study, "rules", lambda: old_rules)
        first = desk.register(key, "2022-01-31", size=4, top=2)
    assert desk.read(first["id"]) == first
    session = "2022-02-28" if action == "register" else "2022-03-01"
    now[0] = datetime.fromisoformat(session + "T23:00:00Z")
    later = desk.ingest(through(data, session))
    with pytest.raises(ValueError, match="rules"):
        if action == "register":
            desk.register(later, session, previous=first["id"], size=4, top=2)
        else:
            desk.settle(first["id"], later)
