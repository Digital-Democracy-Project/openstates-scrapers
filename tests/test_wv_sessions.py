"""OPEN-1428: West Virginia's 2027 regular session (1st session of the 88th Legislature) is listed and
becomes the active session on its start date, 2027-01-13 ("The 1st Session of the 88th Legislature will
begin January 13th, 2027 at noon", home.wvlegislature.gov, read 2026-12-08). Until then 2026 stays the
only active session. The scraper's bills read the year and session type from the identifier, so
"2027" is scraped as year 2027, type RS, like 2026.
"""
import datetime
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import wv  # noqa: E402


def _active_on(monkeypatch, day):
    class FrozenDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(day.year, day.month, day.day)

    monkeypatch.setattr(datetime, "date", FrozenDate)
    module = importlib.reload(wv)
    return {
        s["identifier"]
        for s in module.WestVirginia.legislative_sessions
        if s.get("active")
    }


@pytest.fixture(autouse=True)
def _reload_with_real_date(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(wv)


@pytest.mark.parametrize(
    "day", [datetime.date(2026, 12, 8), datetime.date(2027, 1, 12)]
)
def test_before_the_start_only_2026_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2026"}


@pytest.mark.parametrize("day", [datetime.date(2027, 1, 13), datetime.date(2027, 3, 1)])
def test_from_the_start_only_2027_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2027"}


def test_2027_row_is_a_regular_session_named_as_the_scraper_reads_it():
    row = next(
        s for s in wv.WestVirginia.legislative_sessions if s["identifier"] == "2027"
    )
    assert row["_scraped_name"] == "2027"
    assert row["classification"] == "primary"
    assert row["name"] == "2027 Regular Session"
    assert row["start_date"] == "2027-01-13"
    # 60 calendar days with the start as day 1
    start = datetime.date.fromisoformat(row["start_date"])
    assert datetime.date.fromisoformat(row["end_date"]) == start + datetime.timedelta(
        days=59
    )


def test_2027_is_not_on_the_ignore_list_so_the_site_listing_it_is_accepted():
    assert "2027" not in wv.WestVirginia.ignored_scraped_sessions
    assert "2029" in wv.WestVirginia.ignored_scraped_sessions


def test_bill_scraper_reads_2027_as_a_regular_session():
    from wv.bills import WVBillScraper

    scraper = WVBillScraper.__new__(WVBillScraper)
    assert scraper.get_year_and_stype("2027") == ("2027", "RS")
