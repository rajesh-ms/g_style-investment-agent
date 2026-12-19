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
    ("second.xml", "iso:USD", "iso:EUR"),
    ("second.xml", "125000000", "NaN"),
    ("second.xml", "125000000", "125"),
    ("second.xml", "http://fasb.org/us-gaap/2024", "urn:unrelated"),
    ("second.xml", "<xbrl ", "<!DOCTYPE xbrl><xbrl "),
    ("second.htm", ">125<", ">124<"),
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
    revise("second.htm", ">15<", "> (1,015) <")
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
