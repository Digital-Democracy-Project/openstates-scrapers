"""OPEN-1668: a California floor concurrence that PASSED counts as passage (AB/SB only); a failed one gets no passage label.

Ramon, 2026-12-13: the house of origin concurring in the other house's amendments is its final passage of the bill as amended.
Wordings are verbatim from the saved 2025-26 California votes (the sheet notes-for-ramon/california-counted-list-new-rule-DRAFT-20261213.md).
The classifier cannot see the vote's result, so the scraper passes concurrence_counts (passed AND AB/SB); no conference pattern exists
because none is in the data.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402

FLOOR_CONCURRENCE = [
    "AB 1572 Alanis Concurrence in Senate Amendments",  # Assembly, 925 votes
    "Unfinished Business SB124 B. & F.R. (Wiener) Concurrence",  # Senate, 554 votes
    "Unfinished Business SB703 Richardson Concurrence",
    "AB 502 Pellerin Concurrence - Urgency Added",
    "AB 1532 Communications and Conve Concurrence - Urgency Added By BOERNER",
    "AB 175 BUDGET Concurrence in Senate Amendments By GABRIEL",
    "AB 1511 Elections Concurrence in Senate Amendments By PELLERIN",
    "AB 2076 Lowenthal Concurrence in Senate Amendments By RODRIGUEZ, C.",
    "AB 1128 Muratsuchi Concurrence in Senate Amendments",
]


@pytest.mark.parametrize("text", FLOOR_CONCURRENCE)
def test_passed_concurrence_on_a_bill_is_passage(text):
    assert classify_motion("ca", text, concurrence_counts=True) == ["passage"]


@pytest.mark.parametrize("text", FLOOR_CONCURRENCE)
def test_failed_concurrence_or_resolution_gets_no_label(text):
    # the scraper passes False for a failed vote and for a resolution; also the default
    assert classify_motion("ca", text, concurrence_counts=False) == []
    assert classify_motion("ca", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "AJR 3 Schiavo Concurrence in Senate Amendments",
        "ACR 16 Gallagher Concurrence in Senate Amendments",
        "ACA 7 Jackson Concurrence in Senate Amendments",
        "Unfinished Business SCR89 Smallwood-Cuevas Concurrence",
        "Unfinished Business SJR7 Cervantes et al. Concurrence",
    ],
)
def test_resolution_concurrence_is_never_passage_even_if_flagged(text):
    # the scraper never sets the flag for a resolution; the patterns are also bound to AB/SB text
    assert classify_motion("ca", text) == []
    assert classify_motion("ca", text, concurrence_counts=True) == []


@pytest.mark.parametrize(
    "text",
    [
        "That the Assembly amendments be concurred in",  # committee, 40 votes
        "With recommendation: That Senate amendments be concurred in.",  # committee, 49
        "With recommendation: That Senate amendments be concurred in, but first be re-referred to Com. on [Appropriations]",
    ],
)
def test_committee_be_concurred_in_stays_not_passage(text):
    assert classify_motion("ca", text, concurrence_counts=True) == []


@pytest.mark.parametrize(
    "text",
    [
        "Unfinished Business SB1023 Laird et al. Concurrence Reconsider",  # reconsideration
        "AB 100 GABRIEL Concurrence in Senate Amendments Appeal the Decision of the Speaker By DEMAIO",  # appeal
        "AB 1349 BRYAN Concurrence in Senate Amendments Move The Previous Question By AGUIAR-CURRY",  # a motion about the vote
        "AB 100 GABRIEL Concurrence in Senate Amendments Motion to Table",
        "AB 100 GABRIEL Concurrence in Senate Amendments Withdraw",
        # shapes not seen with a "By <member>" ending, kept out by the exclusion words (a motion about the vote, not the vote)
        "AB 100 GABRIEL Concurrence in Senate Amendments By DEMAIO Reconsider",
        "AB 100 GABRIEL Concurrence in Senate Amendments By DEMAIO Motion to Table",
    ],
)
def test_reconsider_appeal_table_texts_stay_excluded(text):
    assert classify_motion("ca", text, concurrence_counts=True) == []


def test_conference_wording_is_untouched():
    # OPEN-1680 added the conference rule (tests/test_ca_conference_report.py): it needs the bill named, and it does not
    # depend on the concurrence flag; a bare "Conference Report" is unlabelled with or without the flag
    for text in ("Conference Report", "From Committee on Conference: Be adopted."):
        assert classify_motion("ca", text, concurrence_counts=True) == []


@pytest.mark.parametrize(
    "text",
    [
        "AB 735 Carrillo Assembly Third Reading",
        "3rd Reading AB28 Schiavo et al. By Blakespear",
    ],
)
def test_third_reading_unchanged(text):
    assert classify_motion("ca", text) == ["passage"]
    assert classify_motion("ca", text, concurrence_counts=True) == ["passage"]


# the scraper's decision: a PASSED vote on an AB/SB only (the text carries neither fact)
from ca.bills import concurrence_can_count  # noqa: E402


@pytest.mark.parametrize(
    "measure_type,passed,expected",
    [
        ("AB", True, True),
        ("SB", True, True),
        ("AB", False, False),  # a failed concurrence (AB 1128, AB 596, AB 1231)
        ("SB", False, False),
        ("ACR", True, False),
        ("AJR", True, False),
        ("SCR", True, False),
        ("SJR", True, False),
        ("ACA", True, False),
        ("HR", True, False),
        ("SR", True, False),
    ],
)
def test_scraper_flags_only_passed_votes_on_bills(measure_type, passed, expected):
    assert concurrence_can_count(measure_type, passed) is expected
