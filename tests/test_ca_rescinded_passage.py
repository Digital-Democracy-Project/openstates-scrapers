"""OPEN-1621: a floor passage the legislature later rescinded is not a passage vote.

Real data (saved scraper output of the 2025-26 session; the actions below are the bills' own, in order):
  AB1447  Assembly passed 2025-05-08; Senate passed 2025-07-17 (consent calendar); 2026-08-10 (Senate) "Action rescinded
          whereby the bill was read third time, passed, and to Assembly." = the Senate's passage undone.
  SB1189  Senate passed 2026-04-16; Assembly passed 2026-06-15; 2026-07-02 (Senate) "Action rescinded whereby bill was read third
          time, passed, and ordered to the Senate." = the Assembly's passage undone.
  SB493   Senate passed 2025-05-29; Assembly passed 2025-08-28; 2026-06-08 (Senate) the same rescission = the Assembly's passage.
The independent oracle is the bill's own action list: the chamber whose passage the rescission names has no standing passage.
"""
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from ca.bills import (  # noqa: E402
    last_passage_action_with_tally,
    rescinded_passage_action,
    same_day_passage_action,
    same_day_passage_action_with_count,
)

D = datetime.date

AB1447 = [
    ("lower", "Read third time. Passed. Ordered to the Senate. (Ayes 69. Noes 0. Page 1487.)", D(2025, 5, 8)),
    ("upper", "Read third time. Passed. Ordered to the Assembly. (Ayes 35. Noes 0. Page 2138.).", D(2025, 7, 17)),
    ("upper", "Action rescinded whereby the bill was read third time, passed, and to Assembly.", D(2026, 8, 10)),
    ("upper", "Read third time and amended. Ordered to second reading.", D(2026, 8, 10)),
]  # fmt: skip
SB1189 = [
    ("upper", "Read third time. Passed. (Ayes 38. Noes 0. Page 3920.) Ordered to the Assembly.", D(2026, 4, 16)),
    ("lower", "Read third time. Passed. (Ayes 77. Noes 0. Page 5706.) Ordered to the Senate.", D(2026, 6, 15)),
    ("upper", "Action rescinded whereby bill was read third time, passed, and ordered to the Senate.", D(2026, 7, 2)),
]  # fmt: skip
SB493 = [
    ("upper", "Read third time. Passed. (Ayes 38. Noes 0. Page 1319.) Ordered to the Assembly.", D(2025, 5, 29)),
    ("lower", "Read third time. Passed. (Ayes 75. Noes 1. Page 2773.) Ordered to the Senate.", D(2025, 8, 28)),
    ("upper", "Action rescinded whereby bill was read third time, passed, and ordered to the Senate.", D(2026, 6, 8)),
    ("lower", "Read third time and amended.", D(2026, 6, 11)),
]  # fmt: skip


def label(mt, log, chamber, day, text, yes, no):
    """The labelling the scraper does for one roll call (ca/bills.py)."""
    return classify_motion(
        "ca",
        text,
        same_day_passage_action(mt, set(log), chamber, day),
        last_passage_action_with_tally(mt, log, chamber, day, yes, no),
        same_day_passage_action_with_count(mt, log, chamber, day, yes, no),
        rescinded_passage_action(mt, log, chamber, day),
    )


# (bill type, log, chamber, date, saved roll-call text, yes, no, label)
REAL = [
    # the rescinded passages: no label
    ("AB", AB1447, "upper", D(2025, 7, 17), "Consent Calendar 2nd", 35, 0, []),
    ("SB", SB1189, "lower", D(2026, 6, 15), "SB 1189 Valladares Consent Calendar Second Day", 77, 0, []),
    ("SB", SB493, "lower", D(2025, 8, 28), "SB 493 Becker Senate Third Reading By Wilson", 75, 1, []),
    # the other chamber's passage of the same bills stands
    ("AB", AB1447, "lower", D(2025, 5, 8), "AB 1447 Gipson Consent Calendar Second Day", 69, 0, ["passage"]),
    ("SB", SB1189, "upper", D(2026, 4, 16), "Consent Calendar 2nd SB1189 Valladares et al.", 38, 0, ["passage"]),
    ("SB", SB493, "upper", D(2025, 5, 29), "3rd Reading SB493 Becker et al.", 38, 0, ["passage"]),
]  # fmt: skip


@pytest.mark.parametrize("mt,log,chamber,day,text,yes,no,expected", REAL)
def test_real_bills(mt, log, chamber, day, text, yes, no, expected):
    assert label(mt, log, chamber, day, text, yes, no) == expected


def test_which_chamber_the_rescission_names():
    # filed under the Senate, but "to the Senate" undoes the Assembly's passage, "to Assembly" the Senate's
    assert rescinded_passage_action("SB", SB493, "lower", D(2025, 8, 28))
    assert rescinded_passage_action("SB", SB493, "upper", D(2025, 5, 29)) is None
    assert rescinded_passage_action("AB", AB1447, "upper", D(2025, 7, 17))
    assert rescinded_passage_action("AB", AB1447, "lower", D(2025, 5, 8)) is None


def test_repassage_after_the_rescission_stands():
    log = SB493 + [
        ("lower", "Read third time. Passed. (Ayes 70. Noes 2.) Ordered to the Senate.", D(2026, 9, 1)),
    ]  # fmt: skip
    assert rescinded_passage_action("SB", log, "lower", D(2025, 8, 28))
    assert rescinded_passage_action("SB", log, "lower", D(2026, 9, 1)) is None
    assert label("SB", log, "lower", D(2026, 9, 1), "SB 493 Becker Senate Third Reading By Wilson", 70, 2) == ["passage"]  # fmt: skip


def test_same_day_order():
    passed = ("lower", "Read third time. Passed. (Ayes 5. Noes 0.)", D(2026, 1, 5))
    resc = ("upper", "Action rescinded whereby bill was read third time, passed, and ordered to the Senate.", D(2026, 1, 5))  # fmt: skip
    # rescinded after the passage the same day: undone
    assert rescinded_passage_action("AB", [passed, resc], "lower", D(2026, 1, 5))
    # rescinded before the day's passage (a re-passage): the passage stands
    assert (
        rescinded_passage_action("AB", [resc, passed], "lower", D(2026, 1, 5)) is None
    )


def test_only_bills_and_only_passage():
    assert rescinded_passage_action("ACR", SB493, "lower", D(2025, 8, 28)) is None
    # a committee vote is not touched
    assert classify_motion("ca", "Do pass.", None, None, None, SB493[2][1]) == []
    assert classify_motion("ca", "Do pass and be re-referred to the Committee on [Appropriations]", "From committee: Do pass.", None, None, SB493[2][1]) == []  # fmt: skip
