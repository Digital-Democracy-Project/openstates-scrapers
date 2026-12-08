"""OPEN-1386: New York's session check accepts "2027" once the NY Senate API lists it.

get_session_list() asks the API for every odd year up to the current year (the next one in an even
year) and lists a year when the API returns one bill for it. NY pre-files bills for the new
two-year session, so "2027" can be listed before the session starts, and a listed name missing
from legislative_sessions makes check_session_list() raise (Indiana OPEN-1141, South Carolina
OPEN-1009). The API here is a fake: no request is made and no key is read (a dummy key is set).

2027-01-06 is the legislature's own rule: New York Constitution Article XIII section 4 (nysenate.gov
/legislation/laws/CNS/A13S4), "the legislature shall, every year, assemble on the first Wednesday
after the first Monday in January".
"""
import datetime
import importlib
import os
import sys
from datetime import date

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ny  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402
from openstates.exceptions import CommandError  # noqa: E402


class _FakeResponse:
    def __init__(self, items):
        self.status_code = 200
        self._items = items

    def json(self):
        return {"result": {"items": self._items}}


@pytest.fixture
def fake_api(monkeypatch):
    """The API answers one bill for every session year from 2009 to 2027 and none before."""
    monkeypatch.setenv("NEW_YORK_API_KEY", "fake-key-for-tests")

    def get(url, **kw):
        year = int(url.split("/bills/")[1].split("?")[0])
        return _FakeResponse([{"basePrintNo": "S1"}] if year >= 2009 else [])

    monkeypatch.setattr(requests, "get", get)


def _clock(monkeypatch, today):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return today

    class FakeDateTime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.datetime(today.year, today.month, today.day)

    monkeypatch.setattr(datetime, "date", FakeDate)
    monkeypatch.setattr(ny, "datetime", FakeDateTime)


def test_the_api_listing_2027_passes_the_session_check(fake_api):
    assert "2027" in ny.NewYork().get_session_list()
    assert check_session_list(ny.NewYork())


def test_the_session_check_rejects_2027_without_its_entry(fake_api, monkeypatch):
    monkeypatch.setattr(
        ny.NewYork,
        "legislative_sessions",
        [s for s in ny.NewYork.legislative_sessions if s["_scraped_name"] != "2027"],
    )
    with pytest.raises(CommandError, match="2027"):
        check_session_list(ny.NewYork())


def test_2027_2028_is_a_regular_session_that_starts_on_the_constitutional_day():
    by_id = {s["identifier"]: s for s in ny.NewYork.legislative_sessions}
    new = by_id["2027-2028"]
    assert new["_scraped_name"] == "2027"
    assert new["classification"] == "primary"
    assert new["name"] == "2027 Regular Session"
    assert (new["start_date"], new["end_date"]) == ("2027-01-06", "2028-12-31")
    # Wednesday after the first Monday of January
    start = date.fromisoformat(new["start_date"])
    assert start.weekday() == 2 and start.day == 6 and start.month == 1
    assert date(2027, 1, 4).weekday() == 0
    # OPEN-1386 changes no date of 2025-2026
    old = by_id["2025-2026"]
    assert (old["start_date"], old["end_date"]) == ("2025-01-08", "2026-12-31")
    assert old["active"] != new["active"]


@pytest.mark.parametrize(
    "today,active",
    [
        (date(2026, 12, 8), {"2025-2026"}),
        (date(2027, 1, 5), {"2025-2026"}),
        (date(2027, 1, 6), {"2027-2028"}),
    ],
)
def test_2027_takes_over_as_the_active_session_on_its_start_date(
    monkeypatch, today, active
):
    _clock(monkeypatch, today)
    try:
        importlib.reload(ny)
        got = {
            s["identifier"] for s in ny.NewYork.legislative_sessions if s.get("active")
        }
    finally:
        monkeypatch.undo()
        importlib.reload(ny)
    assert got == active
