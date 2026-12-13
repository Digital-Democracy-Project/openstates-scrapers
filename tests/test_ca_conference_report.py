"""OPEN-1680: a California floor vote adopting or rejecting a conference report on an AB/SB is passage, whatever the result.

Ramon, 2026-12-13 ("Yes, count them"): adoption AND rejection count, bills only, resolutions out. The wordings are verbatim from the
BILL_MOTION_TBL lookup of the saved 2025-26 California bulk file (153 conference motion rows, 2001 to 2019; the last is AB 74 Ting,
2019-06-13). No 2025-26 vote uses one, so no vote-table row of a conference vote was seen. The classifier needs no result flag and no
scraper gate: both wordings name the bill, and the AB/SB anchor keeps resolutions out.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402

# verbatim, both wordings (A: "<BILL> <Author> Conference Report [By <mover>]", B: "Conference Report(s) <BILL> <Author> [By <mover>]")
FLOOR_CONFERENCE = [
    "AB 74 Ting Conference Report",
    "Conference Report AB74 Ting By Mitchell",
    "SB 901 Dodd Conference Report By HOLDEN",
    "Conference Report SB901 Dodd et al.",
    "SB 840 Mitchell Conference Report By TING",
    "Conference Report SB840 Mitchell",
    "AB 97 TING Conference Report",
    "Conference Report AB97 Ting By Mitchell",
    "SB 826 B. & F. R. Conference Report By TING",
    "Conference Report SB826 Leno",
    "SB 2 Hernandez Conference Report By BONTA Second Extraordinary Session",
    "Conference Report SB2 Hernandez",
    "AB 1 THURMOND Conference Report Second Extraordinary Session",
    "Conference Report AB1 Thurmond, et al. By Beall",
    "AB 1801 Laird  Conference Report-Urgency Added",
    "Conference Reports AB16 Hertzberg By Alpert Urgency Clause",
    "SB 160 CONFERENCE REPORT URGENCY ADDED BY DUCHENY",
    "Conference Reports SB160 Peace Urgency Clause Budget Bill",
    "sb2 burton  conference report  by frommer",
    "conference reports ab1749 committee on budget (steinberg) urgency clause",
]


@pytest.mark.parametrize("text", FLOOR_CONFERENCE)
def test_floor_conference_report_vote_is_passage(text):
    assert classify_motion("ca", text) == ["passage"]


@pytest.mark.parametrize(
    "text",
    [
        # verbatim committee motions and calendar rows: not a floor vote on the report
        "From Committee on Conference: Be adopted.",
        "From Conference Committee: Be adopted.",
        "From Conference Committee: With recommendation: That Senate amendments be concurred in and that the bill be further amended.",
        "In Conference AB1740 Ducheny Urgency Clause",
        "In Conference SB802 Committee on E. & R. (Perata)",
        # verbatim: a motion about the vote, not the vote
        "Conference Reports SB77 Ducheny Reconsider",
        "conference reports ab1749 committee on budget (steinberg) reconsider",
        "AB 340 FURUTANI Conference Report Appeal the Decision of the Chair By DONNELLY",
        "Conference Reports SB488 Correa Concurrence",
        # made up (no resolution conference vote exists in the data): resolutions are out
        "ACR 16 Gallagher Conference Report",
        "Conference Report SJR7 Cervantes",
        "SCR 89 Smallwood-Cuevas Conference Report By X",
        # made up: a reconsider, a withdrawal-style and a refer form on a bill
        "AB 74 Ting Conference Report Reconsider",
        "Conference Report AB74 Ting Reconsider",
        "AB 74 Ting Conference Report Motion to Reconsider",
        "AB 74 Ting Refer Conference Report to Committee",
        "AB 74 Ting Conference Report Withdraw",
        "Conference Report AB74 Ting Withdrawn",
        "AB 74 Ting Conference Report Referred to Committee",
        "AB 74 Ting Conference Report Rule 51",
    ],
)
def test_committee_calendar_motion_and_resolution_forms_get_no_label(text):
    assert classify_motion("ca", text) == []


def test_the_conference_rule_does_not_change_third_reading_or_concurrence():
    assert classify_motion("ca", "3rd Reading AB1741 Pacheco By Rubio") == ["passage"]
    assert (
        classify_motion("ca", "AB 1572 Alanis Concurrence in Senate Amendments") == []
    )
    assert classify_motion(
        "ca",
        "AB 1572 Alanis Concurrence in Senate Amendments",
        concurrence_counts=True,
    ) == ["passage"]
