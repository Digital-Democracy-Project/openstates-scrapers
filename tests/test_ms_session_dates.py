"""OPEN-732: every Mississippi session is dated in the year its identifier names.

The import copies each entry's start_date and end_date onto the stored session, and api-v3's
current-session logic and the broker's map year read them, so a 2026 session dated 2025 sorts and
matches as the wrong year. The 2026 Regular Session's dates are the legislature's own (read
2026-11-21 on billstatus.ls.state.ms.us):

* start 2026-01-06: the first 2026 Daily Action Report (2026/pdf/list_dar.htm, 01062026.xml),
  and the House calendar for April 15, 2026 (2026/pdf/misc/h_cal.htm) calls it the "100th
  CALENDAR DAY";
* end 2026-04-15: House Concurrent Resolution 64 (documents/2026/pdf/HC/HC0064SG.pdf, adopted by
  both chambers 03/30-03/31) extends the session and sets sine die "at 11:59 p.m. on Wednesday,
  April 15, 2026".

OPEN-759 (read 2026-11-22): 20093E, the 2009 Third Extraordinary Session, ended "2013-06-27",
breaking the rule. The legislature's site gives no sine die date for it; every floor action in
its bill histories (billstatus.ls.state.ms.us/20093E/pdf/history/) is dated 07/10/2009, the
House calendar's "1st LEGISLATIVE DAY", so it ends 2009-07-10, the last day the chambers met
(Ramon 2026-11-22, "Fix it to last action"). The Senate President's 07/13 signing of HB 1 and
HB 2 is not counted as a sitting.

OPEN-792 (read 2026-11-23): 20261E, the 2026 First Extraordinary Session, was stored as starting
"2026-07-14", the day Governor Reeves issued the call, not the day the Legislature met under
it. The call convened it "tomorrow, July 15, at 3pm" (the Governor's statement of 2026-07-14, as reported by
WLBT/WLOX that day). The legislature's own record agrees: the first Daily Action Report
(20261E/pdf/list_dar.htm, 07152026.xml) carries the House and Senate roll calls of 07/15/2026,
there is no report for 07/14, and the House and Senate calendars for July 16
(20261E/pdf/misc/h_cal.htm, s_cal.htm) call it the "2nd CALENDAR DAY". The end stays 2026-07-17.

The session list is read from the package's source, as test_session_classification.py does:
importing the ms package needs DDP's openstates-core.
"""
import ast
import os
from datetime import date

import pytest

INIT = os.path.join(os.path.dirname(__file__), "..", "scrapers", "ms", "__init__.py")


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


def _sessions():
    tree = ast.parse(open(INIT).read())
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", None) == "legislative_sessions"
        ):
            return _literal_sessions(tree, node)
    raise AssertionError("ms has no legislative_sessions")


SESSIONS = _sessions()
IDS = [s["identifier"] for s in SESSIONS]


def _year(session):
    year = session["identifier"][:4]
    assert year.isdigit()
    return int(year)


@pytest.mark.parametrize("session", SESSIONS, ids=IDS)
def test_start_falls_in_the_identifiers_year_and_precedes_end(session):
    start = date.fromisoformat(session["start_date"])
    assert start.year == _year(session)
    assert start <= date.fromisoformat(session["end_date"])


@pytest.mark.parametrize("session", SESSIONS, ids=IDS)
def test_end_falls_in_the_identifiers_year(session):
    assert date.fromisoformat(session["end_date"]).year == _year(session)


def test_2026_regular_session_dates_are_the_legislatures():
    session = next(s for s in SESSIONS if s["identifier"] == "2026")
    assert (session["start_date"], session["end_date"]) == ("2026-01-06", "2026-04-15")


def test_2009_third_extraordinary_session_ends_on_its_last_floor_day():
    session = next(s for s in SESSIONS if s["identifier"] == "20093E")
    assert (session["start_date"], session["end_date"]) == ("2009-07-10", "2009-07-10")


def test_2026_first_extraordinary_session_starts_the_day_it_convened():
    session = next(s for s in SESSIONS if s["identifier"] == "20261E")
    assert (session["start_date"], session["end_date"]) == ("2026-07-15", "2026-07-17")


# OPEN-1410: a special session is its own session, so its dates should not sit inside another
# session's. These five pairs (found 2026-12-08) overlap in the stored dates. Reading the
# legislature's own record (billstatus.ls.state.ms.us/<session>/pdf/list_dar.htm, 9 pages read
# 2026-12-08) did not settle which date is official: each Daily Action Report calendar links
# every day of the month, so it shows when a session's page opens, not when the session closed.
# The dates are therefore left as stored and the pairs are named here for Ramon's decision on
# the PR. Any new overlap, or a named pair that stops overlapping, fails the test.
KNOWN_OVERLAPS = {
    ("2010", "20101E"),
    ("2014", "20141E"),
    ("2016", "20161E"),
    ("2024", "20241E"),
    ("2024", "20242E"),
}


def _overlapping_pairs():
    pairs = set()
    for i, a in enumerate(SESSIONS):
        for b in SESSIONS[i + 1 :]:
            if a["start_date"] <= b["end_date"] and b["start_date"] <= a["end_date"]:
                pairs.add(tuple(sorted((a["identifier"], b["identifier"]))))
    return pairs


def test_no_session_overlaps_another_except_the_named_pairs():
    assert _overlapping_pairs() == {tuple(sorted(p)) for p in KNOWN_OVERLAPS}


def test_2024_and_2010_special_sessions_carry_the_legislatures_dates():
    # OPEN-1410: 20241E and 20242E each sat one Thursday (House weekly summaries, weeks of
    # 2024-01-15 and 2024-01-22); 20101E's last sitting was 2010-04-23 (HB1 history).
    expected = {
        "20241E": ("2024-01-18", "2024-01-18"),
        "20242E": ("2024-01-25", "2024-01-25"),
        "20101E": ("2010-04-22", "2010-04-23"),
    }
    by_id = {s["identifier"]: s for s in SESSIONS}
    for identifier, dates in expected.items():
        assert (by_id[identifier]["start_date"], by_id[identifier]["end_date"]) == dates


def test_2026_second_extraordinary_session_ends_on_its_last_day_of_chamber_activity():
    # OPEN-669: billstatus.lbo.ms.gov/sessions/20262E/daily-actions (read 2026-12-16 by Onboard
    # New States): actions or attendance on Dec 2, 3 and 4 (HB 1 and SB 2001 enrolled on Dec 4),
    # "No actions or attendance" on Dec 5, and no adjournment date stated anywhere.
    session = next(s for s in SESSIONS if s["identifier"] == "20262E")
    assert (session["start_date"], session["end_date"]) == ("2026-12-02", "2026-12-04")


def test_2026_third_extraordinary_session_is_modelled_and_starts_after_the_second_ends():
    # OPEN-669: 20263E (first actions 12/09/2026) is already in the list; it must not overlap 20262E.
    by_id = {s["identifier"]: s for s in SESSIONS}
    assert by_id["20263E"]["classification"] == "special"
    assert by_id["20263E"]["start_date"] > by_id["20262E"]["end_date"]
