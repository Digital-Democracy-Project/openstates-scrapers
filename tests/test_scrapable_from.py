"""OPEN-1327: one shared date check, `utils.scrapable_from`, for a session row's "active" flag.

Before, AZ, GA, WA, NV and NM each copied `date.today() >= date.fromisoformat(START)` into their own
__init__.py. They now call the helper. No behaviour changed: the expected flags below are written out by
hand from the old gates (the date each row flips), not computed with the helper.

The states are imported under a fake clock (the helper reads `utils.datetime`) and reloaded, so the module
level constant is recomputed the way a run on that day would compute it. The real clock is restored after.
"""
import datetime
import importlib
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import utils  # noqa: E402
from utils import scrapable_from  # noqa: E402

RealDate = datetime.date


def _clock(day):
    class FakeDate(RealDate):
        @classmethod
        def today(cls):
            return cls.fromisoformat(day)

    return types.SimpleNamespace(date=FakeDate)


def _sessions(monkeypatch, state, day):
    monkeypatch.setattr(utils, "datetime", _clock(day))
    mod = importlib.import_module(state)
    mod = importlib.reload(mod)
    cls = [
        v
        for v in vars(mod).values()
        if isinstance(v, type) and getattr(v, "legislative_sessions", None)
    ][0]
    return {s["identifier"]: s for s in cls.legislative_sessions}


@pytest.fixture(autouse=True)
def _restore_real_clock(monkeypatch):
    yield
    monkeypatch.undo()  # real clock back first, then recompute the flags with it
    for state in ("az", "ga", "wa", "nv", "nm"):
        importlib.reload(importlib.import_module(state))


def test_helper_is_false_the_day_before_and_true_on_and_after_the_date():
    assert scrapable_from("2027-01-11", today=RealDate(2027, 1, 10)) is False
    assert scrapable_from("2027-01-11", today=RealDate(2027, 1, 11)) is True
    assert scrapable_from("2027-01-11", today=RealDate(2027, 1, 12)) is True
    assert scrapable_from("2027-01-11", today=RealDate(2028, 6, 1)) is True


def test_helper_reads_the_clock_when_no_today_is_given(monkeypatch):
    monkeypatch.setattr(utils, "datetime", _clock("2027-01-10"))
    assert scrapable_from("2027-01-11") is False
    monkeypatch.setattr(utils, "datetime", _clock("2027-01-11"))
    assert scrapable_from("2027-01-11") is True


# (state, session, gate date, True from the gate date on? else True only before it): the old gates, by hand
GATED_ROWS = [
    ("az", "57th-2nd-regular", "2027-01-11", False),
    ("ga", "2026_ss", "2027-01-11", False),
    ("ga", "2027_28", "2027-01-11", True),
    ("wa", "2025-2026", "2027-01-11", False),
    ("nv", "2025Special36", "2027-02-01", False),
    ("nm", "2026", "2027-01-19", False),
    ("nm", "2027", "2027-01-19", True),
]


@pytest.mark.parametrize("state,session,gate,on_after", GATED_ROWS)
def test_each_gated_row_flips_on_its_old_date(
    monkeypatch, state, session, gate, on_after
):
    gate_day = RealDate.fromisoformat(gate)
    before = (gate_day - datetime.timedelta(days=1)).isoformat()
    assert _sessions(monkeypatch, state, before)[session]["active"] is (not on_after)
    assert _sessions(monkeypatch, state, gate)[session]["active"] is on_after
    later = (gate_day + datetime.timedelta(days=30)).isoformat()
    assert _sessions(monkeypatch, state, later)[session]["active"] is on_after


@pytest.mark.parametrize("state", ["az", "ga", "wa", "nv", "nm"])
def test_the_helper_never_changes_dates_or_classification(monkeypatch, state):
    days = [
        "2026-06-01",
        "2027-01-10",
        "2027-01-11",
        "2027-01-19",
        "2027-02-01",
        "2028-01-01",
    ]
    seen = []
    for day in days:
        rows = _sessions(monkeypatch, state, day)
        seen.append(
            {
                k: (v.get("start_date"), v.get("end_date"), v.get("classification"))
                for k, v in rows.items()
            }
        )
    assert all(s == seen[0] for s in seen)
    # and the flag does move across these days, so the comparison above is not vacuous
    flags = {
        d: tuple(s.get("active") for s in _sessions(monkeypatch, state, d).values())
        for d in days
    }
    assert len(set(flags.values())) > 1
