from datetime import date

import pytest

from research.market_calendar import close, day, sessions


def test_calendar():
    from research.forecast.dates import window
    assert window("2026-12-18") == {
        "cutoff": "2026-12-18T22:00:00Z", "next_open": "2026-12-21T14:30:00Z",
        "end": "2027-03-31", "deadline": "2027-04-02T22:00:00Z"}
    assert window("2026-06-18")["next_open"] == "2026-06-22T13:30:00Z"
    assert window("2027-06-17")["end"] == "2027-09-30"
    assert close(day("2027-11-26")).hour == 18
    assert close(day("2027-12-24")) is None
    for bad in ["2027-06-18", "2026-12-17", "2028-12-18", "2025-02-18"]:
        with pytest.raises(ValueError):
            window(bad)


def test_year_end_forecast_has_two_settlement_sessions_after_new_year():
    from research.forecast.dates import window

    assert window("2027-09-17")["deadline"] == "2028-01-04T22:00:00Z"
    assert window("2027-12-17")["end"] == "2028-03-31"
    assert close(day("2028-04-14")) is None
    assert close(day("2028-07-03")).hour == 17
    assert close(day("2028-11-24")).hour == 18


def test_calendar_reaches_back_to_2000_through_exceptional_closures():
    from research.forecast.dates import window

    counts = [len(sessions(date(y, 1, 1), date(y, 12, 31))) for y in range(2000, 2013)]
    assert counts == [252, 248, 252, 252, 252, 252, 251, 251, 253, 252, 252, 252, 250]
    assert window("2000-03-17")["end"] == "2000-06-30"
    assert window("2001-12-18")["end"] == "2002-03-28"  # Good Friday was March 29.
    for closed in ("2001-09-11", "2001-09-14", "2004-06-11", "2007-01-02", "2012-10-29", "2012-10-30"):
        assert close(day(closed)) is None
    assert close(day("2001-09-17")).hour == 20
    assert close(day("2002-07-05")).hour == 17
    assert close(day("2003-12-26")).hour == 18
    with pytest.raises(ValueError):
        day("1999-12-31")
