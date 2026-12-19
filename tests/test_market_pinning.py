"""Count real archive verifications across complete desk operations."""

from collections import Counter

import pytest

import test_backtest as backtest
import test_outcomes as forecasts
import test_portfolio as portfolio
import test_setups as setups
import test_valuation as valuation
from test_portfolio import case, client

from research import market, outcomes
from research.journal import Journal
from research.studies import StudyBook


@pytest.fixture
def loads(monkeypatch):
    counts = Counter()
    load = market._load

    def counted(root, feed_id):
        counts[feed_id] += 1
        return load(root, feed_id)

    def take():
        result = dict(counts)
        counts.clear()
        return result

    monkeypatch.setattr(market, "_load", counted)
    return take


def test_portfolio_shares_one_review_with_parent_and_record_evaluation(client, case, loads):
    parent = portfolio.save(client, case)
    loads()
    submission = portfolio.confirm(client, case | {"parent_id": parent["study_id"]})
    preview = loads()
    child = client.post(portfolio.URL, json=submission).json()
    submit = loads()
    assert child["parent_digest"] == parent["snapshot_digest"]
    assert child["result"]["prices"][portfolio.A]["close"] == "100"
    assert client.post(f"/desk/studies/{child['study_id']}/replay").json() == child
    assert [preview, submit, loads()] == [{"example-eod": 1}] * 3


def test_backtest_reuses_review_for_original_prints_and_benchmark(tmp_path, loads):
    backtest.feed(tmp_path, revise=True)
    api = backtest.client(tmp_path)
    loads()
    frozen = backtest.post(api, "/freeze", dataset=backtest.data())
    assert loads() == {"fiction": 1}
    plan = backtest.post(api, "/preview", experiment_id=frozen["study_id"], interval="training",
                         rule=backtest.rule())
    loads()
    trial = backtest.post(api, "", preview_id=plan["study_id"], preview_digest=plan["snapshot_digest"])
    simulate = loads()
    assert trial["result"]["strategy"]["ledger"][0]["price"] == "10"
    assert api.post(f"/desk/backtests/{trial['study_id']}/replay").json() == trial
    assert [simulate, loads()] == [{"fiction": 1}] * 2


@pytest.mark.parametrize("kind", ["setup", "valuation"])
def test_revised_setup_and_linked_valuation_share_feed_verification(tmp_path, loads, kind):
    if kind == "setup":
        setups.altered_feed(tmp_path, correction=True)
        api = setups.desk(tmp_path)
        url, prepare, body = setups.URL, setups.confirmation, setups.example()
    else:
        market.import_feed(setups.MANIFEST, tmp_path / "market")
        api = valuation.desk(tmp_path)
        url, prepare = valuation.URL, valuation.confirm
        parent = api.post(url, json=prepare(api, valuation.EXAMPLE)).json()
        body = valuation.EXAMPLE | {"parent_id": parent["study_id"],
                                    "assumptions": valuation.assumptions(demand_pct="-20")}
    loads()
    payload = prepare(api, body)
    preview = loads()
    saved = api.post(url, json=payload).json()
    submit = loads()
    assert api.post(f"/desk/studies/{saved['study_id']}/replay").json() == saved
    assert [preview, submit, loads()] == [{"example-eod": 1}] * 3


def test_outcome_intake_shares_catalog_and_replay_reviews_per_feed(tmp_path, loads):
    now = [forecasts.NOW]
    forecasts.feed(tmp_path)
    api = forecasts.desk(tmp_path, now)
    first = forecasts.save(api, forecasts.forecast())
    forecasts.save(api, forecasts.forecast(target_usd="116"))
    market.import_feed(forecasts.SOURCE / "manifest.json", tmp_path)
    now[0] = forecasts.DEADLINE
    loads()
    submission = forecasts.confirmation(api, forecasts.resolve(first))
    preview = loads()
    assert api.post(forecasts.URL, json=submission).json()["status"] == "resolved"
    submit = loads()
    book = StudyBook(Journal(tmp_path / "test.sqlite3"))
    assert outcomes.summary(book, tmp_path)["simulated"]["resolved"] == 2
    assert [preview, submit, loads()] == [{"initial": 1, "example-eod": 1}] * 3


def test_replay_reselects_each_deadline_and_rechecks_digest_next_time(tmp_path, loads):
    def revise(bars):
        bar = next(b for b in bars if b["session"] == "2025-05-09" and b["symbol"] == "EXAMPLE-02")
        bars.append({**bar, "revision": 2, "close": "112", "available_at": "2025-05-10T00:00:00Z"})

    forecasts.feed(tmp_path, "example-eod", "2025-05-09", edit=revise)
    api = forecasts.desk(tmp_path, ["2025-05-12T00:00:00Z"])
    for deadline, price in [(forecasts.DEADLINE, "115"), ("2025-05-10T00:00:00Z", "112")]:
        record = forecasts.save(api, forecasts.historical(deadline=deadline))
        assert forecasts.save(api, forecasts.resolve(record))["score"]["exit"] == price
    loads()
    assert api.get(forecasts.URL).json()["summary"]["historical"]["resolved"] == 2
    replay = loads()
    (tmp_path / "market/example-eod/source.bin").write_bytes(b"changed")
    assert api.get(forecasts.URL).status_code == 409
    assert replay == {"example-eod": 1}


def test_damaged_feed_at_deadline_is_not_retried_as_missing_prices(tmp_path, loads):
    now = [forecasts.NOW]
    forecasts.feed(tmp_path)
    api = forecasts.desk(tmp_path, now)
    pending = forecasts.save(api, forecasts.forecast())
    market.import_feed(forecasts.SOURCE / "manifest.json", tmp_path)
    (tmp_path / "market/example-eod/bars.json").write_bytes(b"changed")
    now[0] = forecasts.DEADLINE
    loads()
    assert api.post(forecasts.URL + "/preview", json=forecasts.resolve(pending)).status_code == 409
    assert loads() == {"initial": 1, "example-eod": 1}


def test_shared_review_is_isolated_from_returned_data_and_other_archives(tmp_path, loads):
    name = forecasts.feed(tmp_path, actions=[dict(symbol=portfolio.A, session="2025-05-06",
                                                 type="split", value="2", available_at=forecasts.NOW)])
    other = tmp_path / "other"
    other.mkdir()
    forecasts.feed(other)
    with market.read_operation():
        market.catalog(tmp_path)[0]["symbols"].clear()
        history = market.inspect(tmp_path, name, portfolio.A)
        history["bars"][-1]["close"] = "999"
        snapshot = market.pin(tmp_path, name, portfolio.A, forecasts.NOW)
        assert snapshot["bars"][-1]["close"] == "110"
        snapshot["bars"][-1]["close"] = "999"
        snapshot["actions"][0]["value"] = "3"
        snapshot["license"]["use"] = False
        fresh = market.pin(tmp_path, name, portfolio.A, forecasts.NOW)
        assert fresh["bars"][-1]["close"] == "110"
        assert fresh["actions"][0]["value"] == "2" and fresh["license"]["use"]
        assert market.pin(other, name, portfolio.A, forecasts.NOW)["actions"] == []
    assert loads() == {name: 2}
