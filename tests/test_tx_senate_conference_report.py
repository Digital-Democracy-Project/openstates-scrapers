"""OPEN-1664: the Texas Senate's adoption of a conference committee report is passage, in the Senate's own words.

The owner (2026-12-11) counts a chamber's adoption of a conference committee report as that chamber's vote on the bill
(OPEN-1611). The House prints "The motion to adopt the conference committee report on SB 5 prevailed by (Record 150): ..."; the
Senate journal prints no Record numbers and no "motion to adopt" words. The sentences below are the real wording of the Senate
Journal, 89th Legislature, second called session, 2025-09-03 (89S2SJ09-03-F), as the prod agent read it on 2026-12-13
(notes/ops-handoff a466ffde). The journal page was not saved as a fixture: the paragraphs are built from those sentences in the
shape the scanners read.
"""
import collections
import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from tx.votes import TXVoteScraper  # noqa: E402

URL = "https://journals.senate.texas.gov/SJRNL/892/HTML/89S2SJ09-03-F.HTM"

OPENING = "The Senate met at 10 a.m. Wednesday, September 3, 2025"
HEADING = "CONFERENCE COMMITTEE REPORT ON SENATE BILL 5 ADOPTED."
CALLED = (
    "Senator Huffman called from the President's table the Conference Committee Report on SB 5. "
    "The Conference Committee Report was filed with the Senate on Wednesday, September 3, 2025."
)
ADOPTED = (
    "On motion of Senator Huffman, the Conference Committee Report was adopted by the following vote: "
    "Yeas 26, Nays 0."
)
ABSENT = "Absent-excused: Birdwell, Eckhardt, Gutierrez, West."


class _Resp:
    def __init__(self, text):
        self.text = text


def para(text):
    return f'<div class="textpara">{text}</div><br>'


def scrape(*paragraphs):
    html = (
        "<html><body>"
        + "".join(para(p) for p in (OPENING,) + paragraphs + ("The Senate adjourned.",))
        + "</body></html>"
    )
    scraper = TXVoteScraper.__new__(TXVoteScraper)
    scraper._seen_vote_keys = set()
    scraper._senate_members = []
    scraper._journal_votes_numbered = collections.Counter()
    scraper.logger = logging.getLogger("tx-test")
    scraper.get = lambda url: _Resp(html)
    scraper.get_session_start_date_string = lambda session: "2025-08-15"
    return list(scraper.scrape_journal(URL, "upper", "892", "89S2"))


def rows(events):
    return [
        (
            json.loads(e.bill.lstrip("~"))["identifier"],
            e.motion_text,
            e.motion_classification,
            e.result,
            next(c["value"] for c in e.counts if c["option"] == "yes"),
            next(c["value"] for c in e.counts if c["option"] == "no"),
        )
        for e in events
    ]


def test_the_senate_adoption_of_sb_5s_conference_report_is_passage_26_0():
    events = scrape(HEADING, CALLED, ADOPTED, ABSENT)
    assert rows(events) == [
        (
            "SB 5",
            "adopt the conference committee report on SB 5.",
            ["passage"],
            "pass",
            26,
            0,
        )
    ]


def test_the_other_26_0_senate_votes_of_that_day_keep_their_labels():
    # the same page: a suspension for CSHB 20 (26-0) and CSHB 20's third reading (26-0) are not the SB 5 conference vote
    events = scrape(
        "COMMITTEE SUBSTITUTE HOUSE BILL 20 ON THIRD READING",
        "The motion prevailed by the following vote: Yeas 26, Nays 0.",
        "The bill was read third time and was passed by the following vote: Yeas 26, Nays 0.",
    )
    assert [(r[1], r[2]) for r in rows(events)] == [
        ("other", []),
        ("final passage", ["passage"]),
    ]


def test_a_sentence_that_does_not_say_the_report_was_adopted_is_not_read_as_one():
    events = scrape(
        HEADING,
        CALLED,
        "On motion of Senator Huffman, the Conference Committee Report was not adopted by the following vote: Yeas 4, Nays 26.",
    )
    assert [(r[1], r[2]) for r in rows(events)] == [("other", [])]
