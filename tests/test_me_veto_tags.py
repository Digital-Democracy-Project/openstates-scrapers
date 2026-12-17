"""OPEN-1744: Maine's governor-veto line is tagged executive-veto, a passed override veto-override-passage.

Maine has no "Vetoed by the Governor" line. The veto shows as the bill "having been returned by the Governor,
together with objections", which opens the override vote: the House's question line (its own action) or the
Senate's one line that also carries the result. The lines below are the real ones stored on the Mac replica
(Maine 132nd, LD 958, LD 307, LD 1228, LD 1731, 2026-12-17). No test makes a live call.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from me.actions import Categorizer  # noqa: E402

HOUSE_QUESTION = (
    "This Bill, having been returned by the Governor, together with objections to the same pursuant to "
    "Article IV, Part Third, Section 2 of the Constitution of the State of Maine, after reconsideration, "
    'the House proceeded to vote on the question: "Shall this Bill become a law notwithstanding the '
    'objections of the Governor?"'
)
SENATE_SUSTAINED = (
    "LD 1731 In Senate, June 25, 2025, this Bill, having been returned by the Governor, together with "
    "objections to the same pursuant to the provisions of the Constitution of the State of Maine, after "
    'reconsideration, the Senate proceeded to vote on the question: "Shall this Bill become a law '
    'notwithstanding the objections of the Governor?" 16 and 16, accordingly it was the vote of the Senate '
    "that the Bill not become law and the VETO was SUSTAINED."
)
HOUSE_SUSTAINED = (
    "72 having voted in the affirmative and 65 in the negative, with 13 being absent and 1 vacancy, and "
    "accordingly it was the vote of the House that the Bill not become a law and the veto was sustained."
)
HOUSE_OVERRIDDEN = (
    "96 having voted in the affirmative and 44 in the negative, with 8 being absent, and accordingly it "
    "was the vote of the House that the Bill become a law notwithstanding the objections of the Governor, "
    "since two-thirds of the members of the House so voted."
)


def tags(text):
    return set(Categorizer().categorize(text)["classification"])


def test_house_question_line_is_the_veto():
    assert tags(HOUSE_QUESTION) == {"executive-veto"}


def test_senate_one_line_is_the_veto_and_a_failed_override():
    assert tags(SENATE_SUSTAINED) == {"executive-veto", "veto-override-failure"}


def test_house_sustained_line_is_a_failed_override_only():
    assert tags(HOUSE_SUSTAINED) == {"veto-override-failure"}


def test_house_overridden_line_is_an_override_passage_not_a_veto():
    assert tags(HOUSE_OVERRIDDEN) == {"veto-override-passage"}


@pytest.mark.parametrize(
    "text",
    [
        "Signed by Governor",
        "Became Law without Governor's Signature",
        "HELD BY THE GOVERNOR.",
        "RECALLED From Governor's Desk pursuant to Joint Order SP 792.",
        "Bill RECALLED From Governor (Pursuant to Joint Order - House Paper 1330)",
    ],
)
def test_other_governor_lines_are_not_vetoes(text):
    assert not tags(text) & {
        "executive-veto",
        "veto-override-passage",
        "veto-override-failure",
    }
