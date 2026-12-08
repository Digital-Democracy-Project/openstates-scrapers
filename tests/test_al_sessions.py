"""OPEN-1430: Alabama's 2027 regular session is listed, has scraper ids, and becomes the active session on its
start date, 2027-02-02 ("The 2027 Regular Session will convene on February 2, 2027", alaleg.gov, read 2026-12-03).
Until then 2026 stays the only active session. The end date is an unofficial computed placeholder (OPEN-1264).
bills.py sends the session identifier as the GraphQL sessionAbbreviation, so "2027rs" is the data source's key.
"""
import datetime
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import al  # noqa: E402


def _active_on(monkeypatch, day):
    class FrozenDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(day.year, day.month, day.day)

    monkeypatch.setattr(datetime, "date", FrozenDate)
    module = importlib.reload(al)
    return {
        s["identifier"] for s in module.Alabama.legislative_sessions if s.get("active")
    }


@pytest.fixture(autouse=True)
def _reload_with_real_date(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(al)


@pytest.mark.parametrize("day", [datetime.date(2026, 12, 8), datetime.date(2027, 2, 1)])
def test_before_the_start_only_2026_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2026rs"}


@pytest.mark.parametrize("day", [datetime.date(2027, 2, 2), datetime.date(2027, 3, 1)])
def test_from_the_start_only_2027_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2027rs"}


def test_2027_row_is_a_regular_session():
    row = next(
        s for s in al.Alabama.legislative_sessions if s["identifier"] == "2027rs"
    )
    assert row["_scraped_name"] == "Regular Session 2027"
    assert row["classification"] == "primary"
    assert (row["start_date"], row["end_date"]) == ("2027-02-02", "2027-05-17")


def test_session_list_and_scraper_ids_have_2027():
    state = al.Alabama.__new__(al.Alabama)
    assert "Regular Session 2027" in state.get_session_list()
    assert state.get_scraper_ids("2027rs") == {
        "session_year": "2027",
        "session_type": "2027 Regular Session",
    }


def test_every_session_list_name_has_a_session_row():
    state = al.Alabama.__new__(al.Alabama)
    scraped = {s["_scraped_name"] for s in al.Alabama.legislative_sessions}
    assert set(state.get_session_list()) <= scraped
