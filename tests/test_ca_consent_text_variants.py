"""OPEN-1594: three California consent-calendar text variants the OPEN-1549 rule did not read (real 2025-26 texts).

Each vote's tally equals the same-day, same-chamber "Read third time. Passed." action, the independent oracle (the actions
are quoted from the saved scraper output).
  SB1429-SB1432 (Assembly, 2026-08-06): the committee name "Elections and Constitutional Amendments" held "amend".
  AB1511 (Assembly, 2025-05-12): the text ends "... Consent Calendar Second Day By PELLERIN".
  AB2524 (Senate, 2026-08-26): the text is only "AB2524 Gipson By Cabaldon".
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402

ACT_71 = "Read third time. Passed. (Ayes 71. Noes 0. Page 6086.) Ordered to the Senate."
ACT_1511 = (
    "Read third time. Passed. Ordered to the Senate. (Ayes 77. Noes 0. Page 1520.)"
)
ACT_2524 = (
    "Read third time. Passed. Ordered to the Assembly. (Ayes 39. Noes 0. Page 5852.)."
)

SIX = [
    (
        "SB 1429 Elections and Constitutional Amendments Consent Calendar Second Day",
        ACT_71,
    ),
    (
        "SB 1430 Elections and Constitutional Amendments Consent Calendar Second Day",
        ACT_71,
    ),
    (
        "SB 1431 Elections and Constitutional Amendments Consent Calendar Second Day",
        ACT_71,
    ),
    (
        "SB 1432 Elections and Constitutional Amendments Consent Calendar Second Day",
        ACT_71,
    ),
    ("AB 1511 Elections Consent Calendar Second Day By PELLERIN", ACT_1511),
    ("AB2524 Gipson By Cabaldon", ACT_2524),
]


@pytest.mark.parametrize("text,action", SIX)
def test_the_six_real_floor_passages_are_passage(text, action):
    assert classify_motion("ca", text, action) == ["passage"]


@pytest.mark.parametrize("text,action", SIX)
def test_without_the_same_day_passed_action_none_of_them_is_passage(text, action):
    assert classify_motion("ca", text) == []
    assert classify_motion("ca", text, "Assembly amendments concurred in.") == []


@pytest.mark.parametrize(
    "text",
    [
        # real amendment votes of the Assembly (AB379, 2025) and the same wording on a consent text
        "AB 379 Krell Assembly Second Reading Amend By SCHULTZ Set #1",
        "SB 1429 Consent Calendar Second Day Amend By SCHULTZ Set #1",
        "SB 1429 Elections and Constitutional Amendments Consent Calendar Second Day Amend By SCHULTZ Set #1",
        "SB 1429 Consent Calendar Second Day Amended",
        "SB 1429 Consent Calendar Second Day Amendment By SCHULTZ",
        "SB 1429 Consent Calendar Second Day Amendments",
        "SB 1429 Consent Calendar Second Day Amending",
        "SB 1429 Amendment Consent Calendar Second Day",
        "SB 1429 Amendments to the Bill Consent Calendar Second Day",
        "Consent Calendar 2nd SB1 Amendments By X",
        "SB 1429 Amendments Consent Calendars Consent Calendar Second Day",
        "SB 1429 Amendments Consent Calendarization Consent Calendar Second Day",
        "Special Consent SB1 Amendment By X",
        "Consent Calendar 2nd SB1 Amend By X",
        # an appeal, a table, a reconsideration, a concurrence after the consent words
        "AB 1 Smith Consent Calendar Second Day By Lee Appeal the Decision of the Speaker By Z",
        "AB 1 Smith Consent Calendar Second Day By Lee Motion to Lay on the Table By Z",
        "AB 1 Smith Consent Calendar Second Day By Lee Reconsider",
        "AB 1 Smith Consent Calendar Second Day Concurrence in Senate Amendments",
        # the bare form with another word naming another kind of vote
        "AB2524 Gipson Concurrence in Senate Amendments",
        "AB2524 Gipson Amend By Cabaldon",
        "AB2524 Gipson Third Reading By Cabaldon Appeal the Decision of the Chair By X",
        "AB2524 Gipson Reconsider By Cabaldon",
        "Do pass, by Cabaldon",
        "AB 12 Smith Second Reading By Lee",  # OPEN-1593's wording: not this ticket's rule
        "AB 12 Smith Consent By Lee",
        "AB 12 Smith Be adopted By Lee",
        "AB 12 Smith Do pass By Lee",
    ],
)
def test_amendment_appeal_and_other_votes_stay_unlabelled_even_with_a_passed_action(
    text,
):
    assert classify_motion("ca", text, ACT_71) != ["passage"]


@pytest.mark.parametrize(
    "text",
    [
        "Do pass. To Consent Calendar.",
        "Do pass as amended. To Consent Calendar.",
        "Be adopted. To Consent Calendar.",
        "SB 1 Elections and Constitutional Amendments",
        "Placed on suspense file",
    ],
)
def test_committee_texts_are_not_rescued_by_the_passed_action(text):
    assert classify_motion("ca", text, ACT_71) == []


def test_the_earlier_consent_forms_still_work():
    assert classify_motion("ca", "Consent Calendar 2nd", ACT_71) == ["passage"]
    assert classify_motion("ca", "Special Consent", ACT_71) == ["passage"]
    assert classify_motion(
        "ca", "SB 1082 Niello Consent Calendar Second Day", ACT_71
    ) == ["passage"]
    assert classify_motion("ca", "Special Consent AB12 Smith By Lee", ACT_71) == [
        "passage"
    ]
