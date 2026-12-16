"""OPEN-1101: New Hampshire's 2027 session is active now (pre-filed bills), and get_session_list stays consistent.

The module is imported under a fake clock (the helper reads `utils.datetime`) and reloaded, the way a run on
that day would compute the flag. The expected flags are written by hand from the legislature's schedule in
the scraper (2027-01-06 start), not computed with the helper. The real clock is restored after.
"""
import datetime
import importlib
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import utils  # noqa: E402

RealDate = datetime.date
RealDateTime = datetime.datetime


def _clock(day):
    class FakeDate(RealDate):
        @classmethod
        def today(cls):
            return cls.fromisoformat(day)

    return types.SimpleNamespace(date=FakeDate)


def _nh(monkeypatch, day):
    monkeypatch.setattr(utils, "datetime", _clock(day))
    mod = importlib.reload(importlib.import_module("nh"))
    return mod.NewHampshire


@pytest.fixture(autouse=True)
def _restore_real_clock(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(importlib.import_module("nh"))


def _active(cls):
    return {s["identifier"]: s.get("active") for s in cls.legislative_sessions}


@pytest.mark.parametrize(
    "day,active_2026,active_2027",
    [
        # OPEN-1030, Ramon 2026-12-16: 2027 on NOW for pre-filed bills; the one flag turns 2026 off with it
        ("2026-12-07", False, True),
        ("2027-01-05", False, True),  # the day before the start
        ("2027-01-06", False, True),  # the start date
        ("2027-02-01", False, True),
    ],
)
def test_2027_is_on_now_and_2026_is_off_on_every_day(
    monkeypatch, day, active_2026, active_2027
):
    flags = _active(_nh(monkeypatch, day))
    assert flags["2027"] is active_2027
    assert flags["2026"] is active_2026
    # exactly one active session on every day: never "No active sessions", never two
    assert [k for k, v in flags.items() if v] == ["2027" if active_2027 else "2026"]


def test_the_flag_never_changes_dates_or_classification(monkeypatch):
    seen = []
    for day in ("2026-12-07", "2027-01-05", "2027-01-06", "2027-03-01"):
        rows = _nh(monkeypatch, day).legislative_sessions
        seen.append(
            {
                s["identifier"]: (
                    s.get("start_date"),
                    s.get("end_date"),
                    s.get("classification"),
                )
                for s in rows
            }
        )
    assert all(s == seen[0] for s in seen)
    assert seen[0]["2027"] == ("2027-01-06", "2027-06-30", "primary")


def _list_on(monkeypatch, cls, day):
    y, m, d = (int(x) for x in day.split("-"))

    class FakeDateTime(RealDateTime):
        @classmethod
        def now(cls_, tz=None):
            return RealDateTime(y, m, d, tzinfo=tz)

    nh_mod = sys.modules["nh"]
    monkeypatch.setattr(
        nh_mod,
        "datetime",
        types.SimpleNamespace(datetime=FakeDateTime, timezone=datetime.timezone),
    )
    return cls.get_session_list(None)  # the method reads only the clock, not self


@pytest.mark.parametrize(
    "day,expected",
    [
        ("2026-12-07", ["2026"]),
        ("2026-12-31", ["2026"]),
        ("2027-01-01", ["2027"]),
        ("2027-03-01", ["2027"]),
    ],
)
def test_the_session_list_is_exact_and_accounted_for_in_late_2026_and_in_2027(
    monkeypatch, day, expected
):
    cls = _nh(monkeypatch, day)
    listed = _list_on(monkeypatch, cls, day)
    assert listed == expected  # always-2026 or always-2027 would fail one of the rows
    known = {s["identifier"] for s in cls.legislative_sessions} | set(
        cls.ignored_scraped_sessions
    )
    # openstates-core check_session_list: only a listed session missing from our rows aborts the run
    assert set(listed) <= known


def test_2028_aborts_on_purpose_until_a_row_is_added(monkeypatch):
    cls = _nh(monkeypatch, "2028-01-01")
    listed = _list_on(monkeypatch, cls, "2028-01-01")
    known = {s["identifier"] for s in cls.legislative_sessions}
    assert listed == ["2028"]
    assert set(listed) - known == {"2028"}
