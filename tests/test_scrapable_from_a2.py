"""OPEN-1327 (PR A2): AK, IN, MD and SC use the shared `utils.scrapable_from` for their "active" flag.

Before, each copied `date.today() >= date.fromisoformat(START)` into its __init__.py. No behaviour changed:
the expected flags below are written out by hand from the old gates (the date each row flips), not computed
with the helper. Same method as tests/test_scrapable_from.py: the state is imported under a fake clock (the
helper reads `utils.datetime`) and reloaded, then the real clock is put back.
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
STATES = ("ak", "in", "md", "sc")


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
    ("ak", "34", "2027-01-19", False),
    ("ak", "35", "2027-01-19", True),
    # in 2026/2027 are a literal on/off since OPEN-1085 (see test_indiana_2027_is_on_now_and_2026_off)
    ("md", "2027", "2027-01-13", True),
    ("sc", "2025-2026", "2027-01-12", False),
    # sc 2027-2028 is a literal True since OPEN-1691 (see test_south_carolina_127_stays_a_literal_true)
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


@pytest.mark.parametrize("session", ["2026", "2026s1"])
@pytest.mark.parametrize(
    "day", ["2026-12-06", "2027-01-12", "2027-01-13", "2027-06-01", "2030-01-01"]
)
def test_maryland_veto_window_rows_never_switch_off(monkeypatch, session, day):
    # Ramon 2026-11-30: keep 2026 and 2026s1 on; no off date exists. Still a literal True.
    assert _sessions(monkeypatch, "md", day)[session]["active"] is True


@pytest.mark.parametrize("state", STATES)
def test_the_helper_never_changes_dates_or_classification(monkeypatch, state):
    days = [
        "2026-06-01",
        "2027-01-03",
        "2027-01-04",
        "2027-01-11",
        "2027-01-12",
        "2027-01-13",
        "2027-01-19",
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
    if state != "in":  # Indiana's flag is a literal since OPEN-1085: it no longer moves
        assert len(set(flags.values())) > 1


# the new session and its start date (the start date is also the row's start_date)
NEW_SESSIONS = {
    "ak": ("35", "2027-01-19"),
    "in": ("2027", "2027-01-04"),  # a known placeholder start (OPEN-1085), kept as is
    "md": ("2027", "2027-01-13"),
    "sc": ("2027-2028", "2027-01-12"),
}
CHECK_DAYS = [
    "2026-12-06",
    "2027-01-03",
    "2027-01-04",
    "2027-01-11",
    "2027-01-12",
    "2027-01-13",
    "2027-01-18",
    "2027-01-19",
    "2027-06-01",
    "2029-01-01",
]


@pytest.mark.parametrize(
    "day", ["2026-12-14", "2027-01-11", "2027-01-12", "2029-01-01"]
)
def test_south_carolina_127_stays_a_literal_true(monkeypatch, day):
    # OPEN-1691: scstatehouse.gov lists ~677 pre-filed bills for the 127th now, so it is on before its start;
    # the 126th (still gated by SESSION_127_STARTED) is on only until 2027-01-12.
    rows = _sessions(monkeypatch, "sc", day)
    assert rows["2027-2028"]["active"] is True
    assert rows["2025-2026"]["active"] is (day < "2027-01-12")


@pytest.mark.parametrize(
    "day", ["2026-12-16", "2027-01-03", "2027-01-04", "2027-06-01", "2029-01-01"]
)
def test_indiana_2027_is_on_now_and_2026_off(monkeypatch, day):
    # OPEN-1085, Ramon 2026-12-16: pre-filed bills are collected now; one flag drives both rows
    rows = _sessions(monkeypatch, "in", day)
    assert rows["2027"]["active"] is True
    assert rows["2026"]["active"] is False
    assert rows["2027"]["start_date"] == "2027-01-04"  # the start date is unchanged


@pytest.mark.parametrize("state", STATES)
def test_new_session_is_on_from_its_start_and_some_row_is_always_on(monkeypatch, state):
    ident, start = NEW_SESSIONS[state]
    for day in CHECK_DAYS:
        rows = _sessions(monkeypatch, state, day)
        assert rows[ident]["start_date"] == start
        if state in ("sc", "in"):
            # OPEN-1691 / OPEN-1085: on from the pre-filing, not from the start date
            assert rows[ident]["active"] is True, (state, day)
        elif day >= start:
            assert rows[ident]["active"] is True, (state, day)
        else:
            assert rows[ident]["active"] is False, (state, day)
        assert any(r.get("active") is True for r in rows.values()), (state, day)
