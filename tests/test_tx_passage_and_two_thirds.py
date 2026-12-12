"""OPEN-1630 / OPEN-1631: a Texas roll call is a bill's passage only when the journal's own sentence says so, and a joint
resolution (constitutional amendment) that falls short of two thirds is result fail.

The sentences are the real wording the prod agent read in the 89th Legislature, second called session journals
(read-only report, notes/ops-handoff f1f25527, 2025-12-12):
  House day 5, 2025-08-20 (HB 4): Record 28 "The motion in writing was read and prevailed by" 89-49-1, Record 29 "The request was
    not granted by" 52-84-2, Record 30 "HB 4 was passed by (Record 30): 88 Yeas, 52 Nays, 0 Present, not voting."
  House day 8, 2025-08-26: "SB 12 was passed by (Record 87): 85 Yeas, 54 Nays, 1 Present, not voting." and "HJR 1 failed of
    adoption (not receiving the necessary two-thirds vote) by (Record 88): 84 Yeas, 53 Nays, 1 Present, not voting."
  Senate 5th day, 2025-08-22/23 (HB 4): "The motion prevailed by the following vote: Yeas 18, Nays 11." (take up), "Yeas 18,
    Nays 11." (recess), "... prevailed by the following vote: Yeas 18, Nays 8." (previous question) and
    "HB 4 was passed by the following vote: Yeas 18, Nays 11."
The journal pages were not saved: the paragraphs are built from those sentences in the shape the scanners read. The "passed to
engrossment by (Record n)" House sentence and the HJR 1 second-reading roll are INFERRED from the stored record numbers, not read.
"""
import collections
import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from tx.votes import TXVoteScraper, own_vote_motion, short_of_two_thirds  # noqa: E402

HOUSE_URL = "https://journals.house.texas.gov/HJRNL/892/HTML/89C2DAY05FINAL.HTM"
SENATE_URL = "https://journals.senate.texas.gov/SJRNL/892/HTML/89S2SJ08-22-F.HTM"


class _Resp:
    def __init__(self, text):
        self.text = text


def para(text):
    return f'<div class="textpara">{text}</div><br>'


def page(opening, *paragraphs):
    paragraphs = (opening,) + paragraphs + ("The House adjourned.",)
    return "<html><body>" + "".join(para(p) for p in paragraphs) + "</body></html>"


def scrape(html, url, chamber):
    scraper = TXVoteScraper.__new__(TXVoteScraper)
    scraper._seen_vote_keys = set()
    scraper._senate_members = []
    scraper._journal_votes_numbered = collections.Counter()
    scraper.logger = logging.getLogger("tx-test")
    scraper.get = lambda u: _Resp(html)
    scraper.get_session_start_date_string = lambda session: "2025-08-15"
    return list(
        scraper.scrape_journal(
            url, chamber, "892", "89S2" if chamber == "upper" else "89C2"
        )
    )


def house(html_opening, *paragraphs):
    return scrape(page(html_opening, *paragraphs), HOUSE_URL, "lower")


def bill_of(event):
    return json.loads(event.bill.lstrip("~"))["identifier"]


def rows(events):
    return [
        (bill_of(e), e.motion_text, e.motion_classification, e.result)
        + tuple(
            next(c["value"] for c in e.counts if c["option"] == option)
            for option in ("yes", "no")
        )
        for e in events
    ]


def test_house_hb4_has_one_passage_vote_the_record_30_roll_call():
    events = house(
        "The House met at 10 a.m. Wednesday, August 20, 2025",
        "<b>HOUSE BILL 4 ON THIRD READING</b>",
        "The motion in writing was read and prevailed by (Record 28): 89 Yeas, 49 Nays, 1 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
        "The request for extension of speaking time was not granted by (Record 29): 52 Yeas, 84 Nays, 2 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
        "HB 4 was passed by (Record 30): 88 Yeas, 52 Nays, 0 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
    )
    passage = [e for e in events if "passage" in e.motion_classification]
    assert [e.extras["house-rollcall-num"] for e in passage] == ["30"]
    assert (bill_of(passage[0]), passage[0].result) == ("HB 4", "pass")
    # the procedural records stay stored, unlabelled
    assert {e.extras["house-rollcall-num"] for e in events if e not in passage} == {
        "28",
        "29",
    }
    assert all(e.motion_text == "other" for e in events if e not in passage)


def test_a_procedural_vote_with_the_same_counts_does_not_hide_the_passage_vote():
    # same bill, day and 88-52 count: the passage vote used to be dropped as a duplicate of the earlier "passage" text
    events = house(
        "The House met at 10 a.m. Wednesday, August 20, 2025",
        "<b>HOUSE BILL 4 ON THIRD READING</b>",
        "The motion to table prevailed by (Record 25): 88 Yeas, 52 Nays, 0 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
        "HB 4 was passed by (Record 30): 88 Yeas, 52 Nays, 0 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
    )
    assert [
        (e.extras["house-rollcall-num"], e.motion_classification) for e in events
    ] == [
        ("25", []),
        ("30", ["passage"]),
    ]


def test_senate_hb4_has_one_passage_vote():
    events = scrape(
        page(
            "The Senate met at 11 a.m. Friday, August 22, 2025",
            "<b>HOUSE BILL 4 ON THIRD READING</b>",
            "The motion prevailed by the following vote: Yeas 18, Nays 11.",
            "Nays &#x2014; Alvarado.",
            "The motion to recess prevailed by the following vote: Yeas 18, Nays 11.",
            "Nays &#x2014; Alvarado.",
            "The motion to call the previous question prevailed by the following vote: Yeas 18, Nays 8.",
            "Nays &#x2014; Alvarado.",
            "HB 4 was passed by the following vote: Yeas 18, Nays 11.",
            "Nays &#x2014; Alvarado.",
        ),
        SENATE_URL,
        "upper",
    )
    assert [e.motion_classification for e in events] == [[], ["passage"]] or [
        e.motion_classification for e in events
    ] == [[], [], ["passage"]]
    passage = [e for e in events if "passage" in e.motion_classification]
    assert len(passage) == 1
    assert events[-1] is passage[0] and passage[0].result == "pass"
    assert [c["value"] for c in passage[0].counts if c["option"] == "yes"] == [18]


def test_hjr_1_that_fails_two_thirds_is_result_fail_and_sb_12_passage_is_kept():
    events = house(
        "The House met at 10 a.m. Tuesday, August 26, 2025",
        "<b>SENATE BILL 12 ON THIRD READING</b>",
        "SB 12 was passed to engrossment by (Record 79): 85 Yeas, 54 Nays, 1 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
        "<b>HOUSE JOINT RESOLUTION 1 ON THIRD READING</b>",
        "SB 12 was passed by (Record 87): 85 Yeas, 54 Nays, 1 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
        "HJR 1 failed of adoption (not receiving the necessary two-thirds vote) by (Record 88): 84 Yeas, 53 Nays, 1 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
    )
    assert rows(events) == [
        ("SB 12", "passage to engrossment", [], "pass", 85, 54),
        ("SB 12", "passage", ["passage"], "pass", 85, 54),
        ("HJR 1", "passage", ["passage"], "fail", 84, 53),
    ]
    assert [e.extras["house-rollcall-num"] for e in events] == ["79", "87", "88"]


def test_a_joint_resolution_adopted_with_two_thirds_still_passes():
    events = house(
        "The House met at 10 a.m. Tuesday, August 26, 2025",
        "<b>HOUSE JOINT RESOLUTION 2 ON THIRD READING</b>",
        "HJR 2 was adopted by (Record 90): 112 Yeas, 30 Nays, 1 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
    )
    assert rows(events) == [("HJR 2", "passage", ["passage"], "pass", 112, 30)]


@pytest.mark.parametrize(
    "chamber,yeas,short",
    [
        ("lower", 99, True),
        ("lower", 100, False),
        ("lower", 84, True),
        ("lower", 85, True),
        ("upper", 20, True),
        ("upper", 21, False),
    ],
)
def test_two_thirds_boundaries(chamber, yeas, short):
    assert short_of_two_thirds("HJR 1", chamber, yeas, ["passage"]) is short
    assert short_of_two_thirds("SJR 4", chamber, yeas, ["passage"]) is short


def test_two_thirds_never_touches_a_bill_or_a_procedural_vote():
    assert short_of_two_thirds("HB 4", "lower", 70, ["passage"]) is False
    assert short_of_two_thirds("HJR 1", "lower", 70, []) is False
    assert short_of_two_thirds("HCR 1", "lower", 70, ["passage"]) is False


def test_a_joint_resolution_short_of_two_thirds_without_the_failed_wording_is_fail():
    # the sentence says "was adopted" yet 90 of 150 is not two thirds
    events = house(
        "The House met at 10 a.m. Tuesday, August 26, 2025",
        "<b>HOUSE JOINT RESOLUTION 3 ON THIRD READING</b>",
        "HJR 3 was adopted by (Record 91): 90 Yeas, 50 Nays, 1 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
    )
    assert rows(events) == [("HJR 3", "passage", ["passage"], "fail", 90, 50)]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("HB 4 was passed by (Record 30): 88 Yeas, 52 Nays", "passage"),
        ("HB 8, as amended, was passed by (Record 86): 82 Yeas", "passage"),
        ("CSHB 4 was passed by the following vote: Yeas 18, Nays 11.", "passage"),
        (
            "SB 3 was passed to engrossment by (Record 70): 138 Yeas",
            "passage to engrossment",
        ),
        (
            "HJR 1 failed of adoption (not receiving the necessary two-thirds vote) by (Record 88)",
            "passage",
        ),
        ("The motion in writing was read and prevailed by (Record 28)", None),
        ("The request was not granted by (Record 29)", None),
        ("The motion prevailed by the following vote: Yeas 18, Nays 11.", None),
        ("Amendment No. 1 failed of adoption by (Record 2044): 48 Yeas", None),
    ],
)
def test_only_a_sentence_naming_the_bills_own_vote_is_passage(text, expected):
    assert own_vote_motion(text) == expected


def test_an_unreadable_passed_roll_call_is_other_not_passage():
    events = house(
        "The House met at 10 a.m. Wednesday, August 20, 2025",
        "<b>HOUSE BILL 4 ON THIRD READING</b>",
        "The motion to table prevailed by (Record 8): 136 Yeas, 1 Nays, 0 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
    )
    assert rows(events) == [("HB 4", "other", [], "pass", 136, 1)]


def test_the_journals_failed_of_adoption_sentence_decides_even_above_the_member_count():
    # 101 yeas is over 100, but the journal says it failed: the sentence wins (it needs no counting rule)
    events = house(
        "The House met at 10 a.m. Tuesday, August 26, 2025",
        "<b>HOUSE JOINT RESOLUTION 5 ON THIRD READING</b>",
        "HJR 5 failed of adoption (not receiving the necessary two-thirds vote) by (Record 92): 101 Yeas, 40 Nays, 1 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
    )
    assert rows(events) == [("HJR 5", "passage", ["passage"], "fail", 101, 40)]


def test_a_viva_voce_vote_is_passage_only_when_its_sentence_names_the_bills_own_vote():
    # shape from the scanner's own comments: the sentence announcing the vote sits just before "All Members are deemed ..."
    events = house(
        "The House met at 10 a.m. Wednesday, August 20, 2025",
        "<b>HOUSE BILL 5 ON THIRD READING</b>",
        "HB 5 was passed by a viva voce vote.",
        "All Members are deemed to have voted Yea except as follows:",
        "The motion to adjourn prevailed by a viva voce vote.",
        "All Members are deemed to have voted Yea except as follows:",
    )
    assert [(e.motion_text, e.motion_classification) for e in events] == [
        ("passage", ["passage"]),
        ("other", []),
    ]
