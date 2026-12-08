"""OPEN-1431: Idaho's 2027 session (69th Legislature, 1st Regular Session) becomes the active session on its
start date, 2027-01-11 (Idaho Code 67-404; legislature.idaho.gov/sessioninfo, read 2026-12-03), and not before:
the bill scraper reads sessioninfo/2027/legislation/minidata/, which has no pages until the session. 2026 switches
off on the same day. The end date 2027-04-02 is an unofficial placeholder (the 2026 end carried forward; leaders
target 2027-03-26), to be replaced by the journal's sine die (OPEN-1264).
"""
import datetime
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import id as idaho  # noqa: E402


def _active_on(monkeypatch, day):
    class FrozenDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(day.year, day.month, day.day)

    monkeypatch.setattr(datetime, "date", FrozenDate)
    module = importlib.reload(idaho)
    return {
        s["identifier"] for s in module.Idaho.legislative_sessions if s.get("active")
    }


@pytest.fixture(autouse=True)
def _reload_with_real_date(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(idaho)


@pytest.mark.parametrize(
    "day", [datetime.date(2026, 12, 8), datetime.date(2027, 1, 10)]
)
def test_before_the_start_only_2026_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2026"}


@pytest.mark.parametrize("day", [datetime.date(2027, 1, 11), datetime.date(2027, 3, 1)])
def test_from_the_start_only_2027_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2027"}


def test_2027_row_dates_and_name():
    row = next(s for s in idaho.Idaho.legislative_sessions if s["identifier"] == "2027")
    assert row["_scraped_name"] == "2027 Session"
    assert row["classification"] == "primary"
    assert row["start_date"] == "2027-01-11"
    assert row["end_date"] == "2027-04-02"


def test_minidata_url_for_2027():
    from id.bills import BILLS_URL

    assert (
        BILLS_URL % "2027"
        == "https://legislature.idaho.gov/sessioninfo/2027/legislation/minidata/"
    )


def test_the_switch_date_is_the_rows_start_date():
    row = next(s for s in idaho.Idaho.legislative_sessions if s["identifier"] == "2027")
    assert idaho.SESSION_2027_START == row["start_date"]
