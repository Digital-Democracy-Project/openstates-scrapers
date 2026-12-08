"""OPEN-1320: the HI, RI and TN 2027 sessions are in the fork's lists, dated, regular and NOT active.

The ends of all three are placeholders (labelled in each package's source comment); the lists are read from the package
source, as test_open1266_2027_sessions.py does.
"""
import ast
import datetime
import os

import pytest

SCRAPERS = os.path.join(os.path.dirname(__file__), "..", "scrapers")

# (state, identifier, start, end, active): TN 115 was switched on by OPEN-1394
NEW = [
    ("hi", "2027", "2027-01-20", "2027-05-07", False),
    ("ri", "2027", "2027-01-05", "2027-06-11", False),
    ("tn", "115", "2027-01-12", "2027-04-25", True),
]


def _sessions(state):
    path = os.path.join(SCRAPERS, state, "__init__.py")
    source = open(path).read()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", None) == "legislative_sessions"
        ):
            return (
                eval(
                    compile(ast.Expression(node.value), path, "eval"),
                    # OPEN-1433: hi reads its start date and switch from module constants; the rule is tested
                    # in test_hi_sessions.py, here the rows are read as before the start
                    {"SESSION_2027_START": "2027-01-20", "SESSION_2027_STARTED": False},
                ),
                source,
            )
    raise AssertionError(f"{state} has no legislative_sessions")


@pytest.mark.parametrize("state,ident,start,end,active", NEW, ids=[n[0] for n in NEW])
def test_session_dates_and_active(state, ident, start, end, active):
    sessions, source = _sessions(state)
    (s,) = [s for s in sessions if s["identifier"] == ident]
    assert (s["start_date"], s["end_date"], s["classification"]) == (
        start,
        end,
        "primary",
    )
    assert datetime.date.fromisoformat(start) < datetime.date.fromisoformat(end)
    assert s["active"] is active
    # the comment block directly above THIS row (not anywhere in the file) must say PLACEHOLDER and name OPEN-1320
    head = source[
        : source.index(
            f'"_scraped_name": "{s["_scraped_name"]}"', source.index("OPEN-1320")
        )
    ]
    comment = head[head.rindex("OPEN-1320") :]
    assert "PLACEHOLDER" in comment and end in comment


def test_tennessee_114_row_dates_unchanged_and_off():
    sessions, _ = _sessions("tn")
    (s,) = [s for s in sessions if s["identifier"] == "114"]
    assert s["end_date"] == "2026-04-25" and s["active"] is False


def test_tennessee_exactly_one_regular_session_active():
    # OPEN-1394: the index page serves one assembly, so two active regular rows would scrape the wrong one twice
    sessions, _ = _sessions("tn")
    active = [
        s["identifier"]
        for s in sessions
        if s["classification"] == "primary" and s.get("active")
    ]
    assert active == ["115"]
    # 114S1 stays on, 114S2 stays off
    by_id = {s["identifier"]: s.get("active") for s in sessions}
    assert by_id["114S1"] is True and by_id["114S2"] is False
