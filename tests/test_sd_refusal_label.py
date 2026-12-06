"""OPEN-1318: South Dakota's whole-chamber refusals are passage with a YES that refuses (ddp_yes_is_against).

Four 2026 votes were unlabelled: HB 1200 House 03-09 and HB 1209 House 03-09 ("Failed to concur, appoint Conference
Committee"), HB 1323 House 03-10 ("Failed to concur, no committee appointed"), HB 1209 Senate 03-11 ("Conference
Committee report not adopted, no committee appointed"). Each tally won (59-10, 62-7, 40-27, 18-15) because the motion is
the refusal. Fixtures are the live API's own pages (tests/fixtures/sd_open1318), read 2026-12-05.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from classify_motion import classify_motion, yes_is_against  # noqa: E402
from test_sd_vote_location import run  # noqa: E402
from test_sd_vote_location import load as load_open989  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "sd_open1318")

REFUSALS = [
    "vote_84701_house_hb1200_failed_to_concur_appoint",
    "vote_84703_house_hb1209_failed_to_concur_appoint",
    "vote_84772_house_hb1323_failed_to_concur_no_committee",
    "vote_84804_senate_hb1209_conference_report_not_adopted",
]


def load(name):
    with open(os.path.join(FIXTURES, name + ".json")) as fh:
        return json.load(fh)


def one(page):
    votes, scraper = run(page)
    assert len(votes) == 1 and not scraper.skipped_votes
    return votes[0]


@pytest.mark.parametrize("name", REFUSALS)
def test_whole_chamber_refusal_is_passage_marked_yes_is_against(name):
    vote = one(load(name))
    assert vote.motion_classification == ["passage"]
    assert vote.extras == {"ddp_yes_is_against": True}


@pytest.mark.parametrize("name", REFUSALS)
def test_the_same_words_at_a_committee_carry_neither_label_nor_mark(name):
    page = load(name)
    page["actionLog"]["FullName"] = "House State Affairs"
    vote = one(page)
    assert vote.motion_classification == []
    assert vote.extras == {}


def test_ordinary_floor_votes_are_not_marked():
    for name in (
        "vote_83102_house_floor_do_pass_amended",
        "vote_84598_house_floor_conference_report_adopted",
        "vote_82490_senate_floor_concurred_in_amendments",
    ):
        vote = one(load_open989(name))
        assert vote.motion_classification == ["passage"]
        assert vote.extras == {}, name


@pytest.mark.parametrize(
    "motion",
    [
        "Failed to concur, appoint Conference Committee",
        "Failed to concur, no committee appointed",
        "Conference Committee report not adopted, no committee appointed",
    ],
)
def test_the_rule_reads_the_motion_text_on_the_floor_only(motion):
    assert yes_is_against("sd", motion)
    assert classify_motion("sd", motion, bill_action=f"House of Representatives: {motion}") == ["passage"]


@pytest.mark.parametrize(
    "motion",
    [
        "Conference Committee Report adopted",
        "Concurred in amendments",
        "Reconsidered",
        "Do Pass",
        "Failed to concur, appoint Conference Committee as amended",  # unseen variant: stays unlabelled
    ],
)
def test_other_motions_are_not_refusals(motion):
    assert not yes_is_against("sd", motion)
