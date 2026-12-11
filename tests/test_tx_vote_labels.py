"""OPEN-1210: Texas roll calls are labelled by what the motion is, not by whether it passed.

tx/votes.py labelled every roll call "passage" when it passed and nothing when it failed. The rule is now the "tx" block of
scrapers/config/motion_classification.yaml. The rows below are the distinct motion texts of the 20 vote events the votes
scraper produced in the v129 probes (the first journal days of 89R; prod note 6751a3e), with their stated result.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from classify_motion import classify_motion  # noqa: E402
from tx.votes import identify_classification  # noqa: E402

RULE_7_18 = (
    "Senate Rule 7.18 and the Constitutional Rule requiring bills to be read on three several days be suspended "
    "so that the bill be placed on its third reading and final passage"
)

# (motion text as the scraper stored it, passed, expected classification)
PROBE_ROWS = [
    ("passage", True, ["passage"]),  # HB 4, SB 10, SB 8, SB 15
    ("final passage", True, ["passage"]),  # six SB bills
    ("passage to engrossment", True, []),  # SB 10, SB 8: second reading
    (
        RULE_7_18,
        True,
        ["reading-3"],
    ),  # six SB bills: a rule suspension, kept as a third-reading step
    (
        "instruct the Sergeant-at-Arms, or officers appointed by her, to send for all absentees who",
        True,
        [],
    ),  # HB 4 call of the house
    ("adoption of amendment", False, []),  # SB 15, failed 11-19
]


@pytest.mark.parametrize("text,passed,expected", PROBE_ROWS)
def test_probe_texts(text, passed, expected):
    assert identify_classification(text, passed, "SB 10") == expected


def test_a_failed_passage_vote_is_still_passage():
    # the old rule gave a failed vote no label at all
    assert identify_classification("passage", False, "SB 10") == ["passage"]
    assert identify_classification("final passage", False, "SB 10") == ["passage"]


def test_a_passed_amendment_is_not_passage():
    # the old rule labelled anything that passed "passage"
    assert identify_classification("adoption of amendment", True, "SB 10") == []
    assert (
        identify_classification(
            "adoption of Floor Amendment No. 1 by Smith", True, "SB 10"
        )
        == []
    )


@pytest.mark.parametrize(
    "text",
    [
        "passage to engrossment",
        "Senate Rule 7.18 ... three several days",
        "suspend the constitutional rule",
        "instruct the Sergeant-at-Arms to send for all absentees",
        "adoption of amendment",
        "concurrence in House amendments",
    ],
)
def test_not_passage_families(text):
    assert "passage" not in classify_motion("tx", text)


@pytest.mark.parametrize(
    "text", ["passage", "final passage", "Passage", "FINAL PASSAGE"]
)
def test_passage_families(text):
    assert classify_motion("tx", text) == ["passage"]


@pytest.mark.parametrize(
    "text",
    [
        "passage of the bill as amended",  # not an anchored text; unseen, stays unlabelled
        "motion to table passage",
        "other",
        "",
    ],
)
def test_unseen_texts_stay_unlabelled(text):
    assert classify_motion("tx", text) == []
