"""OPEN-1274: the 120th Congress (convenes 2027-01-03) is declared, gated on its start date, and known to the events scraper.

The dates (2027-01-03 to 2029-01-03) follow the Jan 3 to Jan 3 convention every Congress in the list holds; no page was read.
No request leaves these tests.
"""
import datetime
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.cli.update import check_session_list  # noqa: E402

usa = importlib.import_module("usa")
usa_events = importlib.import_module("usa.events")


def by_id():
    return {s["identifier"]: s for s in usa.UnitedStates.legislative_sessions}


def test_the_120th_entry_has_the_119ths_shape_and_the_jan_3_to_jan_3_dates():
    new, old = by_id()["120"], by_id()["119"]
    assert new["name"] == "120th Congress"
    assert new["classification"] == old["classification"] == "primary"
    assert (new["start_date"], new["end_date"]) == ("2027-01-03", "2029-01-03")
    # the 119th ends the day the 120th starts, as each earlier pair does
    assert old["end_date"] == new["start_date"]
    assert set(new) == set(old)


def test_the_fixed_session_list_names_the_120th_and_the_check_accepts_it():
    assert usa.UnitedStates().get_session_list()[-2:] == ["119", "120"]
    assert check_session_list(usa.UnitedStates()) in ({"119"}, {"120"})


@pytest.mark.parametrize(
    "today,active",
    [
        (datetime.date(2026, 12, 16), {"119"}),
        (datetime.date(2027, 1, 2), {"119"}),
        (datetime.date(2027, 1, 3), {"120"}),
        (datetime.date(2027, 1, 4), {"120"}),
        (datetime.date(2028, 6, 1), {"120"}),
    ],
)
def test_the_120th_goes_active_on_its_start_date_and_the_119th_stops_that_day(
    monkeypatch, today, active
):
    class FakeDate(datetime.date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(datetime, "date", FakeDate)
    try:
        importlib.reload(usa)
        got = {
            s["identifier"]
            for s in usa.UnitedStates.legislative_sessions
            if s.get("active")
        }
        # exactly one Congress is active on every day, so check_session_list never meets "no active sessions"
        assert check_session_list(usa.UnitedStates()) == active
    finally:
        monkeypatch.undo()
        importlib.reload(usa)
    assert got == active


@pytest.mark.parametrize(
    "day,number",
    [
        (datetime.date(2025, 1, 2), None),
        (datetime.date(2025, 1, 3), 119),
        (datetime.date(2025, 1, 4), 119),
        (datetime.date(2026, 12, 31), 119),
        (datetime.date(2027, 1, 3), 120),
        (datetime.date(2027, 6, 1), 120),
        (datetime.date(2029, 1, 2), 120),
        (datetime.date(2029, 1, 3), None),
        (datetime.date(2024, 6, 1), None),
    ],
)
def test_a_senate_hearing_date_maps_to_its_congress(day, number):
    assert usa_events.congress_number_for(day) == number
