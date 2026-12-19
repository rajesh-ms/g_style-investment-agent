from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from research.margins import compare, load_sources
from research.verification import verify


SOURCES = load_sources(Path(__file__).parents[1] / "fixtures/example-01.json")
FIRST, SECOND = SOURCES
DECISION = datetime.fromisoformat("2026-02-02T00:00:00Z")
COMPARISON = compare(SOURCES, DECISION)


def test_publication():
    answer = verify(COMPARISON, SOURCES)
    assert answer.status == "verified"
    assert answer.metrics == {"fy1_pct": "18.0", "fy2_pct": "20.0", "delta_pp": "2.0"}
    assert "No cause established from these figures." in answer.summary
    assert set(answer.citations) == {
        "sample:FY1#/revenue", "sample:FY1#/operating_income",
        "sample:FY2#/revenue", "sample:FY2#/operating_income",
    }


def test_abstention_has_no_partial_answer():
    answer = verify(compare((FIRST,), DECISION), (FIRST,))
    assert (answer.status, answer.reason) == ("abstained", "missing_period")
    assert answer.metrics is None and not answer.citations


@pytest.mark.parametrize("altered_sources", [
    (FIRST,),
    (FIRST, SECOND, SECOND),
    (replace(FIRST, period="FY2"), replace(SECOND, period="FY1")),
    (FIRST, replace(SECOND, unit="USD")),
    (FIRST, replace(SECOND, issuer="EXAMPLE-02")),
    (FIRST, replace(SECOND, available_at=DECISION)),
    (FIRST, replace(SECOND, operating_income=Decimal("26"))),
])
def test_incorrect_evidence(altered_sources):
    answer = verify(COMPARISON, altered_sources)
    assert (answer.status, answer.reason) == ("blocked", "invalid_evidence")
    assert answer.metrics is None and not answer.citations
    assert "20.0" not in answer.summary


@pytest.mark.parametrize("comparison", [
    replace(COMPARISON, inputs=COMPARISON.inputs[:-1]),
    replace(COMPARISON, inputs=COMPARISON.inputs[:-1] + (COMPARISON.inputs[0],)),
    replace(COMPARISON, inputs=(
        replace(COMPARISON.inputs[0], field="operating_income"), *COMPARISON.inputs[1:]
    )),
    replace(COMPARISON, delta_pp=Decimal("3.0")),
    replace(COMPARISON, fy2_pct=Decimal("25.0")),
])
def test_draft_cannot_substitute_inputs_or_numbers(comparison):
    answer = verify(comparison, SOURCES)
    assert answer.status == "blocked"
    assert not answer.citations and answer.metrics is None


def test_wrong_units_in_both_draft_and_document_still_block():
    wrong = (FIRST, replace(SECOND, unit="EUR_millions"))
    assert verify(compare(wrong, DECISION), wrong).status == "blocked"


@pytest.mark.parametrize("change", [{"unit": "USD"}, {"issuer": "EXAMPLE-02"}])
def test_conflicting_metadata_cannot_hide_behind_matching_amounts(change):
    other = replace(SECOND, source_id="z:revision", **change)
    documents = (*SOURCES, other)
    assert compare(documents, DECISION).reason == "conflicting_facts"
    # A draft that silently dropped the contradictory report is also unsafe.
    assert verify(COMPARISON, documents).status == "blocked"
