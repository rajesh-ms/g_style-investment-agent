import multiprocessing
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from research.journal import IntegrityError, Journal, SubmissionConflict


def _hold_submission(path, ready):
    from research.forecast.ledger import Ledger

    ledger = Ledger(Journal(path))
    with ledger.writer("live"):
        ledger.begin("live", {"action": "run", "cuts": ["2025-03-18"]})
        ready.send("running")
        ready.poll(30)


def test_only_a_dead_writer_can_be_recovered_across_processes(tmp_path):
    from research.forecast.ledger import Ledger

    path = tmp_path / "new" / "lab.db"
    ledger = Ledger(Journal(path))
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    with parent, child:
        process = ctx.Process(target=_hold_submission, args=(path, child))
        process.start()
        child.close()
        try:
            assert parent.poll(15) and parent.recv() == "running"
            with pytest.raises(SubmissionConflict):
                with ledger.writer("live"):
                    pytest.fail("a second process acquired a live submission")
            with pytest.raises(SubmissionConflict):
                ledger.finish("live", {}, "interrupted")
            assert ledger.read("live")["status"] == "running"
            with ledger.writer("other"):
                assert ledger.begin("other", {"action": "run", "cuts": ["2025-06-18"]})
                ledger.finish("other", {})
        finally:
            process.kill()
            process.join(10)
        assert not process.is_alive()
    with ledger.writer("live"):
        ledger.finish("live", {}, "interrupted")
    assert Ledger(Journal(path)).read("live")["status"] == "interrupted"


def test_writer_is_not_shared_by_threads_and_releases_on_exception(tmp_path):
    from research.forecast.ledger import Ledger

    ledger = Ledger(Journal(tmp_path / "lab.db"))
    with pytest.raises(InterruptedError):
        with ledger.writer("active"), ThreadPoolExecutor(1) as pool:
            ledger.begin("active", {"action": "run", "cuts": ["2025-03-18"]})
            with pytest.raises(SubmissionConflict):
                pool.submit(ledger.finish, "active", {}, "interrupted").result()
            raise InterruptedError
    with ledger.writer("active"):
        ledger.finish("active", {}, "interrupted")


def test_writer_owns_identity_before_begin_without_breaking_idempotent_reads(tmp_path):
    from research.forecast.ledger import Ledger

    journal = Journal(tmp_path / "lab.db")
    owner, other = Ledger(journal), Ledger(journal)
    request = dict(action="run", cuts=["2025-03-18"])
    with owner.writer("pending"):
        with pytest.raises(SubmissionConflict):
            other.begin("pending", request)
        assert owner.begin("pending", request)
        assert not other.begin("pending", request)


def test_submission_is_once_even_when_reopened(tmp_path):
    from research.forecast.ledger import Ledger
    journal = Journal(tmp_path / "ledger.db")
    store = Ledger(journal)
    def submit(_):
        return store.begin("one", {"action":"run", "cuts":["2025-03-18"]})
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(submit, range(2))) == [False, True]
    with pytest.raises(SubmissionConflict):
        store.begin("one", {"action":"run", "cuts":["2026-03-18"]})
    store.finish("one", {"answer":10})
    assert not submit(None)
    assert Ledger(journal).read("one")["result"] == {"answer":10}
    with journal.connect() as db:
        db.execute("DELETE FROM forecast_events WHERE sequence=2")
    with pytest.raises(IntegrityError):
        store.read("one")


def test_holdout_block_survives_alias_failure_and_concurrency(tmp_path):
    from research.forecast.ledger import Ledger
    ledger = Ledger(Journal(tmp_path/"lab.db"))
    command = dict(action="reserve", cuts=["2026-03-18"], dataset_id="a", policy="locked")
    ledger.begin("r", command)
    ledger.finish("r", {"locked":True})
    with pytest.raises(ValueError):
        ledger.begin("alias",dict(command,action="run",dataset_id="alias"))
    def claim(i):
        try:
            return ledger.begin(str(i),dict(command,action="holdout",parent_id="r"))
        except ValueError:
            return False
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(claim, (1,2))) == 1
    assert not claim(3)


def test_exposed_date_cannot_later_be_frozen(tmp_path):
    from research.forecast.ledger import Ledger
    ledger = Ledger(Journal(tmp_path/"lab.db"))
    ledger.begin("a",dict(action="run",cuts=["2026-06-18"],dataset_id="one"))
    with pytest.raises(ValueError):
        ledger.begin("b",dict(action="reserve",cuts=["2026-03-18"],dataset_id="alias"))


@pytest.mark.parametrize("first", ["run", "reserve"])
@pytest.mark.parametrize("dataset", ["a", "alias"])
def test_development_outcomes_cannot_cross_the_first_reserved_signal(tmp_path, first, dataset):
    from research.forecast.ledger import Ledger

    ledger = Ledger(Journal(tmp_path / "lab.db"))
    requests = {
        "reserve": dict(action="reserve", cuts=["2026-06-18"], dataset_id="a"),
        # The March signal exposes a June 30 close, after the June 18 cutoff.
        "run": dict(action="run", cuts=["2026-03-18"], dataset_id=dataset),
    }
    other = "reserve" if first == "run" else "run"
    assert ledger.begin(first, requests[first])
    ledger.finish(first, {})
    with pytest.raises(ValueError):
        ledger.begin(other, requests[other])
    assert ledger.begin("earlier", dict(requests["run"], cuts=["2025-12-18"]))


@pytest.mark.parametrize("first", ["pilot", "reserve"])
def test_pilot_and_reservation_exclude_each_other_across_aliases_at_begin(tmp_path, first):
    from research.forecast.ledger import Ledger

    path = tmp_path / "lab.db"
    ledger = Ledger(Journal(path))
    other = Ledger(Journal(path))
    requests = {
        "pilot": dict(action="pilot", cuts=["2026-06-18"], dataset_id="original"),
        "reserve": dict(action="reserve", cuts=["2026-03-18"], dataset_id="alias"),
    }
    second = "reserve" if first == "pilot" else "pilot"
    assert ledger.begin(first, requests[first])
    with pytest.raises(ValueError):
        other.begin(second, requests[second])
    ledger.finish(first, {}, "failed" if first == "pilot" else "completed")
    with pytest.raises(ValueError):
        other.begin(second, requests[second])
    # December's outcome crosses March's cutoff; September's does not.
    assert other.begin("earlier", dict(requests["pilot"], cuts=["2025-09-18"]))


@pytest.mark.parametrize("action", ["run", "pilot", "shadow"])
def test_practice_exposure_does_not_block_real_reservation_or_vice_versa(tmp_path, action):
    from research.forecast.ledger import Ledger

    ledger = Ledger(Journal(tmp_path / "lab.db"))
    request = dict(action=action, cuts=["2026-06-18"], dataset_id="alias")
    assert ledger.begin("practice", dict(request, space="practice"))
    assert ledger.begin("reserve", dict(action="reserve", cuts=["2026-03-18"], dataset_id="a"))
    assert ledger.begin("again", dict(request, space="practice"))
    with pytest.raises(ValueError):
        ledger.begin("real", dict(request, space="real"))
    with pytest.raises(ValueError):
        ledger.begin("typo", dict(request, space="reall"))


def test_holdout_must_match_reservation_space_even_with_identical_dataset(tmp_path):
    from research.forecast.ledger import Ledger

    ledger = Ledger(Journal(tmp_path / "lab.db"))
    reserve = dict(action="reserve", cuts=["2026-03-18"], dataset_id="a", policy="locked")
    ledger.begin("r", reserve)
    ledger.finish("r", {})
    claim = dict(reserve, action="holdout", parent_id="r")
    with pytest.raises(ValueError):
        ledger.begin("wrong", dict(claim, space="practice"))
    assert ledger.begin("practice", dict(reserve, space="practice"))
    assert ledger.begin("real", dict(claim, space="real"))


def test_recovered_reservation_can_be_replaced_but_not_claimed(tmp_path):
    from research.forecast.ledger import Ledger

    ledger = Ledger(Journal(tmp_path / "lab.db"))
    reserve = dict(action="reserve", cuts=["2026-06-18"], dataset_id="a", policy="locked")
    ledger.begin("crashed", reserve)
    with pytest.raises(ValueError):
        ledger.begin("concurrent", reserve)
    ledger.finish("crashed", {}, "interrupted")
    with pytest.raises(ValueError):
        ledger.begin("stale", dict(reserve, action="holdout", parent_id="crashed"))
    assert ledger.begin("replacement", reserve)


def test_holdout_claim_binds_the_snapshot_not_only_the_dataset_alias(tmp_path):
    from research.forecast.ledger import Ledger

    ledger = Ledger(Journal(tmp_path / "lab.db"))
    reserve = dict(action="reserve", cuts=["2026-06-18"], dataset_id="example",
                   snapshot="original", policy="locked")
    ledger.begin("r", reserve)
    ledger.finish("r", {})
    claim = dict(reserve, action="holdout", parent_id="r")
    with pytest.raises(ValueError):
        ledger.begin("wrong", dict(claim, snapshot="replacement"))
    assert ledger.begin("right", claim)


@pytest.mark.parametrize("status", ["completed", "failed", "interrupted"])
def test_consumption_survives_restart_and_labels_later_walk_forward_access(tmp_path, status):
    from research.forecast import ledger

    path = tmp_path / "lab.db"
    store = ledger.Ledger(Journal(path))
    reserve = dict(action="reserve", cuts=["2026-03-18", "2026-06-18"], dataset_id="a", policy="locked")
    claim = dict(reserve, action="holdout", parent_id="r")
    later = dict(action="run", cuts=["2026-09-18"], dataset_id="alias")
    store.begin("r", reserve)
    store.finish("r", {})
    assert not ledger.seen(store.records(), reserve["cuts"])
    store.begin("h", claim)
    with pytest.raises(ValueError):
        store.begin("ordinary", later)
    store.finish("h", {}, status)

    reopened = ledger.Ledger(Journal(path))
    assert not reopened.begin("h", claim)
    with pytest.raises(ValueError):
        reopened.begin("retry", claim)
    with pytest.raises(ValueError):
        reopened.begin("fresh", dict(reserve, dataset_id="alias", cuts=["2026-06-18"]))
    assert reopened.begin("ordinary", later)
    entries = reopened.records()
    assert ledger.seen(entries, ["2026-03-18"])
    assert ledger.seen(entries, later["cuts"])
    assert ledger.seen(entries, ["2025-12-18"])
    assert not ledger.seen(entries, ["2025-09-18"])
    assert not ledger.seen(entries, later["cuts"], space="practice")


@pytest.mark.parametrize("payload", ['{"action":"run","cuts":["2025-01-01"]}', b"corrupt"])
def test_tampered_claim_blocks_recovery_and_new_exposure(tmp_path, payload):
    from research.forecast.ledger import Ledger

    journal = Journal(tmp_path / "lab.db")
    ledger = Ledger(journal)
    reserve = dict(action="reserve", cuts=["2026-03-18"], dataset_id="a", policy="locked")
    ledger.begin("r", reserve)
    ledger.finish("r", {})
    ledger.begin("h", dict(reserve, action="holdout", parent_id="r"))
    with journal.connect() as db:
        db.execute("UPDATE forecast_events SET payload=? WHERE identity='h'", (payload,))
    reopened = Ledger(journal)
    with reopened.writer("h"), pytest.raises(IntegrityError):
        reopened.finish("h", {}, "interrupted")
    with pytest.raises(IntegrityError):
        reopened.begin("alias", dict(reserve, action="pilot", dataset_id="alias"))
    with pytest.raises(IntegrityError):
        reopened.records()


def test_rollback_prevents_replay(tmp_path):
    from research.forecast.ledger import Ledger
    clock = datetime(2026, 1, 1, tzinfo=UTC)
    ledger = Ledger(Journal(tmp_path/"test.db"), clock=lambda: clock)
    ledger.begin("a", {"action":"run","cuts":["2025-03-18"]})
    clock += timedelta(microseconds=1)
    ledger.finish("a", {})
    clock -= timedelta(microseconds=1)
    with pytest.raises(IntegrityError):
        ledger.read("a")
