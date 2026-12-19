from datetime import datetime

import pytest

from research.journal import Journal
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


def test_second_paper_month_preserves_the_entire_risk_path_and_ancestor_sources(rehearsal):
    from research.journal import IntegrityError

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


def test_loss_of_parent_archive_prevents_replay_even_if_child_data_is_valid(rehearsal):
    from research.journal import IntegrityError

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
