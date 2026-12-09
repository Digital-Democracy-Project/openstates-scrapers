"""OPEN-1463: the 195th General Court (2027-2028) is in Massachusetts' session list.

Without the row, MA's first 2027 run collects nothing (the 194th ended 2026-07-31) and LegBot has no MA work.
The start, 2027-01-06, is the first Wednesday of January 2027; the end, 2028-07-31, is the joint-rule bound
(formal sessions end 31 July of the second year), not a date read from the legislature. The list is read from
the package's source: importing it needs DDP's openstates-core.
"""
import ast
import datetime
import os

INIT = os.path.join(os.path.dirname(__file__), "..", "scrapers", "ma", "__init__.py")
BILLS = os.path.join(os.path.dirname(__file__), "..", "scrapers", "ma", "bills.py")


def _tree():
    with open(INIT) as f:
        return ast.parse(f.read())


def _rows():
    for n in ast.walk(_tree()):
        if isinstance(n, ast.Assign) and any(
            getattr(t, "id", None) == "legislative_sessions" for t in n.targets
        ):
            return [
                {
                    k.value: v
                    for k, v in zip(d.keys, d.values)
                    if isinstance(k, ast.Constant)
                }
                for d in n.value.elts
            ]
    raise AssertionError("ma has no legislative_sessions")


def _consts():
    return {
        t.id: n.value.value
        for n in ast.walk(_tree())
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
        for t in n.targets
        if isinstance(t, ast.Name)
    }


def _row(identifier):
    (row,) = [r for r in _rows() if r["identifier"].value == identifier]
    return row


def test_the_195th_row_is_listed_and_regular():
    row = _row("195th")
    assert row["_scraped_name"].value == "195th"
    assert row["name"].value == "195th Legislature (2027-2028)"
    assert row["classification"].value == "primary"
    assert row["end_date"].value == "2028-07-31"


def test_the_195th_starts_on_the_first_wednesday_of_january_2027():
    start = _consts()["SESSION_195_START"]
    assert start == "2027-01-06"
    day = datetime.date.fromisoformat(start)
    assert day.weekday() == 2 and day.month == 1 and day.day <= 7
    assert ast.unparse(_row("195th")["start_date"]) == "SESSION_195_START"


def test_the_195th_is_switched_on_by_its_start_date_only():
    (flag,) = [
        n.value
        for n in ast.walk(_tree())
        if isinstance(n, ast.Assign)
        and any(getattr(t, "id", None) == "SESSION_195_STARTED" for t in n.targets)
    ]
    assert ast.unparse(flag) == "scrapable_from(SESSION_195_START)"
    assert ast.unparse(_row("195th")["active"]) == "SESSION_195_STARTED"


def test_the_194th_is_unchanged():
    row = _row("194th")
    assert row["start_date"].value == "2025-01-01"
    assert row["end_date"].value == "2026-07-31"
    assert row["active"].value is True


def test_the_hard_coded_fallback_list_ends_with_the_195th():
    for n in ast.walk(_tree()):
        if (
            isinstance(n, ast.FunctionDef)
            and n.name == "get_fallback_hardcoded_sessions"
        ):
            lst = [
                e.value
                for a in ast.walk(n)
                if isinstance(a, ast.Assign)
                for e in getattr(a.value, "elts", [])
            ]
            assert lst[-2:] == ["194th", "195th"]
            return
    raise AssertionError("no fallback list")


def test_bill_urls_take_the_general_court_number_from_the_session_name():
    with open(BILLS) as f:
        src = f.read()
    assert "replace_non_digits(session)" in src
    assert "Bills/194" not in src.replace("/Bills/194/S2957", "")
