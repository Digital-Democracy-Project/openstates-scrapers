"""OPEN-1622: a Senate committee report "That the measure be returned to Senate Floor for consideration" is not floor passage.

Real data (saved 2025-26 scraper output): AB735 (died in the Senate), Senate, 2025-09-10, 5-0, text "That the measure be returned to
Senate Floor for consideration. Ordered to third reading." The bill's own actions that day: "From committee: That the measure be
returned to Senate Floor for consideration. (Ayes 5. Noes 0.) (September 10)" and no "Read third time. Passed." in the Senate.
The same-day search over all 21,541 saved votes found this one text only (11 votes, all upper, every one labelled passage before).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402

TEXT = "That the measure be returned to Senate Floor for consideration. Ordered to third reading."


@pytest.mark.parametrize(
    "text",
    [
        TEXT,
        TEXT + " Regular Session",
        "That the measure be returned to Assembly Floor for consideration. Ordered to third reading.",
        "that the measure be returned to the Senate floor for consideration",
    ],
)
def test_returned_to_floor_is_not_passage(text):
    assert classify_motion("ca", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "AB 735 Carrillo Assembly Third Reading",  # the Assembly's real floor vote
        "3rd Reading AB28 Schiavo et al. By Blakespear",
        "Consent Calendar 2nd",
    ],
)
def test_floor_votes_stay(text):
    pa = "Read third time. Passed. (Ayes 61. Noes 4.)"
    assert classify_motion("ca", text, pa) == ["passage"]
