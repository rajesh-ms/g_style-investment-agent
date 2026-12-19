"""Opt-in offline reconciliation. Never expose issuer data in test output."""

import json
import os
from collections import Counter
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from research.api import create_app
from research.filings import import_set


def reconcile(folder: Path, temporary: Path) -> Counter:
    expected = json.loads((folder / "expected.json").read_text("utf-8"))
    archive = temporary / "archive"
    set_id = import_set(folder / "manifest.json", archive)
    assert set_id == expected["set_id"]
    app = create_app(temporary / "check.sqlite3", temporary / "no-synthetic-file",
                     archive_root=archive, filing_set_id=set_id)
    counts = Counter()
    assert len(expected["cases"]) == 4
    # Check both sides of each boundary independently of the application's policy code.
    reports = json.loads((folder / "manifest.json").read_text("utf-8"))["filings"]
    boundaries = [
        datetime.fromisoformat(report["filed"]).replace(hour=5, tzinfo=UTC) + timedelta(days=1)
        for report in reports[1:]
    ]
    assert [datetime.fromisoformat(case["at"]) for case in expected["cases"]] == [
        instant for boundary in boundaries for instant in (boundary - timedelta(seconds=1), boundary)
    ]
    assert [case["scopes"] for case in expected["cases"]] == [[], [], [], ["non_financial"]]
    original_inputs = None
    with TestClient(app) as client:
        for case in expected["cases"]:
            response = client.post("/runs", json={
                "intent": "margin_change", "decision_at": case["at"], "filing_set_id": set_id,
            })
            assert response.status_code == 201
            saved = response.json()
            url = "/runs/" + saved["run_id"]
            assert client.get(url).json() == saved
            replay = client.post(url + "/replay").json()
            assert replay["replay_status"] == "matched"
            assert replay["answer"] == saved["answer"]
            assert replay["filing"] == saved["filing"]
            filing = saved["filing"]
            assert filing["periods"] == expected["periods"]
            assert [d["accession"] for d in filing["documents"]] == case["accessions"]
            assert [event["scope"] for event in filing["events"]] == case["scopes"]
            for event in filing["events"]:
                assert event["original"] == expected["originals"][1]
                assert event["locator"] == expected["amendment"] + "#explanatory-note"
            answer = replay["answer"]
            assert answer["status"] == case["status"]
            counts[answer["status"]] += 1
            if case["status"] != "verified":
                assert not replay["inputs"] and answer["metrics"] is None
                continue
            inputs = replay["inputs"]
            if original_inputs is None:
                original_inputs = inputs
            assert inputs == original_inputs
            assert [item["locator"] for item in inputs] == answer["citations"]
            assert [item["value"] for item in inputs] == expected["amounts_usd"]
            assert len(inputs) == 4
            for i, item in enumerate(inputs):
                assert item["accession"] == expected["originals"][i // 2]
                assert item["period_end"] == expected["periods"][i // 2]
                assert item["unit"] == "USD" and item["cik"] == expected["cik"]
                assert item["field"] == ("revenue", "operating_income")[i % 2]
                assert item["locator"].startswith(item["accession"] + "#")
            rev1, inc1, rev2, inc2 = (Fraction(item["value"]) for item in inputs)
            first, second = 100 * inc1 / rev1, 100 * inc2 / rev2
            assert [first, second, second - first] == [Fraction(x) for x in expected["exact"]]
            assert answer["metrics"] == expected["metrics"]
    return counts


def test_private_filings(tmp_path):
    if "RESEARCH_ACCEPTANCE_DIR" not in os.environ:
        pytest.skip("No private reference set configured")
    try:
        directory = Path(os.environ["RESEARCH_ACCEPTANCE_DIR"])
        assert directory.is_absolute()
        counts = reconcile(directory, tmp_path)
        assert counts == {"verified": 3, "abstained": 1}
    except Exception:
        # Leave the exception context before reporting; it may contain private data.
        counts = None
    if counts is None:
        pytest.fail("Private reconciliation failed; check the local archive and worksheet.", pytrace=False)
    print("Historical cases: 3 verified, 1 abstained, 0 blocked")
