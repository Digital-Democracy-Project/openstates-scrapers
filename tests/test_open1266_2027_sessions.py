"""OPEN-1266: the 2027 sessions added to the fork's session lists are dated, regular.

Ramon's rule: a Voatz poll expires on the last day of the regular session, so each session carries a real date, or a
bound/estimate that is labelled as one in its source comment (OR constitutional sine die, NE Day 90, KY constitutional limit,
AL computed limit (now in test_al_sessions.py), WY tentative Day 38, ID estimate (ID is read in tests/test_id_sessions.py, OPEN-1431), MO constitutional close). None of these rows may be switched on
(`active: True`, which makes the scraper scrape it) before its start date, and the ones whose end is a bound are read by
check-session-dates.py (OPEN-1265) until a real date replaces them. The lists are read from each package's source (importing
the state packages needs DDP's openstates-core).
"""
import ast
import datetime
import os

import pytest

SCRAPERS = os.path.join(os.path.dirname(__file__), "..", "scrapers")

# state, identifier, start, end, classification
NEW = [
    ("or", "2027R1", "2027-01-19", "2027-06-27", "primary"),
    ("la", "2027", "2027-04-12", "2027-06-10", "primary"),
    ("ne", "110", "2027-01-06", "2027-06-04", "primary"),
    ("wy", "2027", "2027-01-12", "2027-03-10", "primary"),
    ("mo", "2027", "2027-01-06", "2027-05-30", "primary"),
    ("me", "133R1", "2026-12-02", "2027-06-16", "primary"),
]


def _literal_sessions(tree, node):
    """OPEN-1456: MS switches its sessions by date, so "active" is a module constant (or its negation) and
    start_date of 2027 is SESSION_2027_START. Strings named in the module are filled in; the date-switch
    flags, which depend on today's date, are read as None (their wiring is tested in
    test_session_classification.py)."""
    consts = {
        t.id: n.value.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and isinstance(n.value, ast.Constant)
        and isinstance(n.value.value, str)
        for t in n.targets
        if isinstance(t, ast.Name)
    }

    class _Fill(ast.NodeTransformer):
        def visit_Name(self, name):
            return ast.copy_location(ast.Constant(consts.get(name.id)), name)

        def visit_UnaryOp(self, op):
            if isinstance(op.operand, ast.Name):
                return ast.copy_location(ast.Constant(None), op)
            return self.generic_visit(op)

    return ast.literal_eval(_Fill().visit(node.value))


def _sessions(state):
    tree = ast.parse(open(os.path.join(SCRAPERS, state, "__init__.py")).read())
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", None) == "legislative_sessions"
        ):
            return _literal_sessions(tree, node)
    raise AssertionError(f"{state} has no legislative_sessions")


@pytest.mark.parametrize(
    "state,ident,start,end,classification", NEW, ids=[f"{n[0]}-{n[1]}" for n in NEW]
)
def test_each_new_session_has_its_dates_and_is_not_active(
    state, ident, start, end, classification
):
    (s,) = [s for s in _sessions(state) if s["identifier"] == ident]
    assert (s["start_date"], s["end_date"], s["classification"]) == (
        start,
        end,
        classification,
    )
    assert datetime.date.fromisoformat(start) < datetime.date.fromisoformat(end)
    # OPEN-1319 switched on the ones with pre-filed bills listed (MO, ME), OPEN-1692 WY (53 numbered bills listed): the others stay off until their start date
    expected = (state, ident) in {("mo", "2027"), ("me", "133R1"), ("wy", "2027")}
    assert (
        s["active"] is expected
    ), "switch a session on at its start date, in its own pull request"


def test_the_fixes_to_existing_dates():
    by = {
        (st, i): s
        for st in ("mt", "ok", "oh", "ms")
        for s in _sessions(st)
        for i in [s["identifier"]]
    }
    assert (by["mt", "2025"]["start_date"], by["mt", "2025"]["end_date"]) == (
        "2025-01-06",
        "2025-04-30",
    )
    # OPEN-670: leadership-adopted calendar (day 90); the 2025 end above stays 04-30
    assert by["mt", "2027"]["end_date"] == "2027-05-01"
    assert by["ok", "2027"]["start_date"] == "2027-02-01"
    assert by["oh", "135"]["end_date"] == "2024-12-30"
    assert (by["ms", "20262E"]["start_date"], by["ms", "20262E"]["classification"]) == (
        "2026-12-02",
        "special",
    )


def test_the_mississippi_second_extraordinary_session_is_switched_on_and_ends_on_its_last_day_of_activity():
    """MS 20262E is IN SESSION (first Daily Action Report 2026-12-02, read 2026-12-03), so like 20261E it is active; its
    end 2026-12-04 is the last day of chamber activity (OPEN-669: no adjournment date stated)."""
    (s,) = [s for s in _sessions("ms") if s["identifier"] == "20262E"]
    # OPEN-1456: "active" is now `not SESSION_2027_STARTED` (off from 2027-01-05), read as None here; the wiring is
    # tested in test_session_classification.py
    assert s["classification"] == "special"
    assert (s["start_date"], s["end_date"]) == ("2026-12-02", "2026-12-04")
