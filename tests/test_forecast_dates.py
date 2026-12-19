import pytest

from research.market_calendar import close, day


def test_calendar():
    from research.forecast.dates import window
    assert window("2026-12-18") == {
        "cutoff": "2026-12-18T22:00:00Z", "next_open": "2026-12-21T14:30:00Z",
        "end": "2027-03-31", "deadline": "2027-04-02T22:00:00Z"}
    assert window("2026-06-18")["next_open"] == "2026-06-22T13:30:00Z"
    assert window("2027-06-17")["end"] == "2027-09-30"
    assert close(day("2027-11-26")).hour == 18
    assert close(day("2027-12-24")) is None
    for bad in ["2027-06-18", "2026-12-17", "2027-12-17", "2025-02-18"]:
        with pytest.raises(ValueError):
            window(bad)
