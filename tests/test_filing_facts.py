from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from research.filings.facts import InvalidEvidence, read_annual, verify_fact


def test_annual_facts_use_consolidated_context(imported):
    archive = imported()
    second = archive.load("example-02").filings[1]
    facts = read_annual(archive, second)
    assert facts.revenue.amount_usd == Decimal("125000000")
    assert facts.operating_income.amount_usd == Decimal("15000000")
    assert facts.revenue.period_end == date(2024, 12, 31)
    assert facts.revenue.accession == second.accession
    assert facts.revenue.context == "annual"
    assert facts.revenue.unit == "USD"
    verify_fact(archive, facts.revenue)


@pytest.fixture
def repeated_revenue(revise):
    revise("second.htm", "<html>", (
        '<html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" '
        'xmlns:g="http://fasb.org/us-gaap/2024">'
    ))
    revise("second.htm", "<td>125</td>", (
        '<td><ix:nonFraction id="statement" name="g:Revenues" contextRef="annual" '
        'unitRef="dollars" decimals="-6" scale="6">125</ix:nonFraction></td>'
    ))
    revise("second.xml", '<g:Revenues contextRef="annual"', (
        '<g:Revenues id="note" contextRef="annual" unitRef="dollars" decimals="-6">'
        '125000000</g:Revenues><g:Revenues id="statement" contextRef="annual"'
    ))


def test_repeated_revenue_must_cite_the_reviewed_inline_cell(imported, repeated_revenue):
    store = imported()
    filing = store.load("example-02").filings[1]
    fact = read_annual(store, filing).revenue
    assert fact.amount_usd == 125000000
    assert fact.locator == f"{filing.accession}#Revenues@annual:statement"
    with pytest.raises(InvalidEvidence):
        verify_fact(store, replace(fact, locator=f"{filing.accession}#Revenues@annual:note"))


def test_inline_namespace_is_independent_of_prefix(imported, repeated_revenue, revise):
    revise("second.htm", "xmlns:ix=", "xmlns:alternative=")
    revise("second.htm", "ix:nonFraction", "alternative:nonFraction")
    store = imported()
    filing = store.load("example-02").filings[1]
    assert read_annual(store, filing).revenue.locator.endswith("@annual:statement")


def test_identical_disclosures_can_differ_in_decimal_spelling(imported, repeated_revenue, revise):
    revise("second.xml", "125000000</g:Revenues><", "125000000.00</g:Revenues><")
    store = imported()
    fact = read_annual(store, store.load("example-02").filings[1]).revenue
    assert str(fact.amount_usd) == "125000000"


@pytest.mark.parametrize(("file", "old", "new"), [
    ("second.xml", 'id="note"', 'id="statement"'),
    ("second.xml", 'id="note"', ''),
    ("second.xml", 'id="note"', 'id="note" precision="3"'),
    ("second.xml", '125000000</g:Revenues><', '124000000</g:Revenues><'),
    ("second.htm", 'id="statement"', 'id="unknown"'),
    ("second.htm", 'name="g:Revenues"', 'name="g:OperatingIncomeLoss"'),
    ("second.htm", 'contextRef="annual"', 'contextRef="prior"'),
    ("second.htm", 'unitRef="dollars"', 'unitRef="shares"'),
    ("second.htm", 'scale="6"', 'scale="3"'),
    ("second.htm", 'scale="6"', 'scale="6" sign="-"'),
    ("second.htm", 'scale="6"', 'scale="6" precision="1"'),
    ("second.htm", 'scale="6"', 'scale="6" format="ixt:num-comma-decimal"'),
    ("second.htm", 'us-gaap/2024', 'us-gaap/2023'),
    ("second.htm", '</table>', '</table><span id="statement"></span>'),
])
def test_ambiguous_repeated_disclosure_is_rejected(imported, repeated_revenue, revise, file, old, new):
    revise(file, old, new)
    with pytest.raises(InvalidEvidence):
        imported()


def test_annual_note_cannot_validate_a_segment_statement(imported, repeated_revenue, revise):
    revise("second.xml", 'id="statement" contextRef="annual"', 'id="statement" contextRef="segment"')
    revise("second.htm", 'contextRef="annual"', 'contextRef="segment"')
    with pytest.raises(InvalidEvidence):
        imported()


def test_precision_cannot_substitute_for_reviewed_decimals(imported, repeated_revenue, revise):
    revise("second.htm", 'decimals="-6"', 'precision="1"')
    revise("second.xml", 'decimals="-6"', 'precision="3"')
    with pytest.raises(InvalidEvidence):
        imported()


def test_year_heading_spans_currency_and_amount_cells(imported, revise, amend_manifest):
    revise("second.htm", "<th>2024</th>", '<th colspan="2">2024</th>')
    revise("second.htm", "<td>125</td>", "<td>$</td><td>125</td>")
    revise("second.htm", "<td>15</td>", "<td></td><td>15</td>")
    amend_manifest(lambda data: data["filings"][1]["statement"].update(column=3))
    store = imported()
    facts = read_annual(store, store.load("example-02").filings[1])
    assert (facts.revenue.amount_usd, facts.operating_income.amount_usd) == (125000000, 15000000)


@pytest.mark.parametrize("label", ["EUR", "(", "-"])
def test_merged_year_cannot_hide_a_currency_or_loss(imported, revise, amend_manifest, label):
    revise("second.htm", "<th>2024</th>", '<th colspan="3">2024</th>')
    revise("second.htm", "<td>125</td>", "<td>$</td><td>125</td><td></td>")
    end = ")" if label == "(" else ""
    revise("second.htm", "<td>15</td>", f"<td>{label}</td><td>15</td><td>{end}</td>")
    amend_manifest(lambda data: data["filings"][1]["statement"].update(column=3))
    with pytest.raises(InvalidEvidence):
        imported()


def test_earlier_span_cannot_shift_an_amount_into_the_reviewed_year(imported, revise):
    revise("second.htm", "<td>Total revenues", '<td colspan="2">Total revenues')
    with pytest.raises(InvalidEvidence):
        imported()


def test_quarterly_taxonomy_version_still_identifies_an_annual_report(imported, revise):
    revise("second.xml", "sec.gov/dei/2024", "sec.gov/dei/2024q4")
    store = imported()
    filing = store.load("example-02").filings[1]
    assert read_annual(store, filing).revenue.period_end == date(2024, 12, 31)


@pytest.mark.parametrize("reuse", [True, False])
def test_later_comparative_cannot_supply_the_first_original(
    manifest, imported, revise, amend_manifest, reuse
):
    revise("second.xml", "</xbrl>", (
        '<g:OperatingIncomeLoss contextRef="prior" unitRef="dollars">'
        '10000000</g:OperatingIncomeLoss></xbrl>'
    ))
    later = (manifest.parent / "second.xml").read_text()
    if not reuse:
        later = later.replace("</xbrl>", "<!-- different bytes --></xbrl>")
    revise("first.xml", (manifest.parent / "first.xml").read_text(), later)

    def match_taxonomy(data):
        first, second, _ = data["filings"]
        for field in ("revenue", "operating_income"):
            first["statement"][field]["concept"] = second["statement"][field]["concept"]

    amend_manifest(match_taxonomy)
    with pytest.raises(InvalidEvidence):
        imported()


@pytest.mark.parametrize(("filename", "before", "after"), [
    ("second.xml", "9999999902", "9999999901"),
    ("second.xml", 'contextRef="annual"', 'contextRef="segment"'),
    ("second.xml", 'contextRef="annual"', 'contextRef="prior"'),
    ("second.xml", "2024-01-01", "2024-10-01"),
    ("second.xml", "</identifier></entity>", '</identifier><identifier scheme="http://www.sec.gov/CIK">1</identifier></entity>'),
    ("second.xml", "</endDate>", "</endDate><instant>2024-12-31</instant>"),
    ("second.xml", "</endDate>", "</endDate><endDate>2024-03-31</endDate>"),
    ("second.xml", "</period>", "</period><period><instant>2024-01-01</instant></period>"),
    ("second.xml", "OperatingIncomeLoss", "NetIncomeLoss"),
    ("second.xml", "</xbrl>", '<g:Revenues contextRef="annual" unitRef="dollars">1</g:Revenues></xbrl>'),
    ("second.xml", "</xbrl>", '<g:Revenues contextRef=" annual " unitRef="dollars">1</g:Revenues></xbrl>'),
    ("second.xml", 'id="prior"', 'id=" annual "'),
    ("second.xml", "iso:USD", "iso:EUR"),
    ("second.xml", "iso:USD", "iso:USD<!--comment-->X"),
    ("second.xml", "9999999902</identifier>", "9999999902<!--comment-->1</identifier>"),
    ("second.xml", "2024-01-01</startDate>", "2024-01-01<!--comment-->X</startDate>"),
    ("second.xml", "125000000", "NaN"),
    ("second.xml", "125000000", "125"),
    ("second.xml", "http://fasb.org/us-gaap/2024", "urn:unrelated"),
    ("second.xml", "<xbrl ", "<!DOCTYPE xbrl><xbrl "),
    ("second.htm", ">125<", ">124<"),
    ("second.htm", ">125<", ">1$25<"),
    ("second.htm", ">125<", ">$$125<"),
    ("second.htm", ">2024<", ">2025<"),
    ("second.htm", "Total revenues", "Sales of one division"),
])
def test_invalid_fact_is_not_publishable(imported, revise, filename, before, after):
    revise(filename, before, after)
    with pytest.raises(InvalidEvidence):
        imported()


def test_wrong_statement_scale(imported, amend_manifest):
    amend_manifest(lambda data: data["filings"][1]["statement"].update(scale=1000))
    with pytest.raises(InvalidEvidence):
        imported()


def test_statement_loss_and_separators(imported, amend_manifest, revise):
    revise("second.htm", ">125<", "> $ 125 <")
    revise("second.htm", ">15<", "> ($1,015) <")
    revise("second.xml", ">15000000<", ">-1015000000<")
    amend_manifest(lambda data: data["filings"][1]["statement"]["operating_income"].update(usd="-1015000000"))
    store = imported()
    assert read_annual(store, store.load("example-02").filings[1]).operating_income.amount_usd == -1015000000


def test_locator_must_resolve_original_value(imported):
    store = imported()
    facts = read_annual(store, store.load("example-02").filings[1])
    for change in ({"locator": facts.operating_income.locator}, {"amount_usd": Decimal("5")}):
        with pytest.raises(InvalidEvidence):
            verify_fact(store, replace(facts.revenue, **change))


def test_independent_verification_rejects_cross_report_pair(imported):
    store = imported()
    first, second, _ = store.load("example-02").filings
    current = read_annual(store, second)
    earlier = read_annual(store, first)
    verify_fact(store, current.revenue, current.operating_income)
    with pytest.raises(InvalidEvidence):
        verify_fact(store, current.revenue, earlier.operating_income)
