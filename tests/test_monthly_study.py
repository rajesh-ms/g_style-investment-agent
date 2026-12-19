from copy import deepcopy

import pytest

from research.journal import IntegrityError, Journal


@pytest.mark.parametrize("kind", ["monthly", "strategy"])
def test_interrupted_publication_leaves_no_partial_snapshot_and_can_retry(tmp_path, monkeypatch, kind):
    from pathlib import Path
    from research.forecast import strategies
    from research.monthly import Desk, example

    desk = Desk(Journal(tmp_path / "desk.db"))
    data = example.dataset(2, 1)
    if kind == "monthly":
        publish = desk.ingest
        folder = desk.root
    else:
        publish = lambda payload: strategies.pin(tmp_path, payload)
        folder = tmp_path / "strategies"

    def interrupt(target, staged):
        assert Path(staged).stat().st_size > 0
        assert not target.exists()
        raise OSError("publication interrupted")

    with monkeypatch.context() as disk:
        disk.setattr(Path, "hardlink_to", interrupt)
        with pytest.raises(OSError, match="publication interrupted"):
            publish(data)
    assert not list(folder.iterdir())
    key = publish(data)
    assert publish(data) == key
    [saved] = folder.iterdir()
    saved.write_bytes(b"damaged")
    with pytest.raises(IntegrityError):
        publish(data)
    assert saved.read_bytes() == b"damaged"


def test_practice_archive_pins_original_bytes_and_rejects_substitution(tmp_path):
    from research.monthly import Desk, example
    from research.journal import canonical
    from hashlib import sha256

    desk = Desk(Journal(tmp_path / "desk.db"))
    data = example.dataset()
    raw = (canonical(data) + "\n").encode()
    key = desk.ingest(raw)
    assert key == sha256(raw).hexdigest()
    assert desk.ingest(raw) == key
    assert desk.data(key) == data
    assert desk.history() == []
    (desk.root / f"{key}.json").write_bytes(canonical(data).encode())
    with pytest.raises(IntegrityError):
        desk.data(key)


def test_boundaries_must_be_ordered_contiguous_and_logged_before_any_fit(tmp_path):
    from research.monthly import Desk, example

    desk = Desk(Journal(tmp_path / "desk.db"))
    key = desk.ingest(example.dataset())
    policy = example.policy()
    assert policy["cuts"][0] == "2022-01-31"
    assert policy["cuts"][-1] == "2023-04-28"
    broken = deepcopy(policy)
    del broken["cuts"][1]
    with pytest.raises(ValueError):
        desk.develop(key, broken)
    with pytest.raises(ValueError):
        desk.develop(key, dict(policy, locked=policy["validation"]))
    assert [r["status"] for r in desk.history()] == ["rejected", "rejected"]


def test_development_does_not_open_test_prices_or_repeat_dates_under_an_alias(tmp_path):
    from research.monthly import Desk, example
    from research.studies import fingerprint

    data = example.dataset()
    policy = example.policy()
    desk = Desk(Journal(tmp_path / "desk.db"))
    report = desk.develop(desk.ingest(data), policy)
    assert report["mode"] == "fictional"
    result = report["result"]
    assert len([t for t in result["trials"] if t["stage"] == "validation"]) == 8
    assert result["months"][-1]["end"] < policy["locked"]
    assert result["months"][0]["cut"] == "2022-07-29"
    assert len(result["months"][0]["rankings"]["momentum"]) == 12
    assert result["negative_control"]["repetitions"] >= 2
    assert desk.read(report["id"]) == report
    altered = deepcopy(data)
    for bar in altered["bars"]:
        if bar["session"] >= policy["locked"]:
            bar["close"] *= 2
            del bar["digest"]
            bar["digest"] = fingerprint(bar)
    other = Desk(Journal(tmp_path / "other.db"))
    assert other.develop(other.ingest(altered), policy)["result"] == result
    with pytest.raises(ValueError, match="reserved"):
        desk.develop(desk.ingest(dict(data, name="Renamed")), policy)
    assert desk.history()[0]["status"] == "rejected"


def test_locked_contest_runs_once_with_stresses_and_an_unchanged_cohort(tmp_path):
    from research.monthly import Desk, example

    desk = Desk(Journal(tmp_path / "desk.db"))
    policy = example.policy()
    dev = desk.develop(desk.ingest(example.dataset()), policy)
    locked = desk.evaluate(dev["id"])
    result = locked["result"]
    assert result["leader"] == dev["result"]["leader"]
    assert result["leader"] is not None
    assert [m["cut"] for m in result["months"]] == policy["cuts"][9:]
    assert {"double_cost", "delay", "liquid_half", "shift_start", "remove_best"} <= result["stresses"].keys()
    assert {"equal_weight", "momentum"} <= result["accounts"].keys()
    assert len(result["accounts"]["equal_weight"]["periods"]) == 7
    assert result["decision"]["verdict"] in {"inconclusive", "reject"}
    assert all(len(m["outcome"]["returns"]) == 12 for m in result["months"])
    assert desk.read(locked["id"]) == locked
    with pytest.raises(ValueError, match="consumed"):
        Desk(Journal(tmp_path / "desk.db")).evaluate(dev["id"])


def test_beta_pairs_the_market_gap_with_the_account_period_that_owns_it(tmp_path):
    from research.monthly import Desk, example
    from research.studies import fingerprint

    desk = Desk(Journal(tmp_path / "beta.db"))
    data = example.dataset()
    for bar in data["bars"]:
        if bar["id"] == "INDEX":
            value = 10 if bar["session"] < "2022-09-01" else 11
            bar.update(open=value, close=value)
            if bar["session"] == "2022-10-03":
                bar["close"] = 88  # terminal liquidation uses the open
            del bar["digest"]
            bar["digest"] = fingerprint(bar)
    report = desk.develop(desk.ingest(data), example.policy())["result"]
    assert report["months"][0]["outcome"]["index_return"] == pytest.approx(.1)
    for account in report["accounts"].values():
        august, september = account["periods"]
        assert august["index_return"] == 0
        assert september["index_return"] == pytest.approx(.1)
        change = september["net_return"] - august["net_return"]
        assert account["summary"]["beta"] == pytest.approx(change / .1)


def test_interrupted_evaluation_spends_its_reservation(tmp_path, monkeypatch):
    from research.monthly import Desk, example, study

    desk = Desk(Journal(tmp_path / "desk.db"))
    dev = desk.develop(desk.ingest(example.dataset()), example.policy())
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt
    monkeypatch.setattr(study, "evaluate", interrupt)
    with pytest.raises(KeyboardInterrupt):
        desk.evaluate(dev["id"])
    with pytest.raises(ValueError, match="consumed"):
        desk.evaluate(dev["id"])
    assert desk.history()[1]["status"] == "interrupted"


def test_unpriced_delisting_remains_in_the_account_and_bounds_are_not_training_labels(tmp_path):
    from research.monthly import Desk, example
    from research.studies import fingerprint

    data = example.dataset()
    last = next(r for r in data["bars"] if r["session"] == "2023-05-15" and r["id"] == "DEMO-0001")
    last.update(terminal="delist", recovery=None)
    del last["digest"]
    last["digest"] = fingerprint(last)
    desk = Desk(Journal(tmp_path / "desk.db"))
    dev = desk.develop(desk.ingest(data), example.policy())
    result = desk.evaluate(dev["id"])["result"]
    assert not result["complete"]
    assert result["months"][-1]["outcome"]["missing"] == ["DEMO-0001"]
    assert result["accounts"]["equal_weight"]["periods"][-1]["unresolved_weight"] > 0
    low, high = result["recovery_bounds"]
    assert low["equity"]["equal_weight"] < high["equity"]["equal_weight"]
    assert result["decision"]["verdict"] in {"invalid", "inconclusive"}


def test_execution_never_uses_a_mark_corrected_after_the_next_decision():
    from research.monthly import example, study
    from research.studies import fingerprint

    data = example.dataset()
    policy = example.policy()
    dev = study.develop(data, policy)
    before = study.evaluate(data, dev)
    original = next(r for r in data["bars"] if r["id"] == "DEMO-0001" and r["session"] == "2022-11-30")
    stamp = "2023-05-01T18:00:00Z"
    correction = dict(original, close=500, revision=2, supersedes=original["digest"],
                      retrieved_at=stamp, available_at=stamp)
    del correction["digest"]
    data["bars"].append(dict(correction, digest=fingerprint(correction)))
    after = study.evaluate(data, dev)
    for account in ("equal_weight", "momentum"):
        assert after["accounts"][account]["periods"][:2] == before["accounts"][account]["periods"][:2]
