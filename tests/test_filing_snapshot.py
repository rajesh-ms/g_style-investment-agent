from datetime import datetime
from decimal import Decimal

import pytest

from research.filings import FilingArchive, import_set
from research.filings.evaluation import evaluate_filing
from research.filings.snapshot import select_snapshot


def snapshot(store, when):
    return select_snapshot(store, "example-02", datetime.fromisoformat(when))


@pytest.mark.parametrize(("when", "count", "status", "delta"), [
    ("2024-02-16T04:59:59Z", 0, "abstained", None),
    ("2025-02-15T04:59:59Z", 1, "abstained", None),
    ("2025-02-15T04:59:59.999999Z", 1, "abstained", None),
    ("2025-02-15T05:00:00Z", 2, "verified", "2.0"),
    ("2025-02-15T00:00:00-05:00", 2, "verified", "2.0"),
])
def test_filing_cutoff(imported, when, count, status, delta):
    store = imported()
    selected = snapshot(store, when)
    assert len(selected.filings) == count
    result = evaluate_filing(store, selected)
    assert result.answer.status == status
    if delta:
        assert result.answer.metrics == {"fy1_pct": "10.0", "fy2_pct": "12.0", "delta_pp": delta}
        assert len(set(result.answer.citations)) == len(result.inputs) == 4
        assert "No cause established" in result.answer.summary
        assert selected == snapshot(store, "2025-02-15T05:00:00Z")
    else:
        assert result.answer.metrics is None and not result.inputs


def test_future_amendment_cannot_change_earlier_run(imported, revise, manifest, tmp_path):
    a = imported()
    revise("amendment.htm", "annual report amendment", "amended annual report")
    b = FilingArchive(tmp_path / "alternative")
    import_set(manifest, b.root)
    assert snapshot(a, "2025-03-01T12:00:00Z") == snapshot(b, "2025-03-01T12:00:00Z")
    assert snapshot(a, "2025-06-01T12:00:00Z") != snapshot(b, "2025-06-01T12:00:00Z")


def test_zero_revenue_abstains(imported, revise, amend_manifest):
    revise("second.xml", ">125000000<", ">0<")
    revise("second.htm", ">125<", ">0<")
    amend_manifest(lambda data: data["filings"][1]["statement"]["revenue"].update(usd="0"))
    store = imported()
    result = evaluate_filing(store, snapshot(store, "2025-02-16T00:00:00Z"))
    assert result.answer.status == "abstained"
    assert result.answer.metrics is None and not result.inputs


def test_inconsistent_snapshot_mapping_blocks(imported):
    store = imported()
    saved = snapshot(store, "2025-02-16T00:00:00Z")
    first, second = saved.filings
    wrong_cell = second.statement.revenue.model_copy(update={"usd": "126000000"})
    wrong_statement = second.statement.model_copy(update={"revenue": wrong_cell})
    bad = second.model_copy(update={"statement": wrong_statement})
    result = evaluate_filing(store, saved.model_copy(update={"filings": (first, bad)}))
    assert result.answer.status == "blocked"
    assert result.answer.metrics is None and not result.inputs


def test_change_precedes_rounding(imported, revise, amend_manifest):
    for i, name, old, new in [(0, "first", "10", "10.04"), (1, "second", "15", "12.575")]:
        raw = str(int(Decimal(new) * 1000000))
        revise(name + ".xml", f">{old}000000<", f">{raw}<")
        revise(name + ".htm", f">{old}<", f">{new}<")
        amend_manifest(lambda data: data["filings"][i]["statement"]["operating_income"].update(usd=raw))
    store = imported()
    result = evaluate_filing(store, snapshot(store, "2025-02-16T00:00:00Z"))
    assert result.answer.metrics == {"fy1_pct": "10.0", "fy2_pct": "10.1", "delta_pp": "0.0"}


@pytest.mark.parametrize("scope", ["non_financial", "withdrawal", "restatement", "uncertain"])
def test_amendment_boundary(imported, amend_manifest, scope):
    amend_manifest(lambda data: data["filings"][2].update(scope=scope))
    store = imported()
    before = evaluate_filing(store, snapshot(store, "2025-05-03T04:59:59Z"))
    after = evaluate_filing(store, snapshot(store, "2025-05-03T05:00:00Z"))
    assert before.filing["events"] == []
    assert before.answer.status == "verified"
    assert len(before.filing["documents"]) == 2 and len(after.filing["documents"]) == 3
    event, = after.filing["events"]
    assert event["scope"] == scope
    assert event["locator"].startswith("9999999902-25-000002#")
    if scope == "non_financial":
        assert after.answer == before.answer
        assert after.inputs == before.inputs
    else:
        assert after.answer.status == "blocked"
        assert not after.answer.metrics and not after.inputs


def test_amendment_requires_reviewed_note(imported):
    store = imported()
    saved = snapshot(store, "2025-05-03T05:00:00Z")
    first, second, event = saved.filings
    bad = event.model_copy(update={"note": "An unsupported passage."})
    result = evaluate_filing(store, saved.model_copy(update={"filings": (first, second, bad)}))
    assert result.answer.status == "blocked"
    assert not result.inputs and not result.filing["events"]
