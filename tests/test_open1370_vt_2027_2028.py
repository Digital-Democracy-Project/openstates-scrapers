"""OPEN-1370: Vermont's 2027-2028 session is in the fork's list, dated, regular and NOT active.

The start is the legislature's own ("First Day of Session January 6, 2027"); the end is a PLACEHOLDER labelled in the
package source. The list is read from the package source, as test_open1266_2027_sessions.py does.
"""
import ast
import datetime
import os

SOURCE = os.path.join(os.path.dirname(__file__), "..", "scrapers", "vt", "__init__.py")


def _sessions():
    source = open(SOURCE).read()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", None) == "legislative_sessions"
        ):
            return ast.literal_eval(node.value), source
    raise AssertionError("vt has no legislative_sessions")


def test_2027_2028_dates_and_inactive():
    sessions, source = _sessions()
    (s,) = [s for s in sessions if s["identifier"] == "2027-2028"]
    assert (s["start_date"], s["end_date"], s["classification"]) == (
        "2027-01-06",
        "2028-05-12",
        "primary",
    )
    assert s["_scraped_name"] == "2027-2028 Session"
    assert s["name"] == "2027-2028 Regular Session"
    assert datetime.date.fromisoformat(s["start_date"]) < datetime.date.fromisoformat(
        s["end_date"]
    )
    assert s["active"] is False, "switch on at the start date, in its own PR"
    # the comment block directly above THIS row must flag the end as a PLACEHOLDER and name OPEN-1370
    head = source[: source.index('"_scraped_name": "2027-2028 Session"')]
    comment = head[head.rindex("OPEN-1370") :]
    assert "PLACEHOLDER" in comment and "2028-05-12" in comment


def test_2025_2026_row_untouched_and_still_the_active_one():
    sessions, _ = _sessions()
    (s,) = [s for s in sessions if s["identifier"] == "2025-2026"]
    assert (s["start_date"], s["end_date"]) == ("2025-01-08", "2026-05-29")
    assert s["active"] is True
    # os-update fails on a jurisdiction with no active session
    assert [x["identifier"] for x in sessions if x.get("active")] == ["2025-2026"]
