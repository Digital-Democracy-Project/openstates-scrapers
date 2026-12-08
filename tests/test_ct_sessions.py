"""OPEN-1435: Connecticut's 2027 regular session is listed and becomes the active session on its start
date, 2027-01-06 ("The 2027 Regular Session convenes January 6th, 2027 and adjourns June 9th, 2027",
www.cga.ct.gov, read 2026-12-08; the Wednesday after the first Monday of January). Until then 2026 stays
the only active session. The bill scraper keeps only the rows whose sess_year equals the session, so a
session with no rows yet yields no bills and no failure.
"""
import datetime
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ct  # noqa: E402


def _active_on(monkeypatch, day):
    class FrozenDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(day.year, day.month, day.day)

    monkeypatch.setattr(datetime, "date", FrozenDate)
    module = importlib.reload(ct)
    return {
        s["identifier"]
        for s in module.Connecticut.legislative_sessions
        if s.get("active")
    }


@pytest.fixture(autouse=True)
def _reload_with_real_date(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(ct)


@pytest.mark.parametrize("day", [datetime.date(2026, 12, 8), datetime.date(2027, 1, 5)])
def test_before_the_start_only_2026_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2026"}


@pytest.mark.parametrize("day", [datetime.date(2027, 1, 6), datetime.date(2027, 3, 1)])
def test_from_the_start_only_2027_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2027"}


def test_2027_row_is_a_regular_session_named_as_the_scraper_reads_it():
    row = next(
        s for s in ct.Connecticut.legislative_sessions if s["identifier"] == "2027"
    )
    assert row["_scraped_name"] == "2027"
    assert row["classification"] == "primary"
    assert row["name"] == "2027 Regular Session"
    assert row["start_date"] == "2027-01-06"
    assert row["end_date"] == "2027-06-09"


def test_2027_dates_follow_the_constitution_rule():
    # Wednesday after the first Monday of January / of June
    def wednesday_after_first_monday(year, month):
        d = datetime.date(year, month, 1)
        d += datetime.timedelta(days=(0 - d.weekday()) % 7)
        return d + datetime.timedelta(days=2)

    row = next(
        s for s in ct.Connecticut.legislative_sessions if s["identifier"] == "2027"
    )
    assert row["start_date"] == wednesday_after_first_monday(2027, 1).isoformat()
    assert row["end_date"] == wednesday_after_first_monday(2027, 6).isoformat()


def test_one_row_per_identifier_and_2027_is_not_ignored():
    ids = [s["identifier"] for s in ct.Connecticut.legislative_sessions]
    assert len(ids) == len(set(ids))
    assert "2027" not in ct.Connecticut.ignored_scraped_sessions
