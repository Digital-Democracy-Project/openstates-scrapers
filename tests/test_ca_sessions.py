"""OPEN-1388: California's 2027-2028 session becomes the active session on the day it convenes
(2026-12-07) and 2025-2026 switches off the same day.

openstates-core scrapes the sessions marked active when no session= is given, which is how our runs
call it (session_arg: null), so the active flags below are exactly what a run scrapes on that day.
"""
import datetime
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ca  # noqa: E402


def _active_on(monkeypatch, day):
    class FrozenDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(day.year, day.month, day.day)

    monkeypatch.setattr(datetime, "date", FrozenDate)
    module = importlib.reload(ca)
    return module.California.legislative_sessions


@pytest.fixture(autouse=True)
def _reload_with_real_date(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(ca)


@pytest.mark.parametrize(
    "day,active_regular",
    [
        (datetime.date(2026, 12, 6), "20252026"),  # the day before it convenes
        (
            datetime.date(2026, 12, 7),
            "20272028",
        ),  # the convening date: flips the same day
        (datetime.date(2027, 3, 1), "20272028"),
        (datetime.date(2028, 11, 30), "20272028"),
    ],
)
def test_exactly_one_regular_session_is_active_every_day(
    monkeypatch, day, active_regular
):
    sessions = _active_on(monkeypatch, day)
    active = [s["identifier"] for s in sessions if s.get("active")]
    # one regular session, no gap and no overlap, and no older or special session switched on
    assert active == [active_regular]


def test_the_flag_never_changes_dates_or_classification(monkeypatch):
    before = _active_on(monkeypatch, datetime.date(2026, 12, 6))
    snapshot = [{k: v for k, v in s.items() if k != "active"} for s in before]
    after = _active_on(monkeypatch, datetime.date(2026, 12, 7))
    assert snapshot == [{k: v for k, v in s.items() if k != "active"} for s in after]
    new = next(s for s in after if s["identifier"] == "20272028")
    assert new["start_date"] == "2026-12-07"
    assert new["classification"] == "primary"
