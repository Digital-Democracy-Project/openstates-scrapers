"""OPEN-1327 (A1): Delaware, Texas, Arkansas and South Dakota use the shared `utils.scrapable_from`.

Before, each of these four states copied `date.today() >= date.fromisoformat(START)` into its own
__init__.py. They now call the helper; the `*_STARTED` constant names are unchanged (other tests use
them). No behaviour changed: the expected flags below are written out by hand from the old gates (the date
each row flips), not computed with the helper. Same method as tests/test_scrapable_from.py (the helper's
own tests and the first five states), kept in its own file so the A2 group does not conflict with it.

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

RealDate = datetime.date
STATES = ("de", "tx", "ar", "sd")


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
    monkeypatch.undo()  # real clock back first, then recompute the flags with it
    for state in STATES:
        importlib.reload(importlib.import_module(state))


# (state, session, gate date, True from the gate date on? else True only before it): the old gates, by hand
GATED_ROWS = [
    ("de", "153", "2027-01-12", False),
    ("de", "154", "2027-01-12", True),
    ("tx", "892", "2027-01-12", False),
    ("ar", "2026S1", "2027-01-11", False),
    ("sd", "2026", "2027-01-12", False),
    ("sd", "2027", "2027-01-12", True),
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
    early = (gate_day - datetime.timedelta(days=400)).isoformat()
    assert _sessions(monkeypatch, state, early)[session]["active"] is (not on_after)


@pytest.mark.parametrize(
    "day", ["2026-12-06", "2027-01-10", "2027-01-12", "2029-01-01"]
)
def test_arkansas_2027_stays_a_literal_true(monkeypatch, day):
    # Arkansas 2027 is on from pre-filing (OPEN-1114), not from its start: the helper does not gate it.
    assert _sessions(monkeypatch, "ar", day)["2027"]["active"] is True


@pytest.mark.parametrize(
    "day", ["2026-12-09", "2027-01-11", "2027-01-12", "2029-01-01"]
)
def test_texas_90r_stays_a_literal_true(monkeypatch, day):
    # Texas 90R is on from pre-filing (OPEN-1464), not from its start: the helper does not gate it.
    assert _sessions(monkeypatch, "tx", day)["90R"]["active"] is True


def test_the_started_constants_keep_their_names_and_follow_the_clock(monkeypatch):
    names = {
        "de": "GA154_STARTED",
        "tx": "SESSION_90R_STARTED",
        "ar": "SESSION_2027_STARTED",
        "sd": "SESSION_2027_STARTED",
    }
    for state, name in names.items():
        monkeypatch.setattr(utils, "datetime", _clock("2027-01-01"))
        assert getattr(importlib.reload(importlib.import_module(state)), name) is False
        monkeypatch.setattr(utils, "datetime", _clock("2027-01-20"))
        assert getattr(importlib.reload(importlib.import_module(state)), name) is True


# start, end and classification of the rows the flags sit beside, written out by hand
EXPECTED_FACTS = {
    ("de", "153"): ("2025-01-14", "2026-06-30", "primary"),
    ("de", "154"): ("2027-01-12", "2028-06-30", "primary"),
    ("tx", "892"): ("2025-08-15", "2025-09-04", "special"),
    ("tx", "90R"): ("2027-01-12", "2027-05-31", "primary"),
    ("ar", "2026S1"): ("2026-05-04", "2026-08-15", "special"),
    ("ar", "2027"): ("2027-01-11", "2027-05-31", "primary"),
    ("sd", "2026"): ("2026-01-13", "2026-03-31", "primary"),
    ("sd", "2027"): ("2027-01-12", "2027-03-29", "primary"),
}

DAYS = [
    "2020-01-01",
    "2026-12-06",
    "2027-01-10",
    "2027-01-11",
    "2027-01-12",
    "2027-06-01",
    "2029-01-01",
]


@pytest.mark.parametrize("state", STATES)
def test_the_helper_never_changes_dates_or_classification(monkeypatch, state):
    seen = []
    for day in DAYS:
        rows = _sessions(monkeypatch, state, day)
        seen.append(
            {
                k: (v.get("start_date"), v.get("end_date"), v.get("classification"))
                for k, v in rows.items()
            }
        )
        for (st, ident), facts in EXPECTED_FACTS.items():
            if st == state:
                assert seen[-1][ident] == facts
    assert all(s == seen[0] for s in seen)
    # and the flag does move across these days, so the comparison above is not vacuous
    flags = {
        d: tuple(s.get("active") for s in _sessions(monkeypatch, state, d).values())
        for d in DAYS
    }
    assert len(set(flags.values())) > (1 if state != "ar" else 1)


# the new session, and the day its row must be on from
NEW_SESSION = {
    "de": ("154", "2027-01-12"),
    "tx": ("90R", "2027-01-12"),
    "ar": ("2027", "2027-01-11"),
    "sd": ("2027", "2027-01-12"),
}


@pytest.mark.parametrize("state", STATES)
def test_the_new_session_is_on_from_its_start_and_some_row_is_always_on(
    monkeypatch, state
):
    new, start = NEW_SESSION[state]
    start_day = RealDate.fromisoformat(start)
    days = DAYS + [
        (start_day + datetime.timedelta(days=k)).isoformat()
        for k in (-1, 0, 1, 2, 7, 90, 400)
    ]
    for day in days:
        rows = _sessions(monkeypatch, state, day)
        assert any(r.get("active") for r in rows.values()), day
        if day >= start:
            assert rows[new]["active"] is True, day
