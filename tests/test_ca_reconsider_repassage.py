"""OPEN-1595: after a reconsideration the same-day re-passage is passage; only the reconsideration vote itself is not.

Real data: SB274 (Cervantes), Senate, 2025-06-03 (saved scraper output of the 2025-26 session). The legislature's actions of
that day, in order:
    Read third time. Passed. (Ayes 27. Noes 10. Page 1468.) Ordered to the Assembly.
    Motion to reconsider made by Senator Cervantes.
    Reconsideration granted. (Ayes 39. Noes 0. Page 1468.)
    Read third time. Passed. (Ayes 26. Noes 10. Page 1468.) Ordered to the Assembly.
and the three roll calls, whose texts all end "Motion to Reconsider": 27-10, 39-0 ("... Reconsider Reconsider"), 26-10.
The independent oracle is the legislature's own last "Read third time. Passed." action: its count is the real passage.
"""
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from ca.bills import last_passage_action_with_tally  # noqa: E402

DAY = datetime.date(2025, 6, 3)
FIRST = (
    "Read third time. Passed. (Ayes 27. Noes 10. Page 1468.) Ordered to the Assembly."
)
SECOND = (
    "Read third time. Passed. (Ayes 26. Noes 10. Page 1468.) Ordered to the Assembly."
)
LOG = [
    ("upper", FIRST, DAY),
    ("upper", "Motion to reconsider made by Senator Cervantes.", DAY),
    ("upper", "Reconsideration granted. (Ayes 39. Noes 0. Page 1468.)", DAY),
    ("upper", SECOND, DAY),
    ("lower", "In Assembly. Read first time. Held at Desk.", datetime.date(2025, 6, 4)),
]
TEXT = "3rd Reading SB274 Cervantes Motion to Reconsider"
TEXT_RECON = "3rd Reading SB274 Cervantes Motion to Reconsider Reconsider"
# (text, yes, no, what the scraper must label it)
VOTES = [
    (TEXT, 27, 10, []),  # the first passage, undone by the reconsideration
    (TEXT_RECON, 39, 0, []),  # the reconsideration vote itself
    (TEXT, 26, 10, ["passage"]),  # the re-passage: the chamber's real final vote
]


def label_as_scraper(text, yes, no, measure_type="SB", log=LOG):
    tally_action = last_passage_action_with_tally(
        measure_type, log, "upper", DAY, yes, no
    )
    return classify_motion("ca", text, None, tally_action)


@pytest.mark.parametrize("text,yes,no,expected", VOTES)
def test_sb274_labels(text, yes, no, expected):
    assert label_as_scraper(text, yes, no) == expected


def test_exactly_one_sb274_vote_is_passage_and_it_is_the_last_actions_count():
    passage = [v for v in VOTES if label_as_scraper(*v[:3]) == ["passage"]]
    assert [(v[1], v[2]) for v in passage] == [(26, 10)]  # SECOND's "Ayes 26. Noes 10"
    assert "Ayes 26. Noes 10" in SECOND


def test_the_helper_returns_the_last_action_only_when_the_count_matches():
    assert last_passage_action_with_tally("SB", LOG, "upper", DAY, 26, 10) == SECOND
    assert last_passage_action_with_tally("SB", LOG, "upper", DAY, 27, 10) is None
    assert last_passage_action_with_tally("SB", LOG, "upper", DAY, 39, 0) is None
    # another chamber or another day has no such action
    assert last_passage_action_with_tally("SB", LOG, "lower", DAY, 26, 10) is None
    assert (
        last_passage_action_with_tally(
            "SB", LOG, "upper", datetime.date(2025, 6, 4), 26, 10
        )
        is None
    )


def test_a_resolution_never_gets_one():
    assert last_passage_action_with_tally("SCR", LOG, "upper", DAY, 26, 10) is None


def test_an_action_without_a_count_matches_nothing():
    log = [
        ("upper", "Reconsideration granted. (Ayes 39. Noes 0.)", DAY),
        ("upper", "Read third time. Passed.", DAY),
    ]
    assert last_passage_action_with_tally("SB", log, "upper", DAY, 26, 10) is None


def test_urgency_clause_passage_action_is_read_too():
    act = "Read third time. Urgency clause adopted. Passed. (Ayes 30. Noes 5. Page 9.)"
    log = [
        ("upper", "Reconsideration granted. (Ayes 39. Noes 0.)", DAY),
        ("upper", act, DAY),
    ]
    assert last_passage_action_with_tally("AB", log, "upper", DAY, 30, 5) == act


@pytest.mark.parametrize(
    "text",
    [
        "3rd Reading AB1741 Pacheco By Rubio Reconsider",
        "3rd Reading SB734 Caballero Reconsider",
        "3rd Reading AB2764 Ahrens et al. By Menjivar Motion to Reconsider Reconsider",
        "3RD READING AB1 SMITH RECONSIDER",
    ],
)
def test_a_reconsider_text_is_not_passage_without_a_matching_action(text):
    """The OPEN-1555 rule stands: no tally action, no label."""
    assert classify_motion("ca", text) == []
    assert classify_motion("ca", text, None, None) == []


@pytest.mark.parametrize(
    "text",
    [
        "3rd Reading SB274 Cervantes Appeal the Decision of the Chair Reconsider",
        "3rd Reading SB274 Cervantes Concurrence Reconsider",
        "3rd Reading SB274 Cervantes Motion to Table Reconsider",
        "3rd Reading SB274 Cervantes Withdrawn Reconsider",
        "Do pass Reconsider",
    ],
)
def test_a_tally_action_never_rescues_an_appeal_a_concurrence_a_table_or_a_committee_text(
    text,
):
    assert classify_motion("ca", text, None, SECOND) == []


def test_a_tally_action_does_not_change_an_ordinary_third_reading():
    assert classify_motion("ca", "3rd Reading SB274 Cervantes", None, SECOND) == [
        "passage"
    ]
    assert classify_motion("ca", "Do pass", None, SECOND) == []


def test_the_scraper_hands_the_rule_the_tally_action():
    src = open(
        os.path.join(os.path.dirname(__file__), "..", "scrapers", "ca", "bills.py")
    ).read()
    assert "passed_action, tally_action" in " ".join(src.split())
    assert "last_passage_action_with_tally(" in src


# AB1741 (Pacheco), Senate, 2026-08-27, real actions in order: the reconsideration vote (40-0, text "... By Rubio Reconsider")
# carries the SAME count as the passage before it, and nothing passes the bill after it. It must stay unlabelled.
AB1741_PASSED = (
    "Read third time. Passed. Ordered to the Assembly. (Ayes 40. Noes 0. Page 6032.)."
)
AB1741_LOG = [
    ("upper", AB1741_PASSED, datetime.date(2026, 8, 27)),
    (
        "upper",
        "Reconsideration granted. (Ayes 40. Noes 0. Page 6036.)",
        datetime.date(2026, 8, 27),
    ),
]


def test_a_reconsideration_vote_with_the_same_count_as_the_earlier_passage_is_not_passage():
    day = datetime.date(2026, 8, 27)
    assert last_passage_action_with_tally("AB", AB1741_LOG, "upper", day, 40, 0) is None
    text = "3rd Reading AB1741 Pacheco By Rubio Reconsider"
    assert classify_motion("ca", text, None, None) == []


def test_the_count_may_come_before_ordered_to_in_the_action_text():
    """The legislature writes the count either before or after "Ordered to the ..." (SB274 vs AB1741)."""
    day = datetime.date(2026, 8, 27)
    log = [
        ("upper", "Reconsideration granted. (Ayes 39. Noes 0. Page 1.)", day),
        ("upper", AB1741_PASSED, day),
    ]
    assert (
        last_passage_action_with_tally("AB", log, "upper", day, 40, 0) == AB1741_PASSED
    )


def test_a_passage_before_the_reconsideration_is_never_the_repassage():
    assert last_passage_action_with_tally("SB", LOG[:2], "upper", DAY, 27, 10) is None


# AB2764 (Ahrens), Senate, 2026-08-26, real actions in order: passed 39-0, reconsideration granted 40-0, passed again 40-0.
# The "... Motion to Reconsider Reconsider" roll call (40-0) is the reconsideration vote; the real re-passage is the separate
# plain "3rd Reading AB2764 ..." roll call (40-0, already passage by its text). The reconsideration vote must stay unlabelled.
AB2764_LOG = [
    (
        "upper",
        "Read third time. Passed. Ordered to the Assembly. (Ayes 39. Noes 0. Page 5904.).",
        datetime.date(2026, 8, 26),
    ),
    (
        "upper",
        "Reconsideration granted. (Ayes 40. Noes 0. Page 5921.)",
        datetime.date(2026, 8, 26),
    ),
    (
        "upper",
        "Read third time. Passed. Ordered to the Assembly. (Ayes 40. Noes 0. Page 5921.).",
        datetime.date(2026, 8, 26),
    ),
]


def test_a_vote_with_the_reconsideration_count_is_not_labelled_even_when_it_equals_the_repassage():
    day = datetime.date(2026, 8, 26)
    assert last_passage_action_with_tally("AB", AB2764_LOG, "upper", day, 40, 0) is None
    text = (
        "3rd Reading AB2764 Ahrens et al. By Menjivar Motion to Reconsider Reconsider"
    )
    assert classify_motion("ca", text, None, None) == []
    # the real re-passage and the first passage keep their label from their own text
    assert classify_motion("ca", "3rd Reading AB2764 Ahrens et al. By Menjivar") == [
        "passage"
    ]
