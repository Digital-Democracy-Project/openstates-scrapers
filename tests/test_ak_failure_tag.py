"""OPEN-1338: Alaska's "failure" label means the bill itself failed (only "FAILED PASSAGE"). The texts are the real
stored lines of the 34th Legislature (Mac replica, 2026-12-06)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ak.actions import clean_action  # noqa: E402

# kind -> real action lines that carried "failure" and must not any more
NOT_A_BILL_FAILING = {
    "failed recede": ["(S) FAILED RECEDE (S) AM Y- N20", "(S) FAILED RECEDE (S) AM Y- N16 E4"],
    "failed concur": ["(H) FAILED CONCUR (S) AM Y19 N20 E1", "(H) FAILED CONCUR (S) AM N36 E4"],
    "CBRF section": ["(H) CBRF SECTION(S) FAILED Y22 N18", "(H) CBRF SECTION(S) FAILED Y24 N16"],
    "effective date": ["(H) EFFECTIVE DATE(S) FAILED Y21 N19", "(S) EFFECTIVE DATE(S) FAILED Y13 N6 A1"],
    "rescind": [
        "(H) RESCIND ACTION (FAILING) AM 67 FAILED Y20 N20",
        "(H) RESCIND ACTION (ADOPTING) AM 21 TO AM 2 FAILED Y20 N20",
        "(H) RESCIND ACTION (DISCHARGE) FAILED Y19 N20 E1",
        "(S) RESCIND ACTION AM 4 FAILED Y10 N10",
    ],
    "return to second": ["(H) RETURN TO SECOND FOR AM 9 FAILED Y17 N21 A2", "(H) RETURN TO SECOND FOR FISCAL NOTE FAILED Y16 N24"],
    "rule motion": [
        "(H) MOTION TO ADJOURN FAILED Y16 N21 E3",
        "(H) MOTION TO TABLE BILL FAILED Y11 N29",
        "(H) WITHDRAW FROM RULES TO CALENDAR, RULE 18, FAILED Y19 N19 E2",
        "(S) DISCHARGE FROM RLS FAILED Y6 N14",
    ],
    "committee and other": [
        "(H) Failed to Move Out of Committee",
        "(H) FAILED TO ADOPT FIN HCS Y16 N23 A1",
        "(H) CC REPORT FAILED Y19 N19 E2",
        "(S) RECON TAKEN UP SAME DAY FAILED VOTE Y11 N9",
    ],
}


@pytest.mark.parametrize(
    "text", [t for texts in NOT_A_BILL_FAILING.values() for t in texts]
)
def test_other_failed_lines_carry_no_failure(text):
    _, atype = clean_action(text)
    assert "failure" not in atype


@pytest.mark.parametrize(
    "text",
    ["(H) FAILED PASSAGE Y21 N19", "(S) FAILED PASSAGE Y9 N11", "(S) FAILED PASSAGE Y12 N7 A1"],
)
def test_failed_passage_is_still_failure(text):
    assert "failure" in clean_action(text)[1]


@pytest.mark.parametrize(
    "text",
    ["(H) AM 1 TO AM 2 FAILED Y17 N22 A1", "(S) AM 1 TO AM 2 FAILED Y7 N13", "(H) AM 2 TO AM 70 FAILED Y20 N20"],
)
def test_failed_amendment_is_amendment_failure(text):
    atype = clean_action(text)[1]
    assert atype == ["amendment-failure"]


def test_rescind_of_amendment_is_not_amendment_failure():
    assert "amendment-failure" not in clean_action("(H) RESCIND ACTION (FAILING) AM 67 FAILED Y20 N20")[1]


def test_other_labels_unchanged():
    assert clean_action("(H) READ THE THIRD TIME")[1] == ["reading-3"]
    assert clean_action("(S) PASSED Y12 N8")[1] == ["passage"]
