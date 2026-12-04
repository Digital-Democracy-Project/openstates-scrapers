"""OPEN-1001: South Dakota "Do Pass" is passage only on the floor of the whole House or Senate.

sdlegislature.gov lists committee votes next to floor votes with the same motion text ("Do Pass", "Do Pass
Amended"); only actionLog.FullName tells them apart ("Senate" / "House of Representatives" against "House
Transportation", "Senate State Affairs", "Joint Committee on Appropriations"). The rule is the "sd" block of
scrapers/config/motion_classification.yaml. On the 76 saved pages of OPEN-989 (2026 and 2025 SB 1-10) it moves 30
committee "Do Pass" votes from "passage" to "committee-passage" and leaves the 30 floor ones. Fixtures are the live
API's own pages (tests/fixtures/sd_open989), read 2026-11-29.

OPEN-1003 adds the whole chamber adopting a conference committee report as "passage" (votes 84613 Senate 34-0 and 84598
House 67-0); a conference committee's own vote (84458, location "3 A") is skipped and is never passage.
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


@pytest.mark.parametrize(
    "name",
    [
        "vote_84613_senate_floor_conference_report_adopted",  # Senate, 34-0
        "vote_84598_house_floor_conference_report_adopted",  # House of Representatives, 67-0
    ],
)
def test_floor_conference_report_adopted_is_passage(name):
    # OPEN-1003: the whole chamber adopting a conference report is the last vote on the bill
    assert label(name).motion_classification == ["passage"]


def test_conference_committee_own_vote_is_not_passage():
    # vote 84458, location "3 A" (the conference committee itself, 6-0): the scraper skips it (OPEN-989), and
    # the rule would call it committee-passage, never passage, if it were ever classified
    votes, scraper = run(load("vote_84458_conference_report_adopted"))
    assert votes == [] and scraper.skipped_votes == {"conference committee": 1}
    motion = "Conference Committee Report adopted"
    assert classify_motion("sd", motion, bill_action=f"3 A: {motion}") == [
        "committee-passage"
    ]
    assert classify_motion("sd", motion, bill_action=f"Senate: {motion}") == ["passage"]
    assert classify_motion(
        "sd", motion, bill_action=f"House of Representatives: {motion}"
    ) == ["passage"]


def test_conference_report_variants_stay_unlabelled():
    # the rule matches the motion exactly: a suffixed variant is unseen text, so it stays unclassified
    motion = "Conference Committee Report adopted as amended"
    assert classify_motion("sd", motion, bill_action=f"Senate: {motion}") == []
    assert classify_motion("sd", motion, bill_action=f"3 A: {motion}") == []


def test_floor_concurred_in_amendments_is_passage():
    # OPEN-1001 (Ramon 2026-12-02): the whole chamber's up-or-down vote (Senate 32-2) on the amended bill
    vote = label("vote_82490_senate_floor_concurred_in_amendments")
    assert vote.motion_classification == ["passage"]


def test_house_floor_concurred_in_amendments_is_passage_through_the_scraper():
    data = load("vote_82490_senate_floor_concurred_in_amendments")
    data["actionLog"]["FullName"] = "House of Representatives"
    votes, _ = run(data)
    assert votes[0].motion_classification == ["passage"]


def test_failed_floor_concurrence_is_still_passage():
    # a lost final vote counts too (the 11-24 rule); the label does not read the result
    m = "Concurred in amendments"
    assert classify_motion("sd", m, bill_action=f"House of Representatives: {m}") == ["passage"]


def test_concurred_in_amendments_outside_the_whole_chamber_is_not_passage():
    # a committee (or any location other than the whole House or Senate) is not a final vote of all members
    data = load("vote_82490_senate_floor_concurred_in_amendments")
    data["actionLog"]["FullName"] = "Senate State Affairs"
    votes, _ = run(data)
    assert votes[0].motion_classification == ["amendment"]


def test_motion_not_to_concur_or_other_wordings_stay_unlabelled():
    for m in ("Not concurred in amendments", "Concurred in amendments as amended"):
        assert classify_motion("sd", m, bill_action=f"Senate: {m}") == []


@pytest.mark.parametrize(
    "name",
    [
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


# OPEN-1292: whole-chamber resolution adoption and veto override are passage; a committee's own vote is not.
# Fixtures are the live API's own pages, read 2026-12-04.
@pytest.mark.parametrize(
    "name",
    [
        "vote_82710_house_floor_adopt_resolution",  # House 60-5, "Adopt Resolution"
        "vote_82942_senate_floor_concurred_in_resolution",  # Senate 31-2
        "vote_83043_house_floor_adopt_resolution_as_amended",  # House 49-18
        "vote_84268_house_floor_concurred_in_resolution_as_amended",  # House 61-4
        "vote_82663_senate_floor_adopt_resolution_failed",  # Senate 16-17, lost: still passage
        "vote_84853_house_floor_veto_override",  # House 36-27, HB 1138
        "vote_84852_house_floor_veto_override_failed",  # House 32-32, HB 1077, sustained: still passage
    ],
)
def test_floor_resolution_adoption_and_veto_override_are_passage(name):
    assert label(name).motion_classification == ["passage"]


@pytest.mark.parametrize(
    "name",
    [
        "vote_83890_house_committee_adopt_resolution",  # House Agriculture and Natural Resources, 10-3
        "vote_84136_house_committee_concurred_in_resolution",  # same committee, 13-0
    ],
)
def test_committee_resolution_vote_is_not_passage(name):
    assert label(name).motion_classification == []


def test_resolution_and_veto_wordings_match_exactly():
    for m in (
        "Adopt Resolution",
        "Adopt Resolution as amended",
        "Concurred in Resolution",
        "Concurred in Resolution as Amended",
        "Veto override",
    ):
        assert classify_motion("sd", m, bill_action=f"Senate: {m}") == ["passage"]
    for m in (
        "Not concurred in Resolution",
        "Adopt Resolution as amended, appoint committee",
        "Veto override attempt",
        "Veto sustained",
    ):
        assert classify_motion("sd", m, bill_action=f"Senate: {m}") == []


def test_existing_sd_motions_unchanged():
    chamber_motions = {
        "Do Pass": ["passage"],
        "Do Pass Amended": ["passage"],
        "Concurred in amendments": ["passage"],
        "Conference Committee Report adopted": ["passage"],
        "Deferred to the 41st legislative day": [],
        "Tabled": [],
        "Motion to amend": [],
        "Reconsidered": [],
        "Placed on calendar pursuant to JR 6F-6": [],
        "Referred to": [],
    }
    for m, want in chamber_motions.items():
        assert classify_motion("sd", m, bill_action=f"Senate: {m}") == want
    assert classify_motion("sd", "Do Pass", bill_action="House Judiciary: Do Pass") == [
        "committee-passage"
    ]
