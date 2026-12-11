"""OPEN-1145: New York's Senate roll calls are labelled by the "ny" block of
scrapers/config/motion_classification.yaml.

tests/fixtures/ny_open1145/motion_texts.json is the v110 probe sample (3 bills, 5 roll calls, all Senate; prod's read
of 2026-12-01, notes/ops-handoff): each motion text as the scraper stored it, with the label it was stored with
(passage for all five, which was wrong for the three committee votes). OPEN-1439: the Assembly side goes through the
same block; its real heading ("Assembly Vote", read from nyassembly.gov 2026-12-09) is tested below.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from ny.bills import NYBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

with open(
    os.path.join(
        os.path.dirname(__file__), "fixtures", "ny_open1145", "motion_texts.json"
    )
) as fh:
    SAMPLE = json.load(fh)


def test_the_sample_is_the_whole_read():
    assert len(SAMPLE) == 5 and {r["chamber"] for r in SAMPLE} == {"upper"}


def test_a_sample_floor_vote_is_passage_and_a_committee_vote_is_committee_passage():
    for row in SAMPLE:
        expected = (
            ["passage"] if row["motion_text"] == "Floor Vote" else ["committee-passage"]
        )
        assert classify_motion("ny", row["motion_text"]) == expected, row


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Floor Vote", ["passage"]),
        ("Floor Vote - Version: A", ["passage"]),
        # OPEN-1439: the Assembly page's real heading, and the second vote on one bill
        ("Assembly Vote", ["passage"]),
        ("Assembly Vote - Vote 2", ["passage"]),
        ("Health Vote", ["committee-passage"]),
        ("Civil Service And Pensions Vote", ["committee-passage"]),
        ("Health Vote - Version: B", ["committee-passage"]),
        ("Codes Vote - Version: A", ["committee-passage"]),
        # a text the scraper does not build stays unlabelled, never passage
        ("Third Reading", []),
        ("Floor Vote of the Assembly extra", []),
        ("Vote", []),
        ("Motion:Third Reading", []),
        ("Assembly Vote extra", []),
        ("", []),
    ],
)
def test_the_ny_wordings(text, expected):
    assert classify_motion("ny", text) == expected


def _vote_data(vote_type, committee=None, version=""):
    data = {
        "voteDate": "2025-03-03",
        "voteType": vote_type,
        "version": version,
        "memberVotes": {"items": {"AYE": {"items": [{"fullName": "A B"}]}}},
    }
    if committee:
        data["committee"] = {"name": committee}
    return data


@pytest.mark.parametrize(
    "vote_type,committee,version,expected",
    [
        ("FLOOR", None, "", ["passage"]),
        ("FLOOR", None, "A", ["passage"]),
        ("COMMITTEE", "Health", "", ["committee-passage"]),
        ("COMMITTEE", "Civil Service And Pensions", "B", ["committee-passage"]),
    ],
)
def test_the_scraper_labels_the_roll_call_it_builds(
    vote_type, committee, version, expected
):
    s = NYBillScraper.__new__(NYBillScraper)
    bill = Bill("S 11", legislative_session="2025-2026", title="t")
    vote = s._parse_senate_votes(
        _vote_data(vote_type, committee, version), bill, "http://x/y"
    )
    assert vote.motion_classification == expected


# OPEN-1610: passage only on an S or A bill; a resolution's floor vote is not passage
@pytest.mark.parametrize(
    "identifier,expected",
    [
        ("S 11", ["passage"]),
        ("S1234A", ["passage"]),
        ("A 1234", ["passage"]),
        ("A1234B", ["passage"]),
        ("J 100", []),
        ("K 17", []),
        ("R 55", []),
        ("E 3", []),
        ("B 438", []),
        ("C 151", []),
        ("", []),
    ],
)
def test_passage_only_on_an_s_or_a_bill(identifier, expected):
    s = NYBillScraper.__new__(NYBillScraper)
    bill = Bill(identifier or "X 1", legislative_session="2025-2026", title="t")
    bill.identifier = identifier
    vote = s._parse_senate_votes(_vote_data("FLOOR"), bill, "http://x/y")
    assert vote.motion_classification == expected


@pytest.mark.parametrize("identifier", ["R 55", "C 151", "E 3"])
def test_a_resolutions_committee_vote_keeps_its_label(identifier):
    s = NYBillScraper.__new__(NYBillScraper)
    bill = Bill("S 1", legislative_session="2025-2026", title="t")
    bill.identifier = identifier
    vote = s._parse_senate_votes(_vote_data("COMMITTEE", "Rules"), bill, "http://x/y")
    assert vote.motion_classification == ["committee-passage"]
