"""OPEN-1001: South Dakota "Do Pass" is passage only on the floor of the whole House or Senate.

sdlegislature.gov lists committee votes next to floor votes with the same motion text ("Do Pass", "Do Pass
Amended"); only actionLog.FullName tells them apart ("Senate" / "House of Representatives" against "House
Transportation", "Senate State Affairs", "Joint Committee on Appropriations"). The rule is the "sd" block of
scrapers/config/motion_classification.yaml. On the 76 saved pages of OPEN-989 (2026 and 2025 SB 1-10) it moves 30
committee "Do Pass" votes from "passage" to "committee-passage" and leaves the 30 floor ones. Fixtures are the live
API's own pages (tests/fixtures/sd_open989), read 2026-11-29.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from classify_motion import classify_motion  # noqa: E402
from test_sd_vote_location import load, run  # noqa: E402


def label(name):
    votes, scraper = run(load(name))
    assert len(votes) == 1 and not scraper.skipped_votes
    return votes[0]


@pytest.mark.parametrize(
    "name",
    [
        "vote_83102_house_floor_do_pass_amended",  # House floor, Do Pass Amended
        "vote_80560_senate_floor_do_pass",  # Senate floor, Do Pass
        "vote_82049_house_floor_with_conference_id",  # floor vote with a conference id
    ],
)
def test_floor_do_pass_is_passage(name):
    assert label(name).motion_classification == ["passage"]


@pytest.mark.parametrize(
    "name",
    [
        "vote_83029_house_committee_do_pass",  # House Transportation, Do Pass
        "vote_81844_joint_committee_do_pass_amended",  # Joint Committee on Appropriations
    ],
)
def test_committee_do_pass_is_committee_passage(name):
    assert label(name).motion_classification == ["committee-passage"]


def test_failed_committee_do_pass_amended_is_committee_passage():
    # Senate State Affairs, Do Pass Amended, 4-4: the label says what the vote is, the result says it failed
    vote = label("vote_82703_senate_committee_do_pass_amended_failed")
    assert vote.result == "fail"
    assert vote.motion_classification == ["committee-passage"]


def test_concurred_in_amendments_unchanged():
    vote = label("vote_82490_senate_floor_concurred_in_amendments")
    assert vote.motion_classification == ["amendment"]


@pytest.mark.parametrize(
    "name",
    [
        "vote_84613_senate_floor_conference_report_adopted",
        "vote_80619_senate_floor_placed_on_calendar",
        "vote_82837_senate_committee_deferred",  # a committee motion that is not a Do Pass
    ],
)
def test_other_motions_stay_unlabelled(name):
    assert label(name).motion_classification == []


def test_rule_reads_location_not_a_name():
    # the rule is the whole chamber against everything else, no committee or member name listed
    assert classify_motion("sd", "Do Pass", bill_action="Senate: Do Pass") == ["passage"]
    assert classify_motion("sd", "Do Pass", bill_action="House of Representatives: Do Pass") == ["passage"]
    assert classify_motion("sd", "Do Pass", bill_action="House Agriculture and Natural Resources: Do Pass") == ["committee-passage"]
    assert classify_motion("sd", "Do Pass", bill_action="Senate Appropriations: Do Pass") == ["committee-passage"]
    assert classify_motion("sd", "Tabled", bill_action="House Judiciary: Tabled") == []
