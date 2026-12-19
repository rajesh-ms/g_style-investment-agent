import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research.desk import install
from research.journal import Journal
from research.valuation import calculate


def assumptions(**changes):
    return {
        "years": [{"fcff": "100", "sensitivity": "1"} for _ in range(2)],
        "discount_pct": "10", "growth_pct": "0", "net_debt": "0", "shares": "10",
        "rate_shock_pp": "2", "pass_through_pct": "50", "demand_pct": "-10",
        **changes,
    }


def test_constant_cash_flow():
    base = calculate(assumptions(), "100")["base"]
    assert base["value_per_share"] == "100.00"
    assert base["terminal_value"] == "1000.00"
    assert base["terminal_pv"] == "826.45"
    assert base["years"][1]["factor"] == "0.826446"
    assert base["years"][1]["pv"] == "82.64"


def test_shocks_move_each_flow_and_discount_factor_and_reach_the_observed_price():
    case = assumptions(years=[{"fcff": "130", "sensitivity": "1"},
                              {"fcff": "160", "sensitivity": "2"}],
                       discount_pct="20", growth_pct="5", net_debt="20",
                       rate_shock_pp="10", demand_pct="-5")
    result = calculate(case, "68")
    # At 25%, the final 150 supports 787.50 terminal, worth 504 today.
    downside = result["downside"]
    assert downside["discount_pct"] == "25"
    assert downside["years"] == [
        {"year": 1, "fcff": "125.00", "factor": "0.800000", "pv": "100.00"},
        {"year": 2, "fcff": "150.00", "factor": "0.640000", "pv": "96.00"},
    ]
    assert downside["terminal_pv"] == "504.00"
    assert downside["enterprise"] == "700.00"
    assert downside["equity"] == "680.00"
    assert downside["gap_per_share"] == "0.00"
    assert result["break_even_demand_pct"] == "-5.00"
    assert result["sensitivity_per_pct"] == "0.88"
    assert calculate(case, "68.88")["break_even_demand_pct"] == "-4.00"


@pytest.mark.parametrize("invalid", [
    {"years": []}, {"years": [{"fcff": "100"}]}, {"years": [{"fcff": "100", "sensitivity": ""}]},
    {"pass_through_pct": None}, {"shares": "0"}, {"shares": "-1"}, {"net_debt": 0.01},
    {"discount_pct": "0"}, {"growth_pct": "11"}, {"rate_shock_pp": "-20"},
    {"growth_pct": "-100"}, {"rate_shock_pp": "1e6"}, {"discount_pct": "NaN"},
])
def test_invalid_assumptions_prevent_valuation(invalid):
    with pytest.raises(ValueError):
        calculate(assumptions(**invalid), "100")


def test_zero_sensitivity_is_distinct_from_missing_and_has_no_unique_break_even():
    fixed = assumptions(years=[{"fcff": "100", "sensitivity": "0"}], rate_shock_pp="0")
    assert calculate(fixed, "100")["break_even_reason"] == "all_demand_levels"
    assert calculate(fixed, "99")["break_even_reason"] == "unreachable"
    assert calculate(fixed, "99")["break_even_demand_pct"] is None


URL = "/desk/valuations"
EXAMPLE = {"feed_id": "example-eod", "symbol": "EXAMPLE-02", "session": "2025-05-02",
           "decision_at": "2025-05-02T22:00:00Z", "share_basis": "as_traded",
           "assumptions": assumptions()}


def desk(root, archive=None):
    app = FastAPI()
    install(app, Journal(root / "journal.sqlite3"), root / "reviews", (), archive or root / "market")
    return TestClient(app)


@pytest.fixture
def client(tmp_path):
    manifest = Path(__file__).parents[1] / "fixtures/market/manifest.json"
    subprocess.run([sys.executable, "-m", "research.market", "import", manifest,
                    "--archive", tmp_path / "market"], check=True)
    with desk(tmp_path) as client:
        yield client


def confirm(client, body):
    preview = client.post(URL + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    return body | {"submission_id": str(uuid4()), "preview_digest": preview.json()["preview_digest"]}


def test_close_at_cutoff_survives_restart_and_retry(client, tmp_path):
    body = confirm(client, EXAMPLE)
    response = client.post(URL, json=body)
    assert response.status_code == 201, response.text
    study = response.json()
    result = study["result"]
    assert result["price"]["close"] == "100"
    assert result["price"]["session"] == "2025-05-02"
    assert result["price"]["available_at"] == study["decision_at"]
    assert result["inputs"]["assumptions"] == EXAMPLE["assumptions"]
    assert result["base"]["value_per_share"] == "100.00"
    assert result["downside"]["value_per_share"] == "81.82"
    assert result["break_even_demand_pct"] == "10.00"
    with desk(tmp_path) as reopened:
        assert reopened.post(URL, json=body).json() == study
        assert reopened.post(f"/desk/studies/{study['study_id']}/replay").json() == study


def test_preview_rejects_stale_early_or_incompatible_evidence(client):
    for change in ({"session": "2025-05-01"}, {"decision_at": "2025-05-02T21:59:59Z"},
                   {"feed_id": "unknown"}, {"symbol": "MISSING"}):
        assert client.post(URL + "/preview", json=EXAMPLE | change).status_code == 409
    for change in ({"share_basis": "split_adjusted"}, {"price": "99"},
                   {"assumptions": assumptions(shares="0")}, {"decision_at": "2025-05-02"}):
        assert client.post(URL + "/preview", json=EXAMPLE | change).status_code == 422


def test_missing_market_evidence_blocks_read_replay_and_retry(client, tmp_path):
    body = confirm(client, EXAMPLE)
    study = client.post(URL, json=body).json()
    path = f"/desk/studies/{study['study_id']}"
    with desk(tmp_path, tmp_path / "empty-archive") as reopened:
        assert reopened.get(path).status_code == 409
        assert reopened.post(path + "/replay").status_code == 409
        assert reopened.post(URL, json=body).status_code == 409


def test_preview_and_retry_are_bound_to_all_inputs(client):
    body = confirm(client, EXAMPLE)
    revised = body | {"assumptions": assumptions(net_debt="1")}
    assert client.post(URL, json=revised).status_code == 409
    assert client.post(URL, json=body).status_code == 201
    assert client.post(URL, json=revised).status_code == 409


def test_child_changes_only_shocks_and_keeps_verified_parent_price(client, tmp_path):
    parent = client.post(URL, json=confirm(client, EXAMPLE)).json()
    branch = EXAMPLE | {"parent_id": parent["study_id"],
                        "assumptions": assumptions(rate_shock_pp="0", demand_pct="-20")}
    child = client.post(URL, json=confirm(client, branch)).json()
    assert child["parent_id"] == parent["study_id"]
    assert child["parent_digest"] == parent["snapshot_digest"]
    assert child["result"]["market_digest"] == parent["result"]["market_digest"]
    assert child["result"]["price"] == parent["result"]["price"]
    assert child["result"]["downside"]["value_per_share"] == "80.00"
    with desk(tmp_path) as reopened:
        assert reopened.get(f"/desk/studies/{parent['study_id']}").json() == parent
        assert reopened.post(f"/desk/studies/{child['study_id']}/replay").json() == child
    for change in ({"symbol": "EXAMPLE-03"}, {"decision_at": "2025-05-02T23:00:00Z"},
                   {"assumptions": assumptions(shares="9")}, {"parent_id": str(uuid4())},
                   {"assumptions": assumptions(demand_pct="-10.0")}):
        assert client.post(URL + "/preview", json=branch | change).status_code == 409
