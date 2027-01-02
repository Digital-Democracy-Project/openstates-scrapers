"""OPEN-659: North Carolina's "2027-2028 Session" is listed by the legislature (2027-01-01) and declared here.

Before, the session list the site serves named a session `legislative_sessions` did not, and core's
`check_session_list` failed every run. The 2027 row becomes the active session on its start date, 2027-01-13
(ncleg.gov/LegislativeCalendar: "Wednesday, January 13, 2027 ... Session Convenes"); until then 2025 and its
extra session stay active, because no 2027 bill is pre-filed. Its end date, 2028-12-31, is a labelled
placeholder (the legislature publishes none).
"""
import datetime
import importlib
import os
import re
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import nc  # noqa: E402
import utils  # noqa: E402

RealDate = datetime.date
START = "2027-01-13"
LIVE_LIST = os.path.join(
    os.path.dirname(__file__), "fixtures", "nc_open659", "sessionselectlist.html"
)


def _clock(day):
    class FakeDate(RealDate):
        @classmethod
        def today(cls):
            return cls.fromisoformat(day)

    return types.SimpleNamespace(date=FakeDate)


def _active_on(monkeypatch, day):
    monkeypatch.setattr(utils, "datetime", _clock(day))
    module = importlib.reload(nc)
    return {
        s["identifier"]
        for s in module.NorthCarolina.legislative_sessions
        if s.get("active")
    }


@pytest.fixture(autouse=True)
def _real_clock_back(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(nc)


@pytest.mark.parametrize("day", ["2027-01-01", "2027-01-12"])
def test_before_the_start_2025_and_its_extra_session_stay_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2025", "2025E1"}


@pytest.mark.parametrize("day", [START, "2027-03-01", "2028-06-01"])
def test_from_the_start_2027_is_active_and_2025_is_off(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2027", "2025E1"}


def test_the_2027_row_is_a_regular_session_named_as_the_site_lists_it():
    row = next(
        s for s in nc.NorthCarolina.legislative_sessions if s["identifier"] == "2027"
    )
    assert row["_scraped_name"] == "2027-2028 Session"
    assert row["name"] == "2027-2028 Session"
    assert row["classification"] == "primary"
    assert row["start_date"] == START
    assert row["end_date"] == "2028-12-31"


def test_the_2025_rows_keep_their_dates(monkeypatch):
    rows = {s["identifier"]: s for s in nc.NorthCarolina.legislative_sessions}
    assert (rows["2025"]["start_date"], rows["2025"]["end_date"]) == (
        "2025-01-11",
        "2026-12-18",
    )
    assert (rows["2025E1"]["start_date"], rows["2025E1"]["end_date"]) == (
        "2026-10-07",
        "2026-10-07",
    )


def test_every_session_the_site_lists_is_declared():
    """core's check_session_list: each name the site lists must be declared or ignored (the list read 2027-01-01)."""
    html = open(LIVE_LIST).read()
    listed = re.findall(r"<option[^>]*>([^<]+)</option>", html)
    assert "2027-2028 Session" in listed and len(listed) == 47
    declared = set(nc.NorthCarolina.ignored_scraped_sessions)
    for s in nc.NorthCarolina.legislative_sessions:
        declared.add(s.get("_scraped_name", s["identifier"]))
    assert set(listed) - declared == set()
