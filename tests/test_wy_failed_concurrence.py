"""OPEN-1777: a failed Wyoming concurrence is not a passage vote; a passed one still is.

The motions are the 8 failed concurrences of the 2026 session as stored on the Mac copy (read 2026-12-20), with the
passed ones and the votes around them that must keep their labels. Each of the 8 failed concurrences sent its bill to a
conference committee whose report was then adopted in both chambers (HB 36, 45, 69, 78, 111; SF 28, 45, 88).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from wy.bills import vote_classification, vote_result  # noqa: E402

FAILED_CONCURRENCES = [
    ("H", "H Concur:Failed 7-49-6-0-0", 7, 49),  # HB 111
    ("H", "H Concur:Failed 24-32-6-0-0", 24, 32),  # HB 36
    ("H", "H Concur:Failed 2-55-4-0-1", 2, 55),  # HB 45
    ("H", "H Concur:Failed 20-39-3-0-0", 20, 39),  # HB 69
    ("H", "H Concur:Failed 26-33-3-0-0", 26, 33),  # HB 78
    ("S", "S Concur:Failed 6-25-0-0-0", 6, 25),  # SF 28
    ("S", "S Concur:Failed 0-30-1-0-0", 0, 30),  # SF 45
    ("S", "S Concur:Failed 1-30-0-0-0", 1, 30),  # SF 88
]


@pytest.mark.parametrize("chamber,motion,yes,no", FAILED_CONCURRENCES)
def test_failed_concurrence_is_not_passage(chamber, motion, yes, no):
    assert vote_classification(motion) == []
    assert vote_classification(motion, later_passage=True) == []
    assert "passage" not in classify_motion("wy", motion)
    # the result stays what the legislature recorded
    assert vote_result(chamber, motion, yes, no) == "fail"


@pytest.mark.parametrize(
    "motion",
    [
        "S Concur:Passed 30-0-1-0-0",  # SF 10
        "H Concur:Passed 60-0-2-0-0",  # HB 120
    ],
)
def test_passed_concurrence_is_still_passage(motion):
    assert vote_classification(motion) == ["passage"]


@pytest.mark.parametrize(
    "motion",
    [
        "H 3rd Reading:Passed 58-2-2-0-0",  # HB 111's House passage, which counts again
        "S 3rd Reading:Passed 26-5-0-0-0",  # HB 111
        "H 3rd Reading:Failed 20-37-5-0-0",  # HB 17, a lost third reading is still a lost passage vote
        "HB0111JC001: S Adopted HB0111JC001: 28-3-0-0-0",  # the conference report that followed
        "HB0111JC001: H Adopted HB0111JC001: 58-2-2-0-0",
        "HB0178VT001: Did Not Override Veto 36-21-5-0-0",
    ],
)
def test_other_passage_votes_keep_their_label(motion):
    assert "passage" in vote_classification(motion)


def test_other_states_concurrence_rules_are_untouched():
    # the change is the wy block only: Utah and Georgia still label a concurrence as passage
    assert classify_motion("ut", "House/ concurs with Senate amendment") == ["passage"]
    assert classify_motion("ga", "Agree to House Substitute") == ["passage"]
