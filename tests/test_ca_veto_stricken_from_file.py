"""OPEN-1746: California's "Consideration of Governor's veto stricken from file." is a veto (executive-veto), not a failure.

The wordings below are every stored California action whose description mentions a veto (Mac replica openstates_rds_repl_20260911,
2025-2026 sessions, 2026-12-18) with the tags the scraper stored before this change and the stored count. Counts only.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ca.actions import CACategorizer  # noqa: E402

# (stored description, tags stored before OPEN-1746, tags now, stored count)
REAL = [
    ("Vetoed by Governor.", ["executive-veto"], ["executive-veto"], 163),
    ("Vetoed by the Governor.", ["executive-veto"], ["executive-veto"], 80),
    ("In Senate. Consideration of Governor's veto pending.", [], [], 80),
    ("Consideration of Governor's veto pending.", [], [], 74),
    (
        "Consideration of Governor's veto stricken from file.",
        ["veto-override-failure"],
        ["executive-veto"],
        74,
    ),
    ("Veto sustained.", [], [], 49),
]


def tags(text):
    return sorted(CACategorizer().categorize(text)["classification"])


@pytest.mark.parametrize("text,_old,new,_n", REAL)
def test_real_veto_wordings(text, _old, new, _n):
    assert tags(text) == new


def test_stricken_from_file_is_a_veto_and_not_a_failure():
    got = tags("Consideration of Governor's veto stricken from file.")
    assert "executive-veto" in got
    assert "veto-override-failure" not in got
    assert "failure" not in got


def test_variants_of_the_wording_are_a_veto():
    for text in (
        "Consideration of Governor's veto stricken from file",
        "CONSIDERATION OF GOVERNOR'S VETO STRICKEN FROM FILE.",
        "Governor's veto stricken  from  file.",
    ):
        assert "executive-veto" in tags(text), text


def test_look_alikes_do_not_become_a_veto():
    for text in (
        "Consideration of Governor's veto pending.",
        "In Senate. Consideration of Governor's veto pending.",
        "Veto sustained.",
        "Stricken from file.",
    ):
        assert "executive-veto" not in tags(text), text


def test_the_only_line_that_changes_is_stricken_from_file():
    changed = [r[0] for r in REAL if r[1] != r[2]]
    assert changed == ["Consideration of Governor's veto stricken from file."]
