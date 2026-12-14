"""OPEN-1693: a California Senate "Special Consent" / "W/O REF. TO FILE" vote on the day of the chamber's own
"amendments concurred in." action is the concurrence, labelled passage (Joint Rule 29; Ramon, 2026-12-14: "Count them").

Texts, actions and tallies are verbatim from the govbot 2025-26 California data (SB111, SB194, SB114, SB886, SB1098, SB16,
SB1208, SB1046). The scraper passes the action only for a PASSED vote on an AB/SB (same_day_concurrence_action).
"""
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from ca.bills import same_day_concurrence_action  # noqa: E402

ACT = "Assembly amendments concurred in. (Ayes 29. Noes 9.) Ordered to engrossing and enrolling."


@pytest.mark.parametrize(
    "text,action",
    [
        ("W/O REF. TO FILE", ACT),  # SB111, SB114, SB886, SB1098, SB16
        ("W/O REF. TO FILE SB194 B. & F.R.", ACT),  # SB194
        ("Special Consent", ACT),  # SB1208 (action Ayes 39, vote 40)
        ("Special Consent SB1046 Blakespear et al.", ACT),  # SB1046
        ("W/O REF. TO FILE (Urgency Clause)", ACT),  # SB254
        ("Special Consent (Urgency Clause)", "Urgency clause adopted. " + ACT),
        ("W/O REF. TO FILE SB1203 Smallwood-Cuevas", ACT),
    ],
)
def test_consent_text_with_same_day_concurrence_action_is_passage(text, action):
    assert classify_motion("ca", text, concurrence_action=action) == ["passage"]


@pytest.mark.parametrize(
    "text",
    ["W/O REF. TO FILE", "Special Consent", "Special Consent SB1046 Blakespear et al."],
)
def test_without_the_action_it_stays_unlabelled(text):
    # the 39 first-passage consent cases that have no concurrence action that day, and any consent vote before it was passed here
    assert classify_motion("ca", text) == []
    assert classify_motion("ca", text, concurrence_action=None) == []


@pytest.mark.parametrize(
    "text",
    [
        "Special Consent Reconsider",
        "W/O REF. TO FILE Appeal the Decision of the Chair",
        "Special Consent Motion to Table",
        "W/O REF. TO FILE Withdraw",
        "Special Consent Move The Previous Question",
        "Do pass as amended",
        "Placed on suspense file",
        "AB 1572 Alanis Concurrence in Senate Amendments",  # #616 needs concurrence_counts, not this action
    ],
)
def test_other_texts_are_not_labelled_by_the_action(text):
    assert classify_motion("ca", text, concurrence_action=ACT) == []


def test_a_non_concurrence_action_string_never_labels():
    for action in (
        "Read third time. Passed. (Ayes 29. Noes 9.)",
        "Concurrence in Assembly amendments pending. May be considered on or after June 29 pursuant to Assembly Rule 77.",
        "Assembly refused to concur in Senate amendments.",
    ):
        assert classify_motion("ca", "Special Consent", concurrence_action=action) == []


def test_first_passage_consent_keeps_its_existing_label():
    # the existing OPEN-1426 rule (same-day third-reading action) is untouched, with or without the new argument
    bill_action = "Read third time. Passed. (Ayes 39. Noes 0.) Ordered to the Assembly."
    assert classify_motion("ca", "Special Consent", bill_action) == ["passage"]
    assert classify_motion(
        "ca", "Special Consent", bill_action, concurrence_action=None
    ) == ["passage"]


LOG = [
    (
        "upper",
        "Read third time. Passed. (Ayes 38. Noes 0.)",
        datetime.date(2026, 5, 20),
    ),
    ("upper", ACT, datetime.date(2026, 8, 28)),
    (
        "lower",
        "Senate amendments concurred in. (Ayes 70. Noes 0.)",
        datetime.date(2026, 8, 25),
    ),
    (
        "upper",
        "Urgency clause adopted. Assembly amendments concurred in.",
        datetime.date(2026, 6, 29),
    ),
    (
        "upper",
        "Concurrence in Assembly amendments pending.",
        datetime.date(2026, 8, 30),
    ),
]
D = datetime.date


@pytest.mark.parametrize(
    "mt,passed,chamber,date,found",
    [
        ("SB", True, "upper", D(2026, 8, 28), True),
        ("SB", True, "upper", D(2026, 6, 29), True),  # urgency wording
        (
            "AB",
            True,
            "lower",
            D(2026, 8, 25),
            True,
        ),  # the Assembly wording, same chamber
        ("SB", False, "upper", D(2026, 8, 28), False),  # a failed vote
        ("SCR", True, "upper", D(2026, 8, 28), False),  # a resolution
        ("SJR", True, "upper", D(2026, 8, 28), False),
        ("SB", True, "lower", D(2026, 8, 28), False),  # the other chamber
        ("SB", True, "upper", D(2026, 8, 29), False),  # another day
        ("SB", True, "upper", D(2026, 5, 20), False),  # a third-reading day
        ("SB", True, "upper", D(2026, 8, 30), False),  # "pending" is not concurred
    ],
)
def test_scraper_finds_the_same_day_same_chamber_concurrence_action(
    mt, passed, chamber, date, found
):
    got = same_day_concurrence_action(mt, passed, LOG, chamber, date)
    assert (got is not None) is found


@pytest.mark.parametrize(
    "text,expected",
    [
        # unlisted motion texts: the concurrence_action rule names only "special consent" and "w/o ref. to file"
        ("Consent Calendar", []),
        ("Consent Calendar 2nd", []),
        ("Special Order", []),
        ("Unfinished Business", []),
        ("Do pass", []),
        ("Not special consent at all", []),  # the phrase mid-string
        ("Mr. Special Consent", []),
        ("Special Consentx", []),  # \b after the phrase
        # already passage by the existing third-reading rule, with or without the action: the new rule adds nothing
        ("Third Reading", ["passage"]),
        ("Third reading: passed", ["passage"]),
    ],
)
def test_unlisted_motion_text_is_not_widened_by_the_action(text, expected):
    # the label with the same-day concurrence action equals the label without it, so only a text the rule names can change
    assert classify_motion("ca", text, concurrence_action=ACT) == expected
    assert classify_motion("ca", text) == expected
