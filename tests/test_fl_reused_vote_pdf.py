"""OPEN-1365: flsenate.gov reuses a Senate vote file name, so a bill-page row can point at another day's vote.

SB 7040 (2026): the page lists the 2/11 01:26 PM Third Reading (29-10) and the 3/13 02:39 PM Returning Messages
(29-7), both linking SenateVote_s07040__011.PDF. The file now holds only the 3/13 vote, so the 2/11 row was
stored as "Returning Messages 29-7-3" -- a second, wrong copy -- and the real Third Reading is gone from the site.
The fixtures are the text of the real PDFs fetched 2026-12-07.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

from fl.bills import FloorVote, _vote_pdf_stamp_matches_table_row  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "fl")
FEB = "2026-02-11T01:26:00-05:00"
MAR = "2026-03-13T02:39:00-04:00"


def _run(fixture, date, chamber):
    page = FloorVote.__new__(FloorVote)
    page.text = open(os.path.join(FIX, fixture)).read()
    page.input = {"date": date, "chamber": chamber, "bill": Bill("SB 7040", "2026", "t", chamber="upper")}
    page.source = types.SimpleNamespace(url="https://flsenate.gov/x/" + fixture)
    warnings = []
    page.logger = types.SimpleNamespace(warning=warnings.append, info=lambda *a: None)
    return list(page.process_page()), warnings


def test_the_reused_file_read_for_the_february_row_is_skipped_with_a_warning():
    votes, warnings = _run("SenateVote_s07040__011.txt", FEB, "upper")
    assert votes == []
    assert len(warnings) == 1 and "OPEN-1365" in warnings[0]


def test_the_same_file_read_for_its_own_march_row_is_kept():
    votes, warnings = _run("SenateVote_s07040__011.txt", MAR, "upper")
    assert [(v.start_date, v.motion_text) for v in votes] == [(MAR, "Returning Messages")]
    assert warnings == []


def test_the_neighbouring_february_vote_whose_file_is_intact_is_kept():
    votes, _ = _run("SenateVote_s07040__010.txt", "2026-02-11T01:02:00-05:00", "upper")
    assert len(votes) == 1 and votes[0].motion_text.startswith("Motion to read Third Time")


def test_a_house_vote_with_the_matching_stamp_is_kept():
    votes, _ = _run("HouseVote_s07040__734.txt", "2026-03-09T02:32:00-04:00", "lower")
    assert len(votes) == 1


@pytest.mark.parametrize(
    "header,row,expected",
    [
        ("Date: 02/11/2026\nTime: 01:26 PM", FEB, True),  # row time has AM/PM dropped
        ("Date: 02/11/2026\nTime: 01:26 AM", FEB, True),
        ("Date: 02/11/2026\nTime: 01:27 PM", FEB, False),
        ("Date: 02/12/2026\nTime: 01:26 PM", FEB, False),
        ("no stamp here", FEB, True),  # unreadable header: never drop a vote
        ("Date: 02/11/2026\nTime: 01:26 PM", None, True),
    ],
)
def test_stamp_comparison(header, row, expected):
    assert _vote_pdf_stamp_matches_table_row(header, row) is expected
