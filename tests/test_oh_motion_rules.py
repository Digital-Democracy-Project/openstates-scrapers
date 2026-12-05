"""OPEN-1149: Ohio's roll calls are labelled by the API's committee and amended flags first, then by the "oh" block of
scrapers/config/motion_classification.yaml.

The table is prod's read of the 100-bill probe sample (dev-probe-oh-20261201-v110-100, 65 roll calls, note d03007b,
counts only): each motion text with the labels the scraper stored before this change. The block is built to change none of
them: "Passed" and "Concurred in Senate amendments" are passage, "Reported" is a committee report. The House form of the
concurrence ("Concurred in House amendments") is NOT in the sample and is constructed here.
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from oh.bills import OHBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

# (motion_text, committee flag, amended flag, labels stored before, roll calls in the sample)
SAMPLE = [
    ("Passed", None, False, ["passage"], 30),
    ("Reported", "Judiciary", False, ["committee-passage"], 25),
    ("Reported", "Judiciary", True, ["amendment", "committee-passage"], 6),
    ("Concurred in Senate amendments", None, False, ["passage"], 4),
]


def run(description, cmte, amended, result="Passed"):
    scraper = OHBillScraper.__new__(OHBillScraper)
    scraper.legislators = {"a1": "Ann Able", "b2": "Bob Baker"}
    actions = [
        {
            "description": description,
            "occurred": "2026-02-04T00:00:00",
            "chamber": "House",
            "cmte_name": cmte,
            "amended": amended,
            "result": result,
            "revno": 7,
            "yeas": ["a1", "b2"],
            "nays": [],
        }
    ]
    scraper.get = lambda url: types.SimpleNamespace(json=lambda: actions)
    scraper.warning = lambda *a, **k: None
    bill = Bill("HB 1", "136", "A bill", chamber="lower")
    (vote,) = list(scraper.scrape_votes_api(bill, "136", {"number": "hb1"}))
    return vote


def test_the_sample_is_the_whole_read():
    assert sum(n for *_, n in SAMPLE) == 65


@pytest.mark.parametrize("text,cmte,amended,stored,n", SAMPLE)
def test_every_sampled_wording_keeps_the_label_it_was_stored_with(
    text, cmte, amended, stored, n
):
    assert run(text, cmte, amended).motion_classification == stored


def test_the_text_rule_alone_names_the_three_wordings():
    assert classify_motion("oh", "Passed") == ["passage"]
    assert classify_motion("oh", "Concurred in Senate amendments") == ["passage"]
    assert classify_motion("oh", "Reported") == ["committee-passage"]


def test_the_house_form_of_the_concurrence_is_passage_too():
    # constructed: the Senate's bills get this wording
    assert classify_motion("oh", "Concurred in House amendments") == ["passage"]
    assert run("Concurred in House amendments", None, False).motion_classification == [
        "passage"
    ]


def test_a_wording_not_yet_seen_stays_passage_as_before():
    assert run("Adopted", None, False, result="Adopted").motion_classification == [
        "passage"
    ]
    assert classify_motion("oh", "Some new wording") == ["passage"]


def test_the_committee_flag_still_wins_over_the_text():
    # a committee's "Passed" keeps the committee label
    assert run("Passed", "Judiciary", False).motion_classification == [
        "committee-passage"
    ]


def test_an_amended_floor_passed_vote_is_passage():
    # OPEN-1313: the amended flag says the bill was amended, not that the vote was on an amendment
    assert run("Passed", None, True).motion_classification == ["passage"]


def test_the_one_label_that_changes_is_a_report_without_the_committee_flag():
    # not in the sample (all 31 "Reported" carry the flag): it was passage, it is now the committee report it says it is
    assert run("Reported", None, False).motion_classification == ["committee-passage"]
