"""OPEN-1177: Colorado's session dates.

A Voatz poll expires on a session's end date and api-v3 counts a session as current from its start date, so a
wrong date matters. The list is read from scrapers/co/__init__.py's source (importing the co package needs DDP's
openstates-core, which this test image lacks), the same way tests/test_2027_session_dates.py reads its sessions.

The pinned dates are the ones read on 2026-12-10 from the legislature's own PDFs (saved by the Fargate probe,
`--save-pages`, run `probe-co-20261210`; addresses under https://content.leg.colorado.gov/sites/default/files/):
* 2020B  2020b-senate-cumulative-journal-accessible.pdf: 1st Legislative Day Monday 2020-11-30, adjourned sine die
  Wednesday 2020-12-02.
* 2021A  2021-senate-final-status-sheet-accessible.pdf: "FIRST REGULAR SESSION - June, 2021"; bills introduced from
  2021-01-13; last floor actions 6/7 and 6/8. The sheet states NO sine die date: 2021-06-08 rests on those last
  floor actions and on the public record named on OPEN-1177 (comment 26326: the Governor's statement, the Digest of
  enacted measures; search-result level, not opened by us). The year (2021, not 2022) is what the sheet proves.
* 2023B  2023b-senate-cumulative-journal-accessible.pdf: 1st Legislative Day Friday 2023-11-17, adjourned sine die
  Monday 2023-11-20.
* 2024B  2024b-senate-cumulative-journal-accessible.pdf: Second Extraordinary Session; 1st Legislative Day Monday
  2024-08-26, adjourned sine die Thursday 2024-08-29.
* 2025B  2025b-senate-cumulative-journal-accessible.pdf: 1st Legislative Day Thursday 2025-08-21 (six legislative
  days), adjourned sine die Tuesday 2025-08-26.
The other sessions' dates were not checked against an official page.
"""
import ast
import datetime
import os

import pytest

CO_INIT = os.path.join(os.path.dirname(__file__), "..", "scrapers", "co", "__init__.py")


def _all_rows():
    tree = ast.parse(open(CO_INIT).read())
    rows = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            values = dict(zip(keys, node.values))
            if "identifier" in values:
                rows.append(
                    {
                        k: v.value
                        for k, v in values.items()
                        if isinstance(v, ast.Constant)
                    }
                )
    return rows


# 2027A computes its start and end from the date it becomes active (OPEN-1455); every other row has plain dates.
COMPUTED_DATES = {"2027A"}


def _sessions():
    return [s for s in _all_rows() if s["identifier"] not in COMPUTED_DATES]


def test_every_row_but_the_computed_one_has_two_plain_iso_dates():
    # a row that loses a date, or whose date turns into an expression, must fail here, not drop out of the checks below
    for row in _all_rows():
        if row["identifier"] in COMPUTED_DATES:
            continue
        for key in ("start_date", "end_date"):
            assert isinstance(row.get(key), str), (row["identifier"], key)
            datetime.date.fromisoformat(row[key])


def _by_id():
    return {s["identifier"]: s for s in _sessions()}


def test_the_list_was_read():
    ids = _by_id()
    assert {"2020B", "2021A", "2023B", "2024B", "2025B", "2026A"} <= set(ids)


def test_no_colorado_session_ends_before_it_starts():
    bad = [s["identifier"] for s in _sessions() if s["end_date"] < s["start_date"]]
    assert bad == []


def test_no_colorado_session_overlaps_the_next_one():
    ordered = sorted(_sessions(), key=lambda s: (s["start_date"], s["end_date"]))
    overlaps = [
        (a["identifier"], b["identifier"])
        for a, b in zip(ordered, ordered[1:])
        if b["start_date"] <= a["end_date"]
    ]
    assert overlaps == []


@pytest.mark.parametrize(
    "identifier,start,end",
    [
        ("2020B", "2020-11-30", "2020-12-02"),
        ("2021A", "2021-01-13", "2021-06-08"),
        ("2023B", "2023-11-17", "2023-11-20"),
        ("2024B", "2024-08-26", "2024-08-29"),
        ("2025B", "2025-08-21", "2025-08-26"),
    ],
)
def test_the_dates_read_from_the_legislatures_own_pdfs(identifier, start, end):
    session = _by_id()[identifier]
    assert (session["start_date"], session["end_date"]) == (start, end)


def test_the_2024_special_session_is_the_second_one_as_the_journal_names_it():
    assert _by_id()["2024B"]["name"] == "2024 Second Extraordinary Session"


@pytest.mark.parametrize("identifier", ["2020B", "2023B", "2024B", "2025B"])
def test_special_sessions_stay_special(identifier):
    assert _by_id()[identifier]["classification"] == "special"
