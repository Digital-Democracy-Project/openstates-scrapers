"""OPEN-1090: a Utah vote the legislature's own action line records as failed is stored "fail".

HB 596 (2026, House, voteID 1120, 34-37-4) and HB 212 (2026, Senate, voteID 2267, 17-12-0, the re-vote after a motion
to reconsider) were stored "pass" on the replica (2026-11-29) under the action lines "House/ failed" and "Senate/
failed". The tallies, motions and vote ids below are the stored values from that replica. The roll-call page is built
from the real HB 14 page of tests/fixtures/ut_open875 (its header and its three counts replaced): the real header
wording of the HB 596 / HB 212 pages was not read, because no live request was allowed, so each case is run with a
header that says "Passed" and one that says "Failed", and the result must not depend on it.
"""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from ut import Utah  # noqa: E402
from ut.bills import UTBillScraper, vote_result  # noqa: E402

HERE = os.path.dirname(__file__)
REAL_PAGE = os.path.join(HERE, "fixtures", "ut_open875", "svote_HB0014_205S.html")


class _Response:
    def __init__(self, text):
        self.text = text


def page(header, yes, no, other):
    """The real HB 14 roll-call page with its header word and counts replaced and its voter tables emptied."""
    with open(REAL_PAGE, encoding="utf-8") as f:
        text = f.read()
    text = text.replace("- Passed\n 22 - 0 - 7", f"- {header}\n {yes} - {no} - {other}")
    text = re.sub(r"<td>.*?</td>", "", text, flags=re.S)
    text = text.replace("Yeas - 22", f"Yeas - {yes}")
    text = text.replace("Nays - 0", f"Nays - {no}")
    return text.replace("Absent or not voting - 7", f"Absent or not voting - {other}")


def stored(motion, chamber, header, yes, no, other):
    scraper = UTBillScraper(Utah(), "/tmp/")
    scraper.get = lambda url, verify=None: _Response(page(header, yes, no, other))
    bill = Bill("HB 1", legislative_session="2026", chamber="lower", title="t")
    votes = list(
        scraper.parse_html_vote(
            bill, chamber, "2026-03-04", motion, "https://le.utah.gov/x", "1-H"
        )
    )
    assert len(votes) == 1
    return votes[0]


@pytest.mark.parametrize("header", ["Passed", "Failed"])
@pytest.mark.parametrize(
    "motion,chamber,yes,no,other",
    [
        ("House/ failed", "lower", 34, 37, 4),  # HB 596
        (
            "Senate/ failed",
            "upper",
            17,
            12,
            0,
        ),  # HB 212: yes beats no, a higher threshold applies
    ],
)
def test_a_vote_the_action_line_records_as_failed_is_fail(
    header, motion, chamber, yes, no, other
):
    assert stored(motion, chamber, header, yes, no, other).result == "fail"


def test_a_normal_passed_vote_stays_pass():
    vote = stored("House/ passed 3rd reading", "lower", "Passed", 52, 20, 3)
    assert vote.result == "pass"


def test_a_pass_on_a_tally_where_yes_does_not_beat_no_is_not_kept():
    assert vote_result("House/ passed 3rd reading", 34, 37, True) == "fail"
    assert vote_result("House/ passed 3rd reading", 30, 30, True) == "fail"


def test_the_page_wording_still_decides_when_the_line_does_not_say_failed():
    assert vote_result("House/ concurs with Senate amendment", 40, 30, False) == "fail"
    assert vote_result("House/ concurs with Senate amendment", 40, 30, True) == "pass"
    assert vote_result("House/ concurs with Senate amendment", 40, 30) == "pass"


def test_other_stated_failures_are_fail():
    assert vote_result("House/ substitute adoption failed", 40, 30) == "fail"


def test_a_line_that_only_mentions_failed_inside_is_not_a_stated_failure():
    assert vote_result("House/ passed; failed amendment noted", 40, 30) == "pass"
