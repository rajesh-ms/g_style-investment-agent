from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from research.margins import compare, load_sources


DECISION = datetime.fromisoformat("2026-02-02T00:00:00Z")
DOCUMENTS = load_sources(Path(__file__).parents[1] / "fixtures/example-01.json")


def test_margin_change():
    result = compare(DOCUMENTS, DECISION)
    assert result.reason is None
    assert (result.fy1_pct, result.fy2_pct, result.delta_pp) == (
        Decimal("18.0"), Decimal("20.0"), Decimal("2.0")
    )
    assert len(result.inputs) == 4


@pytest.mark.parametrize(("when", "reason"), [
    ("2026-02-01T14:59:59Z", "missing_period"),
    ("2026-02-01T15:00:00Z", None),
    ("2026-02-01T10:00:00-05:00", None),
])
def test_cutoff(when, reason):
    result = compare(DOCUMENTS, datetime.fromisoformat(when))
    assert result.reason == reason
    if reason:
        assert not result.inputs
        assert result.fy1_pct is result.fy2_pct is result.delta_pp is None
    else:
        assert result.delta_pp == Decimal("2.0")


def test_naive_times_rejected():
    with pytest.raises(ValueError):
        compare(DOCUMENTS, DECISION.replace(tzinfo=None))
    with pytest.raises(ValueError):
        compare((replace(DOCUMENTS[0], available_at=datetime(2025, 1, 1)),), DECISION)


def test_undefined_margin():
    first, second = DOCUMENTS
    zero = compare((first, replace(second, revenue=Decimal(0))), DECISION)
    assert zero.reason == "zero_revenue"
    assert zero.delta_pp is None
    revision = replace(second, source_id="revision", operating_income=Decimal("30"))
    conflict = compare((*DOCUMENTS, revision), DECISION)
    assert conflict.reason == "conflicting_facts"
    assert conflict.delta_pp is None
    future = replace(revision, available_at=datetime.fromisoformat("2026-05-01T00:00:00Z"))
    assert compare((*DOCUMENTS, future), DECISION) == compare(DOCUMENTS, DECISION)


@pytest.mark.parametrize(("before", "after", "expected"), [
    ("18.04", "18.06", "0.0"),
    ("18.06", "18.04", "0.0"),
    ("18.05", "18.00", "-0.1"),
    ("18.00", "18.05", "0.1"),
])
def test_round_delta_last(before, after, expected):
    first, second = DOCUMENTS
    result = compare((
        replace(first, operating_income=Decimal(before)),
        replace(second, revenue=Decimal("100"), operating_income=Decimal(after)),
    ), DECISION)
    assert str(result.delta_pp) == expected
