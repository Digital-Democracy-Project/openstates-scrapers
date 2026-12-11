"""OPEN-1593: California floor passage titled "2nd Reading ..." / "... Senate Second Reading ..." (real 2025-26 votes).

Each is the chamber's floor vote on the bill; the independent oracle is the legislature's own same-day, same-chamber
"Read third time. Passed. (Ayes N. Noes M." action whose count equals the vote's (quoted from the saved scraper output):
  AB825 Senate 2025-09-13 34-0, AB870 Senate 2025-09-12 38-0 (examples named in the ticket), SB851 Assembly "Senate Second Reading".
"""
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from ca.bills import same_day_passage_action_with_count  # noqa: E402

DAY = datetime.date(2025, 9, 13)
ACT_34 = (
    "Read third time. Passed. (Ayes 34. Noes 0. Page 3436.) Ordered to the Assembly."
)
ACT_URG = "Read third time. Urgency clause adopted. Passed. (Ayes 30. Noes 5. Page 9.)"
LOG = [
    ("upper", "Read second time. Ordered to third reading.", DAY),
    ("upper", ACT_34, DAY),
    ("lower", "In Assembly. Concurrence in Senate amendments pending.", DAY),
]

# (text, yes, no): the real roll calls (Senate unless "Senate Second Reading", which is the Assembly's vote on SB851)
REAL = [
    ("2nd Reading AB825 Petrie-Norris et al. By Becker", 34, 0),
    ("2nd Reading AB715 Zbur et al. By Wiener", 35, 0),
    ("2nd Reading AB870 Hadwick By Seyarto", 38, 0),
    ("2nd Reading AB1207 Irwin et al. By Limón Urgency Clause", 29, 6),
    ("2nd Reading AB596 Ortega By Cervantes", 26, 9),
    ("SB 851 Cervantes Senate Second Reading By Pellerin", 60, 19),
]


def log_for(yes, no):
    act = f"Read third time. Passed. (Ayes {yes}. Noes {no}. Page 3436.) Ordered to the Assembly."
    return [
        ("upper", "Read second time. Ordered to third reading.", DAY),
        ("upper", act, DAY),
        ("lower", act, DAY),
    ]


def label(text, yes, no, log=None, measure="AB", chamber="upper", real=None):
    log = log if log is not None else log_for(*(real or (yes, no)))
    action = same_day_passage_action_with_count(measure, log, chamber, DAY, yes, no)
    return classify_motion("ca", text, None, None, action)


@pytest.mark.parametrize("text,yes,no", REAL)
def test_a_reading_titled_floor_vote_with_the_passage_count_is_passage(text, yes, no):
    assert label(
        text, yes, no, chamber="lower" if "Senate Second" in text else "upper"
    ) == ["passage"]


@pytest.mark.parametrize("text,yes,no", REAL)
def test_the_same_text_with_another_count_is_not_passage(text, yes, no):
    assert label(text, yes + 1, no, real=(yes, no)) == []
    assert label(text, yes, no + 1, real=(yes, no)) == []


@pytest.mark.parametrize("text,yes,no", REAL)
def test_without_a_passage_action_it_is_not_passage(text, yes, no):
    assert label(text, yes, no, log=[("upper", "Read first time.", DAY)]) == []
    assert classify_motion("ca", text) == []
    assert (
        classify_motion("ca", text, ACT_34) == []
    )  # the looser same-day action alone is not enough


@pytest.mark.parametrize(
    "text",
    [
        "AB 379 Krell Assembly Second Reading Amend By SCHULTZ Set #1",
        "AB 379 Krell Assembly Second Reading Amend By SCHULTZ Set #1 Appeal the Decision of the Speaker By MACEDO",
        "AB 379 Krell Assembly Second Reading Amend By SCHULTZ Set #1 Motion to Lay on the Table By MACEDO",
        "2nd Reading AB825 Petrie-Norris Concurrence By Becker",
        "2nd Reading AB825 Petrie-Norris By Becker Reconsider",
        "Be ordered to second reading",
        "Do pass. To second reading.",
        "1st Reading AB825 Petrie-Norris By Becker",
        "2nd Reading SR115 Cabaldon",
        "Second Reading",
    ],
)
def test_amendments_appeals_committee_texts_and_non_bills_stay_unlabelled(text):
    assert label(text, 34, 0) == []


def test_a_resolution_never_gets_a_count_action():
    assert same_day_passage_action_with_count("SCR", LOG, "upper", DAY, 34, 0) is None


def test_the_helper_matches_chamber_day_and_count():
    assert same_day_passage_action_with_count("AB", LOG, "upper", DAY, 34, 0) == ACT_34
    assert same_day_passage_action_with_count("AB", LOG, "lower", DAY, 34, 0) is None
    other_day = datetime.date(2025, 9, 14)
    assert (
        same_day_passage_action_with_count("AB", LOG, "upper", other_day, 34, 0) is None
    )
    assert same_day_passage_action_with_count("AB", LOG, "upper", DAY, 34, 1) is None


def test_an_urgency_clause_action_and_an_earlier_of_two_passage_actions_are_found():
    log = [("upper", ACT_URG, DAY), ("upper", ACT_34, DAY)]
    assert same_day_passage_action_with_count("SB", log, "upper", DAY, 30, 5) == ACT_URG
    assert same_day_passage_action_with_count("SB", log, "upper", DAY, 34, 0) == ACT_34


def test_an_action_without_a_count_matches_nothing():
    log = [("upper", "Read third time. Passed.", DAY)]
    assert same_day_passage_action_with_count("AB", log, "upper", DAY, 34, 0) is None


def test_the_third_reading_rule_is_untouched():
    assert classify_motion("ca", "3rd Reading AB825 Petrie-Norris By Becker") == [
        "passage"
    ]
    assert classify_motion(
        "ca", "SB 1 Smith Third Reading By Lee", None, None, ACT_34
    ) == ["passage"]


def test_the_scraper_hands_the_rule_the_count_action():
    src = open(
        os.path.join(os.path.dirname(__file__), "..", "scrapers", "ca", "bills.py")
    ).read()
    assert "same_day_passage_action_with_count(" in src
    assert "passed_action, tally_action, count_action" in " ".join(src.split())
