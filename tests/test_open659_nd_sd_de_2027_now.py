"""OPEN-659 (Ramon, at prod, 2027-01-01): North Dakota 70, South Dakota 2027 and Delaware 154 are collected NOW, before
their start dates, so the prefiled bills load (the Arkansas 2027 / Texas 90R pattern: a literal True). The old sessions
(ND 69/69S1/69S2, SD 2026, DE 153) stay active until the new session's own start date and switch off that day."""
import datetime
import importlib
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import utils  # noqa: E402

RealDate = datetime.date

# state, new session, old sessions, start date
CASES = [
    ("nd", "70", ("69", "69S1", "69S2"), "2027-01-05"),
    ("sd", "2027", ("2026",), "2027-01-12"),
    ("de", "154", ("153",), "2027-01-12"),
]


def _clock(day):
    class FakeDate(RealDate):
        @classmethod
        def today(cls):
            return cls.fromisoformat(day)

    return types.SimpleNamespace(date=FakeDate)


def _sessions(monkeypatch, state, day):
    monkeypatch.setattr(utils, "datetime", _clock(day))
    mod = importlib.reload(importlib.import_module(state))
    cls = [
        v
        for v in vars(mod).values()
        if isinstance(v, type) and getattr(v, "legislative_sessions", None)
    ][0]
    return {s["identifier"]: s for s in cls.legislative_sessions}


@pytest.fixture(autouse=True)
def _restore_real_clock(monkeypatch):
    yield
    monkeypatch.undo()
    for state, *_ in CASES:
        importlib.reload(importlib.import_module(state))


@pytest.mark.parametrize("state,new,old,start", CASES)
def test_new_session_is_active_before_its_start_and_the_old_ones_stay_until_it(
    monkeypatch, state, new, old, start
):
    start_day = RealDate.fromisoformat(start)
    day_before = (start_day - datetime.timedelta(days=1)).isoformat()
    sessions = _sessions(monkeypatch, state, day_before)
    assert sessions[new]["active"] is True
    assert all(sessions[o]["active"] is True for o in old)


@pytest.mark.parametrize("state,new,old,start", CASES)
def test_on_its_start_date_the_old_sessions_switch_off_and_the_new_one_stays(
    monkeypatch, state, new, old, start
):
    for day in (
        start,
        (RealDate.fromisoformat(start) + datetime.timedelta(days=30)).isoformat(),
    ):
        sessions = _sessions(monkeypatch, state, day)
        assert sessions[new]["active"] is True
        assert all(sessions[o]["active"] is False for o in old)


@pytest.mark.parametrize("state,new,old,start", CASES)
def test_no_other_session_is_active(monkeypatch, state, new, old, start):
    sessions = _sessions(monkeypatch, state, "2026-12-31")
    active = {i for i, s in sessions.items() if s.get("active")}
    assert active == {new, *old}
