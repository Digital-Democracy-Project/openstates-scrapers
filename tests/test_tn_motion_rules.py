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
# OPEN-1552: real Senate wordings of the 114th (govbot, dates and vote counts shortened); "amendment" in them is the
# committee's own report, not an amendment vote, so they are committee-passage, not unlabelled.
COMMITTEE_WITH_AMENDMENT = [
    "SENATE JUDICIARY COMMITTEE: Recommended for passage with amendment/s, refer to Senate Calendar Committee Ayes 8, Nays 0 PNV 1",
    "SENATE JUDICIARY COMMITTEE: Recommended for passage with amendment, refer to Senate Calendar Committee 3/4/2025 Passed",
    "SENATE STATE & LOCAL GOVERNMENT COMMITTEE: Recommended for passage with amendment/s to Finance, Ways & Means Committee Ayes 7, Nays 2, PNV 0",
    "SENATE STATE & LOCAL GOVERNMENT COMMITTEE: Recommended for passage w/amendment, refer to Senate Finance, Ways & Means Committee 3/11/2025 Passed",
]
PASSAGE = [
    "FLOOR VOTE: REGULAR CALENDAR - PASSAGE ON THIRD CONSIDERATION",
    "FLOOR VOTE: Third Consideration 1/29/2025 Passed",
    "FLOOR VOTE: REGULAR CALENDAR - PASSAGE ON THIRD CONSIDERATION as Amended Third Consideration 1/29/2025 Passed",
    "Passed on Third Consideration 01/10/2026",
    "FLOOR VOTE: Third Consideration 1/29/2025 Failed",  # a lost passage vote still counts
    # OPEN-1607: the Senate's consent-calendar roll call on a bill is worded just "Motion to Adopt <date>" (SJR 6003, 32-0)
    "FLOOR VOTE: Motion to Adopt 1/30/2025 Passed",
]
NOT_PASSAGE = [
    # OPEN-1552: "with amendment" outside the committee's "recommended for passage" report is still an amendment wording
    # (constructed; unchanged by the fix: a broader "with amendment" exemption would turn these into passage)
    "FLOOR VOTE: PASSAGE ON THIRD CONSIDERATION WITH AMENDMENT 1/29/2025",
    "FLOOR VOTE: PASSAGE ON THIRD CONSIDERATION W/AMENDMENT 1/29/2025",
    "FLOOR VOTE: REGULAR CALENDAR - MOTION TO ADOPT AMENDMENT # 1 BY SMITH",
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


def test_committee_recommended_with_amendment_is_committee_passage():
    for text in COMMITTEE_WITH_AMENDMENT:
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

    bill = Bill("HB 6001", "114S1", "Taxes", classification="bill")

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


# OPEN-1551. REAL wordings, quoted from govbot's 114th Tennessee roll calls (CAMS replay sheet 2026-12-13; dates shortened to
# the date field govbot keeps): a procedural motion whose text also ends "PASSAGE ON THIRD CONSIDERATION".
PROCEDURAL_THIRD_CONSIDERATION = [
    "FLOOR VOTE: REGULAR CALENDAR REREFER TO COMMITTEE AS AMENDED PASSAGE ON THIRD CONSIDERATION  3/26/2026  Failed",  # SB 0419 House
    "FLOOR VOTE: REGULAR CALENDAR REREFER TO COMMITTEE PASSAGE ON THIRD CONSIDERATION  2/19/2026  Failed",  # HB 1473 House
    "FLOOR VOTE: REGULAR CALENDAR REFER TO COMMITTEE AS AMENDED PASSAGE ON THIRD CONSIDERATION  4/10/2025  Passed",  # HB 0562 House 61-31
    "FLOOR VOTE: REGULAR CALENDAR MOTION TO DEFER AS AMENDED PASSAGE ON THIRD CONSIDERATION  4/21/2026  Failed",  # HB 0397 House
    "FLOOR VOTE: REGULAR CALENDAR MOTION TO DEFER AS AMENDED PASSAGE ON THIRD CONSIDERATION  4/21/2026  Passed",  # HB 2359 House
    "FLOOR VOTE: REGULAR CALENDAR MOTION TO HOLD ON THE DESK AS AMENDED PASSAGE ON THIRD CONSIDERATION  4/21/2026  Failed",  # HB 2359 House
    "FLOOR VOTE: REGULAR CALENDAR MOTION AS AMENDED PASSAGE ON THIRD CONSIDERATION  3/17/2025  Failed",  # HB 0065 House 17-76
    "FLOOR VOTE: Re-Refer to Committee Third Consideration  4/21/2025  Passed",  # HB 0679 Senate
]
# The same bills' real passage votes (the ones that must keep the label).
REAL_PASSAGE = [
    "FLOOR VOTE: REGULAR CALENDAR   AS AMENDED PASSAGE ON THIRD CONSIDERATION  3/17/2025  Passed (1)",  # HB 0065 House 79-11
    "FLOOR VOTE: REGULAR CALENDAR PASSAGE ON THIRD CONSIDERATION  4/23/2026  Passed",
    "FLOOR VOTE: Third Consideration  4/7/2025  Passed",
    "FLOOR VOTE: as Amended Third Consideration  4/22/2026  Failed",
]


def test_a_procedural_motion_on_third_consideration_is_not_passage():
    for text in PROCEDURAL_THIRD_CONSIDERATION:
        assert classify_motion("tn", text) == [], text


def test_the_real_passage_wordings_keep_the_label():
    for text in REAL_PASSAGE:
        assert classify_motion("tn", text) == ["passage"], text


def test_a_committee_report_that_says_refer_is_not_touched():
    # made up from the committee wordings above: "refer to Committee" with no third consideration stays committee-passage
    text = "SENATE JUDICIARY COMMITTEE: Recommended for passage, refer to Committee on Finance 3/4/2025 Passed"
    assert classify_motion("tn", text) == ["committee-passage"]
