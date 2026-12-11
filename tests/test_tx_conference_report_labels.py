"""OPEN-1611: Texas labels a chamber's vote on a conference committee report, and does not label a concurrence or a resolution.

The owner (2026-12-11): a full chamber's ADOPTION and its REFUSAL of a conference committee report both count as that
chamber's vote on the bill (passage; the refusal keeps result fail); a concurrence in the other chamber's amendments is a vote on
the amendment and never counts; Texas counts bills (HB, SB) and constitutional amendments (HJR, SJR) only.

The journal sentences are public text of the 89th Legislature, second called session, House Journal day 10 (2025-09-02;
SB 10 refused 60-71, 1 present) and day 18 (SB 5 adopted). The journal pages were not saved as fixtures: the rows are
built from those sentences in the paragraph shape the scanners read.
"""
import collections
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from classify_motion import classify_motion  # noqa: E402
from tx.votes import TXVoteScraper, identify_classification  # noqa: E402

URL = "https://journals.house.texas.gov/HJRNL/892/HTML/89C2DAY10FINAL.HTM"


class _Resp:
    def __init__(self, text):
        self.text = text


def para(text):
    return f'<div class="textpara">{text}</div><br>'


def house_day(*paragraphs):
    paragraphs = ("The House met at 10 a.m. Tuesday, September 2, 2025",) + paragraphs
    paragraphs = paragraphs + ("The House adjourned.",)
    return "<html><body>" + "".join(para(p) for p in paragraphs) + "</body></html>"


def scrape(html):
    scraper = TXVoteScraper.__new__(TXVoteScraper)
    scraper._seen_vote_keys = set()
    scraper._senate_members = []
    scraper._journal_votes_numbered = collections.Counter()
    scraper.logger = logging.getLogger("tx-test")
    scraper.get = lambda url: _Resp(html)
    scraper.get_session_start_date_string = lambda session: "2025-08-15"
    return list(scraper.scrape_journal(URL, "lower", "892", "89C2"))


def test_a_refused_conference_report_gets_the_adoption_text_and_passage_with_result_fail():
    # the paragraph two before the vote does NOT say "moved to ...": only the vote sentence names the motion
    events = scrape(
        house_day(
            "<b>CONFERENCE COMMITTEE REPORT ON SB 10</b>",
            "The report was read and discussed.",
            "The motion to adopt the conference committee report on SB&nbsp;10 was lost by (Record 139): "
            "60 Yeas, 71 Nays, 1 Present, not voting.",
            "Yeas &#x2014; Alders; Allen.",
        )
    )
    assert len(events) == 1
    assert events[0].motion_text == "adopt the conference committee report on SB 10."
    assert events[0].result == "fail"
    assert events[0].motion_classification == ["passage"]


def test_an_adopted_conference_report_is_passage_with_result_pass():
    events = scrape(
        house_day(
            "<b>CONFERENCE COMMITTEE REPORT ON SB 5</b>",
            "Representative Meyer moved to adopt the conference committee report on SB 5.",
            "The motion to adopt the conference committee report on SB 5 prevailed by (Record 150): "
            "129 Yeas, 0 Nays, 1 Present, not voting.",
            "Yeas &#x2014; Alders; Allen.",
        )
    )
    assert [e.motion_text for e in events] == [
        "adopt the conference committee report on SB 5."
    ]
    assert events[0].result == "pass"
    assert events[0].motion_classification == ["passage"]


def test_a_concurrence_vote_is_not_passage():
    events = scrape(
        house_day(
            "<b>SB 8</b>",
            "Representative Meyer moved to concur in the House amendment to SB 8.",
            "The motion to concur prevailed by (Record 160): 120 Yeas, 10 Nays, 1 Present, not voting.",
            "Yeas &#x2014; Alders; Allen.",
        )
    )
    assert len(events) == 1
    assert events[0].motion_classification == []


@pytest.mark.parametrize(
    "text",
    [
        "concur in the House amendment to SB 8.",
        "concur in the senate amendments to HB 20.",
        "concur in the House amendments to the conference committee report on SB 5.",
        "request the appointment of a conference committee on SB 5.",
        "other",
    ],
)
def test_concurrence_and_other_conference_motions_are_not_passage(text):
    assert classify_motion("tx", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "adopt the conference committee report on SB 5.",
        "adopt the conference committee report on SB 10.",
        "adopt the conference committee report on HB 2.",
    ],
)
def test_conference_report_adoption_is_passage(text):
    assert classify_motion("tx", text) == ["passage"]


@pytest.mark.parametrize(
    "bill_id,expected",
    [
        ("HB 8", ["passage"]),
        ("SB 5", ["passage"]),
        ("HJR 1", ["passage"]),
        ("SJR 35", ["passage"]),
        ("CSHB 20", ["passage"]),
        ("HCR 13", []),
        ("SCR 4", []),
        ("HR 128", []),
        ("SR 85", []),
        (None, []),
        ("", []),
        ("HB", []),
    ],
)
def test_only_bills_and_constitutional_amendments_are_passage(bill_id, expected):
    assert identify_classification("passage", True, bill_id) == expected
    assert identify_classification("final passage", False, bill_id) == expected


def test_a_resolution_keeps_its_third_reading_marker():
    assert identify_classification(
        "placed on its third reading and final passage", True, "HR 1"
    ) == ["reading-3"]
