"""OPEN-1471: Wisconsin own-chamber passage actions that carried no `passage` tag.

SB 45 (2025-07-02) "Passed, Ayes 19, Noes 14"; SJR 2 (2025-01-08) and SJR 116 (2026-01-21) "Read a third time and
adopted, Ayes N, Noes N". The texts are the real stored action texts; committee and amendment "adopted" lines and
"Concurred in" lines must keep their old tags.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from wi.actions import Categorizer  # noqa: E402


def types_of(text):
    return set(Categorizer().categorize(text)["classification"])


@pytest.mark.parametrize(
    "text",
    [
        "Passed, Ayes 19, Noes 14",
        "Read a third time and adopted, Ayes 17, Noes 15",
        "Read a third time and adopted, Ayes 18, Noes 15",
    ],
)
def test_own_chamber_passage_lines_are_tagged_passage(text):
    assert "passage" in types_of(text)


def test_read_a_third_time_and_adopted_keeps_its_reading_tag():
    assert types_of("Read a third time and adopted, Ayes 17, Noes 15") == {
        "passage",
        "reading-3",
    }


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Read a third time", {"reading-3"}),
        ("Senate Amendment 1 adopted", {"amendment-passage"}),
        ("Senate Amendment 1 adopted, Ayes 17, Noes 15", {"amendment-passage"}),
        ("Concurred in", set()),
        ("Concurred in, Ayes 50, Noes 40", set()),
        ("Concurred in as amended, Ayes 50, Noes 40", set()),
        (
            "Read a third time and concurred in, Ayes 50, Noes 40",
            {"passage", "reading-3"},
        ),
        ("Adopted, Ayes 17, Noes 15", {"passage"}),
        ("Passed, Ayes, Noes", set()),
        ("Passed, Ayes 19", set()),
    ],
)
def test_neighbouring_lines_keep_their_tags(text, expected):
    assert types_of(text) == expected
