"""OPEN-1068: a Vermont roll call on an amendment is labelled "amendment"; no other label changes.

Replays the 151 Vermont roll calls stored on the Mac replica copy (2025-2026, read 2026-12-15): each with its motion text
and the six actions before it, and the label stored by the scrape of 2026-12-10. The vt rules (OPEN-1606) make 29 of them
passage; the other 122 were unlabelled although most of them are amendment votes.
"""
import json
import os
import sys
from collections import Counter

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from vt.bills import (  # noqa: E402
    action_before_roll_call,
    is_amendment_vote,
    subject_before_roll_call,
    vote_classification,
)

with open(
    os.path.join(
        os.path.dirname(__file__), "fixtures", "vt_open1068", "roll_calls.json"
    )
) as f:
    ROLL_CALLS = json.load(f)


def bill_type(bill):
    prefix = bill.split()[0]
    return {"H": "bill", "S": "bill", "PR": "constitutional amendment"}.get(
        prefix, "resolution"
    )


def relabel(event):
    # the scraper's action list ends with the roll call itself; the roll call is its last action here
    actions = [{"FullStatus": t} for t in event["before"]] + [
        {"FullStatus": event["motion"]}
    ]
    i = len(actions) - 1
    return vote_classification(
        event["motion"],
        action_before_roll_call(actions, i),
        bill_type(event["bill"]),
        subject_before_roll_call(actions, i),
    )


def test_the_fixture_is_the_151_stored_roll_calls():
    assert len(ROLL_CALLS) == 151
    assert Counter(tuple(e["stored"]) for e in ROLL_CALLS) == {
        (): 122,
        ("passage",): 29,
    }


def test_every_passage_label_is_unchanged():
    changed = [
        e["bill"] for e in ROLL_CALLS if e["stored"] and relabel(e) != e["stored"]
    ]
    assert changed == []
    assert sum(relabel(e) == ["passage"] for e in ROLL_CALLS) == 29


def test_only_unlabelled_roll_calls_gain_a_label_and_it_is_amendment():
    for event in ROLL_CALLS:
        if not event["stored"]:
            assert relabel(event) in ([], ["amendment"]), event["bill"]


AMENDMENTS = 38
UNLABELLED = 84


def test_the_counts_after_the_change():
    labels = Counter(tuple(relabel(e)) for e in ROLL_CALLS)
    assert labels == {("passage",): 29, ("amendment",): AMENDMENTS, (): UNLABELLED}


def test_a_vote_on_the_other_chambers_amendment_is_never_labelled():
    # the owner, 2026-12-11: concurring in the other chamber's amendment stays unlabelled (H 527, H 657, S 190, S 193, S 230)
    concurrences = [
        e
        for e in ROLL_CALLS
        if "concurred in" in " ".join(e["before"][-2:])
        or "concur" in " ".join(e["before"][-2:])
    ]
    assert len(concurrences) >= 5
    assert all(relabel(e) != ["amendment"] for e in concurrences)


def test_a_resolution_vote_never_becomes_passage():
    assert all(
        "passage" not in relabel(e)
        for e in ROLL_CALLS
        if bill_type(e["bill"]) == "resolution"
    )


@pytest.mark.parametrize(
    "motion, subject, expected",
    [
        # Senate text that says it
        (
            "Proposal of amendment agreed to on roll call, requested by Senator Perchlik, Passed -- Needed 15 of 30 to Pass -- Yeas = 26, Nays = 4",
            None,
            True,
        ),
        # House generic text, told by the action before it
        (
            "Which was disagreed to on a Roll Call Failed -- Needed 72 of 143 to Pass -- Yeas = 60, Nays = 83",
            "Rep. Donahue of Northfield moved to amend the bill",
            True,
        ),
        (
            "Which was agreed to on a Roll Call Passed -- Needed 71 of 141 to Pass -- Yeas = 90, Nays = 40",
            "First division of amendment agreed to",
            True,
        ),
        (
            "Roll Call, requested by Senator Beck, Failed -- Needed 15 of 30 to Pass -- Yeas = 14, Nays = 16",
            "Proposal of amendment not agreed to",
            True,
        ),
        (
            "Roll Call, requested by Senator Weeks, Passed -- Needed 15 of 30 to Pass -- Yeas = 17, Nays = 13",
            "Motion to substitute proposal of amendment agreed to",
            True,
        ),
        # not amendment votes
        (
            "Which was agreed to on a Roll Call Passed -- Needed 72 of 144 to Pass -- Yeas = 99, Nays = 45",
            "Report of Committee on Commerce and Economic Development agreed to",
            False,
        ),
        (
            "Which was agreed to on a Roll Call Passed -- Needed 72 of 144 to Pass -- Yeas = 99, Nays = 45",
            "Senate proposal of amendment concurred in",
            False,
        ),
        (
            "Which was disagreed to on a Roll Call Failed -- Needed 72 of 143 to Pass -- Yeas = 60, Nays = 83",
            "Rep. Pritchard of Pawlet moved to concur in the Senate proposal of amendment",
            False,
        ),
        (
            "3rd reading ordered on roll call Passed -- Needed 15 of 30 to Pass -- Yeas = 20, Nays = 10",
            "Proposal of amendment not agreed to",
            False,
        ),
        # a text with "committee" in it keeps the broker's committee reading
        (
            "Recommendation of amendment by Committee on Judiciary agreed to on roll call, requested by Senator Hashim, Passed -- Needed 15 of 30 to Pass -- Yeas = 20, Nays = 10",
            None,
            False,
        ),
        (
            "Roll Call, requested by Senator Beck, Passed -- Needed 15 of 30 to Pass -- Yeas = 20, Nays = 10",
            None,
            False,
        ),
    ],
)
def test_is_amendment_vote(motion, subject, expected):
    assert is_amendment_vote(motion, subject) is expected


def test_the_house_demand_line_is_passed_over_to_find_the_subject():
    actions = [
        {"FullStatus": "Rep. Greer of Bennington moved to amend the bill"},
        {"FullStatus": "Rep. McCoy of Poultney demanded yeas and nays"},
        {
            "FullStatus": "Which was disagreed to on a Roll Call Failed -- Needed 72 of 143 to Pass -- Yeas = 60, Nays = 83"
        },
    ]
    assert (
        subject_before_roll_call(actions, 2)
        == "Rep. Greer of Bennington moved to amend the bill"
    )
    # the passage rules still read the line just before the roll call, demand line included: unchanged
    assert (
        action_before_roll_call(actions, 2)
        == "Rep. McCoy of Poultney demanded yeas and nays"
    )


def test_an_amendment_label_never_replaces_a_passage_label():
    subject = "Rep. Greer of Bennington moved to amend the bill"
    text = "Which was agreed to on a Roll Call Passed -- Needed 67 of 134 to Pass -- Yeas = 92, Nays = 42"
    assert vote_classification(
        text, "Committee of Conference report adopted (House bill)", "bill", subject
    ) == ["passage"]
    assert vote_classification(text, None, "bill", subject) == ["amendment"]
