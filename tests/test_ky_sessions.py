"""OPEN-1432: Kentucky's 2027 regular session becomes the active session on its start date, Tuesday 2027-01-05
(secondary sources; no official 2027 calendar was found, OPEN-1266). Until then 2026RS stays the only active
session. The end date 2027-03-30 is a PLACEHOLDER: the constitutional last day of an odd-year session, not a scheduled one.
"""
import datetime
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ky  # noqa: E402


def _active_on(monkeypatch, day):
    class FrozenDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(day.year, day.month, day.day)

    monkeypatch.setattr(datetime, "date", FrozenDate)
    module = importlib.reload(ky)
    return {
        s["identifier"] for s in module.Kentucky.legislative_sessions if s.get("active")
    }


@pytest.fixture(autouse=True)
def _reload_with_real_date(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(ky)


@pytest.mark.parametrize("day", [datetime.date(2026, 12, 8), datetime.date(2027, 1, 4)])
def test_before_the_start_only_2026_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2026RS"}


@pytest.mark.parametrize("day", [datetime.date(2027, 1, 5), datetime.date(2027, 2, 1)])
def test_from_the_start_only_2027_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2027RS"}


def test_2027_row_dates_and_name():
    row = next(
        s for s in ky.Kentucky.legislative_sessions if s["identifier"] == "2027RS"
    )
    assert row["_scraped_name"] == "2027 Regular Session"
    assert row["classification"] == "primary"
    assert (row["start_date"], row["end_date"]) == ("2027-01-05", "2027-03-30")


def test_bill_list_url_for_2027rs():
    from ky.bills import session_url

    assert session_url("2027RS") == "https://apps.legislature.ky.gov/record/27RS/"
