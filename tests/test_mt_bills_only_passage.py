"""OPEN-1618: Montana counts bills only (Ramon 2026-12-12).

A roll call on a resolution of any kind (HJ/SJ joint, HR/SR simple, which includes the Senate's confirmations) keeps its
result and counts but carries no passage label. A bill (HB, SB) is labelled as before. The motion text is the same for
both ("Do Pass", "Do Adopt", "Do Concur"), so the bill's prefix decides. The (bill action, motion) rows are real: every
passage-labelled combination of a resolution in the 2025 session (8,726 roll calls, legislature's data in the govbot
history repo, read 2026-12-12), and the same texts on a bill.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from mt.bills import (  # noqa: E402
    MTBillScraper,
    bills_only_classification,
    vote_classification,
)

# (prefix, bill action, motion) of the 279 resolution roll calls that carried passage in 2025 (274 of them were a
# chamber's counted last vote on a resolution)
RESOLUTION_ROWS = [
    ("HJ", "(H) 3rd Reading Passed", "Do Pass"),
    ("HJ", "(H) 3rd Reading Passed as Amended by Senate", "Do Concur"),
    ("HJ", "(S) 3rd Reading", "Do Concur"),
    ("HJ", "(S) 3rd Reading Concurred", "Do Concur"),
    ("HJ", "(S) 3rd Reading Failed", "Do Concur"),
    ("SJ", "(H) 3rd Reading Concurred", "Do Concur"),
    ("SJ", "(S) 3rd Reading", "Do Pass"),
    ("SJ", "(S) 3rd Reading Failed", "Do Pass"),
    ("SJ", "(S) 3rd Reading House Amendments", "Do Pass"),
    ("SJ", "(S) 3rd Reading Passed", "Do Pass"),
    ("SJ", "(S) 3rd Reading Passed as Amended by House", "Do Pass"),
    ("HR", "(H) 2nd Reading Passed", "Do Adopt"),
    ("HR", "(H) Resolution Adopted", "Do Adopt"),
    ("HR", "(H) Resolution Failed", "Do Adopt"),
    ("SR", "(S) 2nd Reading", "Do Adopt"),
    ("SR", "(S) 2nd Reading Passed", "Do Adopt"),
    ("SR", "(S) Resolution Adopted", "Do Adopt"),
    ("SR", "(S) Resolution Failed", "Do Adopt"),
]


def _label(prefix, number, action, motion):
    bill_id = "%s %d" % (prefix, number)
    return bills_only_classification(bill_id, vote_classification(action, motion))


@pytest.mark.parametrize("prefix,action,motion", RESOLUTION_ROWS)
def test_resolution_roll_calls_carry_no_passage(prefix, action, motion):
    # the texts do label passage on their own (the yaml block does not see the bill) ...
    assert vote_classification(action, motion) == ["passage"]
    # ... and the bill's prefix takes the label off
    assert _label(prefix, 7, action, motion) == []


@pytest.mark.parametrize(
    "action,motion",
    [
        ("(H) 3rd Reading", "Do Pass"),
        ("(S) 3rd Reading", "Do Pass"),
        ("(H) 3rd Reading", "Do Concur"),
        ("(S) 3rd Reading", "Do Concur"),
        ("(H) 3rd Reading Senate Amendments", "Do Concur"),
        ("(S) 3rd Reading Conference Committee Report", "Do Adopt"),
        ("(H) 3rd Reading Free Conference Committee Report", "Do Adopt"),
        ("(H) 3rd Reading Passed", "Do Pass"),
        ("(S) 3rd Reading Failed", "Do Pass"),
    ],
)
@pytest.mark.parametrize("prefix", ["HB", "SB"])
def test_bills_keep_passage(prefix, action, motion):
    assert _label(prefix, 7, action, motion) == ["passage"]


@pytest.mark.parametrize(
    "bill_id", ["HJ 7", "SJ 7", "HR 7", "SR 7", "SR33", "sr 33", " HJ 7", "HJ7"]
)
def test_every_spelling_of_a_resolution_id(bill_id):
    assert bills_only_classification(bill_id, ["passage"]) == []


@pytest.mark.parametrize(
    "bill_id", ["HB 7", "SB 7", "HB7", "LC 0123", "LC0123", None, ""]
)
def test_a_bill_or_unknown_id_keeps_passage(bill_id):
    assert bills_only_classification(bill_id, ["passage"]) == ["passage"]


def test_only_the_passage_label_is_removed():
    # a resolution's committee vote and amendment vote keep their labels
    assert bills_only_classification("SR 33", ["committee-passage"]) == [
        "committee-passage"
    ]
    assert bills_only_classification("HJ 1", ["amendment"]) == ["amendment"]
    assert bills_only_classification("HJ 1", ["passage", "amendment"]) == ["amendment"]
    assert _label("SR", 33, "(S) Committee Executive Action", "resolution_adopted") == [
        "committee-passage"
    ]


def _archive_votes(bill_id, action_name, yes, no):
    row = {
        "billActions": [
            {
                "actionType": {"description": action_name},
                "date": "2023-03-01T10:00:00",
                "yesVotes": yes,
                "noVotes": no,
                "voteSeq": 5,
            }
        ]
    }
    scraper = MTBillScraper.__new__(MTBillScraper)
    bill = Bill(bill_id, legislative_session="2023", chamber="lower", title="t")
    bill.add_source("https://bills.legmt.gov/")
    return list(scraper.scrape_archive_actions(bill, row))


def test_archive_resolution_keeps_its_result_and_counts_without_a_label():
    # a joint resolution that fell short of two thirds: "Failed; 2nd House Vote Required" states the outcome even
    # though the yeas beat the nays, so the result is read from the unfiltered label (OPEN-952), not from the empty one
    action = "(S) 3rd Reading Failed; 2nd House Vote Required"
    resolution = _archive_votes("SJ 4", action, 33, 17)[0]
    bill = _archive_votes("SB 4", action, 33, 17)[0]
    assert resolution.motion_classification == []
    assert (resolution.result, bill.result) == ("fail", "fail")
    assert [c["value"] for c in resolution.counts if c["option"] == "yes"] == [33]
    assert bill.motion_classification == ["passage"]


def test_archive_bill_and_resolution_differ_only_in_the_label():
    resolution = _archive_votes("HR 2", "(H) Resolution Adopted", 60, 40)[0]
    bill = _archive_votes("HB 2", "(H) 3rd Reading Passed", 60, 40)[0]
    assert resolution.motion_classification == []
    assert bill.motion_classification == ["passage"]
    assert resolution.result == bill.result == "pass"
