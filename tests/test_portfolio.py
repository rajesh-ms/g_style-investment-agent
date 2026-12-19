import json
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from research import market
from research.journal import IntegrityError, Journal, SubmissionConflict
from research.studies import StudyBook

URL = "/desk/portfolios"
A, B, FUND = "EXAMPLE-02", "EXAMPLE-03", "EXAMPLE-INDEX"
TIME = "2025-05-02T22:00:00Z"
SESSION = "2025-05-02"


def desk(root, archive=None):
    from research import portfolio

    app = FastAPI()
    router = APIRouter(prefix="/desk")
    book = StudyBook(Journal(root / "journal.sqlite3"))

    @app.exception_handler(IntegrityError)
    @app.exception_handler(SubmissionConflict)
    async def conflict(_, exc):
        return JSONResponse({"detail": "Conflict"}, status_code=409)

    @router.get("/studies/{study_id}")
    @router.post("/studies/{study_id}/replay")
    def read(study_id: str):
        return book.read(study_id)

    portfolio.install(router, book, archive or root)
    app.include_router(router)
    return TestClient(app)


@pytest.fixture
def client(tmp_path):
    market.import_feed(Path(__file__).parents[1] / "fixtures/market/manifest.json", tmp_path)
    with desk(tmp_path) as api:
        yield api


@pytest.fixture
def case():
    return {
        "workspace": "fictional", "name": "Practice", "decision_at": TIME, "session": SESSION,
        "feed_id": "example-eod", "holdings_session": SESSION, "available_at": TIME, "cash": "8200",
        "holdings": [
            {"symbol": A, "unit": "shares", "amount": "8", "kind": "direct"},
            {"symbol": FUND, "unit": "usd", "amount": "1000", "kind": "fund",
             "weights_session": SESSION, "weights_available_at": TIME,
             "weights": [{"issuer": A, "pct": "40"}, {"issuer": B, "pct": "60"}]},
        ],
        "policy": {
            "name": "Practice limits", "version": "1", "objective": "Limit drawdown",
            "horizon": "One year", "benchmark": "Example index", "cap_pct": "15",
            "cash_floor": "100", "loss_limit_pct": "10", "comparison": "inclusive",
            "ranking": "highest_score", "tie": "share", "missing": "block",
            "exit": "manual", "max_weight_age_days": "0", "confirmed": True,
        },
        "downside": {"issuer": A, "loss_pct": "50", "other_loss_pct": "10"},
        "no_change_score": "1",
        "alternatives": [{"name": "Add A", "symbol": A, "amount": "500", "cost": "0",
                          "funding": None, "score": "9"}],
    }


def confirm(client, body):
    preview = client.post(URL + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    return body | {"submission_id": str(uuid4()), "preview_digest": preview.json()["preview_digest"]}


def save(client, body):
    response = client.post(URL, json=confirm(client, body))
    assert response.status_code == 201, response.text
    return response.json()


def test_cap_beats_rank(client, case):
    study = save(client, case)
    before, after = study["result"]["alternatives"]
    assert before["name"] == "No change"
    assert before["exposures"][A] == {"direct": "800", "indirect": "400", "pct": "12"}
    assert after["exposures"][A]["pct"] == "17"
    assert before["rank"] == 1 and after["rank"] is None
    assert after["score"] == "9"
    assert after["vetoes"] == ["EXAMPLE-02 exposure 17% exceeds 15%."]


@pytest.fixture
def new_fund(case):
    direct, fund = case["holdings"]
    case.update(cash="8600", holdings=[direct | {"unit": "usd", "amount": "1400"}])
    case["alternatives"][0].update(name="Buy fund", **{k: v for k, v in fund.items() if k != "unit"})
    return case


def test_first_fund_purchase_combines_issuer_risk_before_ranking(client, new_fund):
    study = save(client, new_fund)
    before, after = study["result"]["alternatives"]
    assert before["exposures"] == {A: {"direct": "1400", "indirect": "0", "pct": "14"}}
    assert after["exposures"] == {
        A: {"direct": "1400", "indirect": "400", "pct": "18"},
        B: {"direct": "0", "indirect": "600", "pct": "6"},
    }
    assert (after["concentration_pct"], after["cash"], after["loss"]) == ("18", "7600", "960")
    assert after["vetoes"] == ["EXAMPLE-02 exposure 18% exceeds 15%."]
    assert before["rank"] == 1 and after["rank"] is None
    assert study["result"]["inputs"]["alternatives"] == new_fund["alternatives"]
    assert client.post(f"/desk/studies/{study['study_id']}/replay").json() == study


def test_unheld_purchase_requires_an_explicit_type_even_on_submit(client, case):
    case["holdings"] = case["holdings"][:1]
    buy = case["alternatives"][0]
    buy.update(symbol=FUND, amount="1000")
    for extra in [{}, {"kind": "unknown"}, {"kind": "fund"}, {"kind": None}]:
        body = case | {"alternatives": [buy | extra]}
        assert client.post(URL + "/preview", json=body).status_code == 422
        assert client.post(URL, json=body | {"submission_id": str(uuid4()), "preview_digest": "x"}).status_code == 422


def test_held_purchases_inherit_the_position_and_cannot_override_it(client, case):
    buy = case["alternatives"][0]
    buy.update(symbol=FUND)
    after = save(client, case)["result"]["alternatives"][1]
    assert after["exposures"][A] == {"direct": "800", "indirect": "600", "pct": "14"}
    details = {k: v for k, v in case["holdings"][1].items() if k.startswith("weights")}
    for override in [{"kind": "direct"}, {"kind": "fund", **details, "symbol": A},
                     {"kind": "fund", **details, "weights": [{"issuer": B, "pct": "100"}]}]:
        assert client.post(URL + "/preview", json=case | {"alternatives": [buy | override]}).status_code == 422


def test_new_funds_require_complete_unambiguous_coverage_across_alternatives(client, new_fund):
    buy = new_fund["alternatives"][0]
    for weights in [[], [{"issuer": A, "pct": "99.999999"}], [{"issuer": A, "pct": "50"}] * 2,
                    [{"issuer": FUND, "pct": "100"}], [{"issuer": A, "pct": "100"}, {"issuer": B, "pct": "0"}],
                    [{"issuer": str(i), "pct": "0.1"} for i in range(500)] + [{"issuer": A, "pct": "50"}]]:
        body = new_fund | {"alternatives": [buy | {"weights": weights}]}
        assert client.post(URL + "/preview", json=body).status_code == 422
    second = buy | {"name": "Smaller purchase", "amount": "250"}
    direct = {"kind": "direct", "symbol": FUND, "amount": "100", "name": "Other",
              "funding": None, "cost": "0", "score": "2"}
    for conflict in [direct, second | {"weights_available_at": "2025-05-02T21:00:00Z"},
                     second | {"weights": [{"issuer": B, "pct": "100"}]},
                     second | {"symbol": B, "weights": [{"issuer": A, "pct": "100"}]}]:
        body = new_fund | {"alternatives": [buy, conflict]}
        assert client.post(URL + "/preview", json=body).status_code == 422
    new_fund["alternatives"].append(second)
    _, large, small = save(client, new_fund)["result"]["alternatives"]
    assert (large["concentration_pct"], small["concentration_pct"], small["rank"]) == ("18", "15", 1)


def test_new_fund_dates_must_be_known_in_time_and_bound_to_preview(client, new_fund):
    buy = new_fund["alternatives"][0]
    for key in ["weights_session", "weights_available_at", "weights"]:
        missing = {k: v for k, v in buy.items() if k != key}
        assert client.post(URL + "/preview", json=new_fund | {"alternatives": [missing]}).status_code == 422
    for change in [{"weights_session": "2025-05-01"}, {"weights_session": "2025-05-05"},
                   {"weights_available_at": "2025-05-02T19:59:59Z"},
                   {"weights_available_at": "2025-05-02T22:00:01Z"}]:
        body = new_fund | {"alternatives": [buy | change]}
        assert client.post(URL + "/preview", json=body).status_code == 409
    new_fund["policy"]["max_weight_age_days"] = "1"
    buy.update(weights_session="2025-05-01", weights_available_at="2025-05-01T20:00:00Z")
    submission = confirm(client, new_fund)
    for change in [{"weights": [{"issuer": B, "pct": "100"}]}, {"weights_available_at": TIME}]:
        assert client.post(URL, json=submission | {"alternatives": [buy | change]}).status_code == 409


def test_a_fund_cannot_also_be_the_stressed_issuer(client, new_fund):
    new_fund["downside"]["issuer"] = FUND
    assert client.post(URL + "/preview", json=new_fund).status_code == 422


def test_funding_a_purchase_from_a_fund_removes_its_risk_and_charges_cost_once(client, case):
    case["alternatives"][0].update(funding=FUND, cost="10")
    before, after = save(client, case)["result"]["alternatives"]
    assert (before["total"], before["cash"], before["loss"], before["loss_pct"]) == (
        "10000", "8200", "660", "6.6")
    # Selling 510 leaves 490 in the fund. A now represents 1300 + 196.
    assert (after["total"], after["cash"], after["loss"]) == ("9990", "8200", "777.4")
    assert after["exposures"][B]["indirect"] == "294"
    assert after["concentration_pct"] == "14.974975"
    assert after["rank"] == 1


def test_limits_are_checked_before_ranking_even_for_no_change(client, case):
    buy = case["alternatives"][0]
    case["alternatives"] = [
        buy | {"name": "At cap", "amount": "300"},
        buy | {"name": "Just over", "amount": "300.000001"},
        buy | {"name": "Too costly", "amount": "100", "cost": "1"},
    ]
    case["policy"].update(cash_floor="7900", loss_limit_pct="8.1")
    before, at_cap, over, cheap = save(client, case)["result"]["alternatives"]
    assert at_cap["cash"] == "7900" and at_cap["rank"] == 1
    assert cheap["rank"] == 1 and before["rank"] == 3
    assert over["rank"] is None
    assert len(over["vetoes"]) == 3
    case["policy"].update(comparison="strict", cap_pct="12")
    before, at_cap, *_ = save(client, case)["result"]["alternatives"]
    assert before["rank"] is None and before["vetoes"]
    assert len(at_cap["vetoes"]) == 3


def test_unfunded_scenarios_do_not_create_short_positions_or_borrow(client, case):
    buy = case["alternatives"][0]
    case["alternatives"] = [buy | {"amount": "8200", "cost": "0.01"},
                            buy | {"name": "Sell fund", "funding": FUND, "amount": "1001"}]
    before, *excluded = save(client, case)["result"]["alternatives"]
    assert before["rank"] == 1
    for row in excluded:
        assert row["rank"] is None and "Insufficient" in row["vetoes"][0]
        assert row["exposures"] is None and row["loss"] is None


def test_rank_uses_the_selected_method_and_exact_ties(client, case):
    case["policy"].update(ranking="lowest_loss", tie="prefer_no_change")
    buy = case["alternatives"][0]
    case["alternatives"] = [buy | {"amount": "0.000001"},
                            buy | {"name": "Equal risk", "funding": FUND,
                                   "symbol": B, "kind": "direct", "amount": "1", "cost": "0"}]
    case["downside"].update(other_loss_pct="50")
    before, slightly_worse, equal = save(client, case)["result"]["alternatives"]
    assert [before["rank"], equal["rank"], slightly_worse["rank"]] == [1, 2, 3]
    assert before["loss_pct"] == slightly_worse["loss_pct"]


def test_missing_or_unconfirmed_policy_and_untyped_rules_never_authorize_fit(client, case):
    policy = case.pop("policy")
    case["name"] = "Practice private label"
    for invalid in [case, case | {"workspace": "personal", "policy": policy},
                    *(case | {"policy": policy | change} for change in [
                        {"confirmed": False}, {"confirmed": "true"}, {"cap_pct": 15.0},
                        {"cap_pct": "101"}, {"version": "  "}, {"ranking": "custom"},
                        {"code": "arbitrary"}, {"loss_limit_pct": "-1"}])]:
        response = client.post(URL + "/preview", json=invalid)
        assert response.status_code == 422
        assert case["name"] not in response.text


def test_ambiguous_or_incomplete_exposure_is_not_ranked(client, case):
    direct, fund = case["holdings"]
    for positions in [
        [direct, direct], [direct | {"amount": "0"}], [direct, fund | {"weights": []}],
        [direct, fund | {"weights": [{"issuer": A, "pct": "99.999999"}]}],
        [direct, fund | {"weights": [{"issuer": A, "pct": "101"}]}],
        [direct, fund | {"weights": [{"issuer": A, "pct": "50"}] * 2}],
        [direct, fund | {"weights": [{"issuer": FUND, "pct": "100"}]}],
        [direct | {"weights": fund["weights"]}],
    ]:
        assert client.post(URL + "/preview", json=case | {"holdings": positions}).status_code == 422
    buy = case["alternatives"][0]
    for change in [{"funding": B}, {"funding": A}, {"amount": "0"}, {"name": "no change"}]:
        invalid = case | {"alternatives": [buy | change]}
        assert client.post(URL + "/preview", json=invalid).status_code == 422
    empty = case | {"cash": "0", "holdings": [], "alternatives": [buy | {"kind": "direct"}]}
    assert client.post(URL + "/preview", json=empty).status_code == 422


def test_preview_requires_current_holdings_prices_and_known_fund_weights(client, case):
    direct, fund = case["holdings"]
    for change in [{"holdings_session": "2025-05-01"}, {"available_at": "2025-05-02T22:00:01Z"},
                   {"decision_at": "2025-05-05T22:00:00Z"}, {"feed_id": "missing", "workspace": "personal"},
                   {"holdings": [direct, fund | {"weights_session": "2025-05-01"}]},
                   {"holdings": [direct, fund | {"weights_available_at": "2025-05-03T00:00:00Z"}]},
                   {"holdings": [direct, direct | {"symbol": "UNKNOWN"}]}]:
        assert client.post(URL + "/preview", json=case | change).status_code == 409
    case["available_at"] = "2025-05-02T21:59:59Z"
    case["holdings"] = [direct]
    early = case | {"decision_at": "2025-05-02T21:59:59Z"}
    assert client.post(URL + "/preview", json=early).status_code == 409
    case["decision_at"] = "2025-05-02T18:00:00-04:00"
    preview = client.post(URL + "/preview", json=case).json()
    assert preview["inputs"]["decision_at"] == TIME
    assert preview["prices"][A]["close"] == "100"
    assert preview["prices"][A]["available_at"] == TIME


def test_receipt_binds_preview_retry_and_archived_prices_after_restart(client, case, tmp_path):
    submission = confirm(client, case)
    changed = submission | {"cash": "8199"}
    assert client.post(URL, json=changed).status_code == 409
    study = client.post(URL, json=submission).json()
    path = "/desk/studies/" + study["study_id"]
    with desk(tmp_path) as restarted:
        assert restarted.get(path).json() == restarted.post(path + "/replay").json() == study
        assert restarted.post(URL, json=submission).json() == study
        assert restarted.post(URL, json=changed).status_code == 409
    with desk(tmp_path, tmp_path / "empty") as missing:
        assert missing.get(path).status_code == 409
        assert missing.post(path + "/replay").status_code == 409
        assert missing.post(URL, json=submission).status_code == 409


def test_revision_keeps_parent_and_rejects_an_invented_link(client, case):
    parent = save(client, case)
    case["parent_id"] = parent["study_id"]
    case["alternatives"][0]["amount"] = "300"
    child = save(client, case)
    assert child["parent_id"] == parent["study_id"]
    assert child["parent_digest"] == parent["snapshot_digest"]
    assert child["result"]["alternatives"][1]["rank"] == 1
    assert client.get("/desk/studies/" + parent["study_id"]).json() == parent
    assert client.post(URL + "/preview", json=case | {"parent_id": str(uuid4())}).status_code == 409


def test_personal_workspace_requires_confirmation_and_identifies_the_exact_rule_and_source(client, case, tmp_path):
    source = Path(__file__).parents[1] / "fixtures/market"
    review = json.loads((source / "manifest.json").read_bytes())
    review["feed_id"] = "practice-import"
    data = (source / "bars.json").read_bytes().replace(b"example-eod", b"practice-import")
    review["source"]["sha256"] = review["bars"]["sha256"] = sha256(data).hexdigest()
    (tmp_path / "bars.json").write_bytes(data)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(review))
    market.import_feed(manifest, tmp_path)
    case.update(workspace="personal", feed_id="practice-import")
    case["policy"]["confirmed"] = False
    assert client.post(URL + "/preview", json=case).status_code == 422
    case["policy"]["confirmed"] = True
    result = save(client, case)["result"]
    assert result["provider"] == "Example Exchange"
    assert result["source_sha256"] == sha256(data).hexdigest()
    assert result["inputs"]["policy"] == case["policy"]
    case["policy"]["cash_floor"] = "1000"
    assert save(client, case)["result"]["policy_digest"] != result["policy_digest"]
