"""OPEN-1326: Tennessee's roll calls are labelled by the "tn" block of scrapers/config/motion_classification.yaml.

The scraper labelled every roll call "passage" (102 of 102 in the v113 probe sample, dev-probe-tn-20261201-v113, 20 bills of
the special session 114S1; the prod agent's read, ddp-open-states ops-handoff 28fc24d, 2026-12-06). That read quotes the
first 90 characters of the motion wordings; the texts below are written from those quotes (a full wording is longer, with the
committee's full name and the date) and from the page shape the scraper already parses, not copied from the saved sample
(S3, read by the prod agent only). The regular session 114's wording has not been sampled.
"""
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import KNOWN_JURISDICTIONS, classify_motion  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from tn.bills import TNBillScraper  # noqa: E402

COMMITTEE = [
    "House Calendar & Rules Committee of Extraordinary Session: Rec. for pass; ref to Calendar",
    "House Finance, Ways, and Means Committee of Extraordinary Session: Rec. for pass; ref to Calendar",
    "Senate State & Local Government Committee of Extraordinary Session: Recommended for passage, refer to Calendar and Rules",
    "Senate Finance, Ways and Means Committee of Extraordinary Session: Rec. for pass; ref to Calendar",
]
PASSAGE = [
    "FLOOR VOTE: REGULAR CALENDAR - PASSAGE ON THIRD CONSIDERATION",
    "FLOOR VOTE: Third Consideration 1/29/2025 Passed",
    "FLOOR VOTE: REGULAR CALENDAR - PASSAGE ON THIRD CONSIDERATION as Amended Third Consideration 1/29/2025 Passed",
    "Passed on Third Consideration 01/10/2026",
    "FLOOR VOTE: Third Consideration 1/29/2025 Failed",  # a lost passage vote still counts
]
NOT_PASSAGE = [
    "FLOOR VOTE: REGULAR CALENDAR - MOTION TO ADOPT AMENDMENT # 1 BY SMITH",
    "FLOOR VOTE: Motion to Adopt 1/30/2025 Passed",
    "FLOOR VOTE: LAY ON THE TABLE AMENDMENT # 2 1/29/2025",
    "FLOOR VOTE: MOTION TO RECONSIDER THIRD CONSIDERATION 1/29/2025",
    "FLOOR VOTE: AMENDMENT # 3 BY SMITH ADOPTED THIRD CONSIDERATION 1/29/2025",  # constructed: the word "amendment" alone is enough
    "FLOOR VOTE: REGULAR CALENDAR - MOTION TO ADOPT AMENDMENT # 2 BY JONES Passed",  # "Passed" does not make it passage
]


def test_tn_is_a_known_jurisdiction():
    assert "tn" in KNOWN_JURISDICTIONS


def test_committee_recommendations_are_committee_passage():
    for text in COMMITTEE:
        assert classify_motion("tn", text) == ["committee-passage"], text


def test_third_consideration_floor_votes_are_passage():
    for text in PASSAGE:
        assert classify_motion("tn", text) == ["passage"], text


def test_amendment_tabling_and_reconsideration_votes_are_not_labelled():
    for text in NOT_PASSAGE:
        assert classify_motion("tn", text) == [], text


def test_an_unseen_wording_stays_unlabelled():
    assert (
        classify_motion("tn", "FLOOR VOTE: Some Wording Nobody Has Seen 1/29/2025")
        == []
    )
    assert classify_motion("tn", "") == []


SEP = "\xa0" * 10


def panel_text(motion):
    return (
        f"HB6001 by Smith - {motion}{SEP}Ayes...1{SEP}Noes...0{SEP}"
        "Senators voting aye were: Jones -"
    )


def test_the_scraper_labels_each_roll_call_from_its_motion():
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")

    bill = Bill("HB 6001", "114S1", "Taxes")

    for motion, expected in (
        ("Passed on Third Consideration 01/10/2026", ["passage"]),
        ("MOTION TO ADOPT AMENDMENT # 1 BY SMITH 01/09/2026", []),
        (
            "House Finance Committee: Rec. for pass; ref to Calendar 01/08/2026",
            ["committee-passage"],
        ),
    ):
        votes = list(
            scraper.scrape_votes_for_chamber(
                "upper", panel_text(motion), bill, "https://x", set()
            )
        )
        assert [v.motion_classification for v in votes] == [expected], motion
