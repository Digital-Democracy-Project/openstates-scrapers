"""OPEN-1433: Hawaii's 2027 regular session becomes the active session on its start date, 2027-01-20 (the
third Wednesday of January, Constitution of Hawaii Article III Section 10). Until then 2026 stays the only
active session. The end date 2027-05-07 is a placeholder.
"""
import datetime
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import hi  # noqa: E402


def _active_on(monkeypatch, day):
    class FrozenDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(day.year, day.month, day.day)

    monkeypatch.setattr(datetime, "date", FrozenDate)
    module = importlib.reload(hi)
    return {
        s["identifier"] for s in module.Hawaii.legislative_sessions if s.get("active")
    }


@pytest.fixture(autouse=True)
def _reload_with_real_date(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(hi)


@pytest.mark.parametrize(
    "day", [datetime.date(2026, 12, 8), datetime.date(2027, 1, 19)]
)
def test_before_the_start_only_2026_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2026"}


@pytest.mark.parametrize("day", [datetime.date(2027, 1, 20), datetime.date(2027, 3, 1)])
def test_from_the_start_only_2027_is_active(monkeypatch, day):
    assert _active_on(monkeypatch, day) == {"2027"}


def test_2027_row_start_is_the_third_wednesday_of_january():
    row = next(s for s in hi.Hawaii.legislative_sessions if s["identifier"] == "2027")
    start = datetime.date.fromisoformat(row["start_date"])
    assert start.weekday() == 2 and 15 <= start.day <= 21
    assert row["classification"] == "primary"
    assert row["_scraped_name"] == "2027"
