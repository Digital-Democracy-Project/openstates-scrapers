"""
OPEN-1752: a West Virginia "... be adopted" action is a committee's recommendation on a resolution, not the floor
adoption. The strings are the real 2026 regular session actions (19 stored with the `passage` label and no vote event).
Run directly: `python3 -m pytest scrapers/wv/tests/test_be_adopted_actions.py`
"""
import pytest

from ..actions import Categorizer

COMMITTEE_REPORTS = [
    "Reported be adopted",
    "Be adopted",
    "With amendment, be adopted",
    "By substitute, be adopted",
]
FLOOR_ADOPTIONS = ["Adopted by Senate (Voice vote)", "Adopted by House (Voice vote)"]


@pytest.mark.parametrize("text", COMMITTEE_REPORTS)
def test_be_adopted_is_a_committee_report_not_passage(text):
    types = Categorizer().categorize(text)["classification"]
    assert "committee-passage" in types and "passage" not in types


@pytest.mark.parametrize("text", FLOOR_ADOPTIONS)
def test_floor_adoption_stays_passage(text):
    assert "passage" in Categorizer().categorize(text)["classification"]


def test_do_pass_and_passed_lines_unchanged():
    assert (
        "committee-passage"
        in Categorizer().categorize("Reported do pass")["classification"]
    )
    assert "passage" in Categorizer().categorize("Passed Senate")["classification"]
