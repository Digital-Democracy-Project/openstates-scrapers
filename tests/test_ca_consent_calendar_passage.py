"""OPEN-1426 (BROKER-732): consent-calendar floor passage in California.

tests/fixtures/ca_open1426/trial2_votes_with_actions.json is the 12-01 trial-2 sample (236 vote events, 50 Senate bills):
each vote's motion text, chamber, stored label, yes count and the bill's own actions of the same day and chamber (no voter
names). The rule's independent oracle is the legislature's own action: a floor vote is bill passage when the bill's action
that day reads "Read third time. [Urgency clause adopted.] Passed. (Ayes N ...)" with N equal to the vote's yes count.
"""
import datetime
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from ca.bills import same_day_passage_action, strip_session_suffix  # noqa: E402

HERE = os.path.dirname(__file__)
with open(
    os.path.join(HERE, "fixtures", "ca_open1426", "trial2_votes_with_actions.json")
) as fh:
    VOTES = json.load(fh)

CONSENT = re.compile(
    r"^(consent calendar 2nd\b|special consent\b)|consent calendar second day$", re.I
)
PASSED = re.compile(
    r"^read third time\.( urgency clause adopted\.)? passed\. \(ayes (\d+)\.", re.I
)


def passed_action(row):
    """The same selection ca/bills.py makes: the same-day, same-chamber 'Read third time ... Passed.' action."""
    return next(
        (a for a in row["same_day_actions"] if re.match(PASSED, a.strip())), None
    )


def label(row):
    return classify_motion("ca", row["motion_text"], passed_action(row))


def consent_rows():
    return [
        r
        for r in VOTES
        if CONSENT.search(r["motion_text"])
        and not r["motion_text"].startswith("Do pass")
    ]


def test_the_sample_is_the_trial2_read():
    assert len(VOTES) == 236
    assert len(consent_rows()) == 8


def test_the_seven_consent_floor_passages_are_now_passage():
    rows = [r for r in consent_rows() if passed_action(r)]
    assert len(rows) == 7
    for r in rows:
        # independent oracle: the action's own Ayes equal the vote's yes count
        assert int(PASSED.match(passed_action(r).strip()).group(2)) == r["yes"]
        assert label(r) == ["passage"], r["motion_text"]
    assert {r["bill"] for r in rows} == {
        "SB1005",
        "SB1008",
        "SB1015",
        "SB1017",
        "SB1022",
        "SB1029",
    }


def test_special_consent_that_is_a_concurrence_is_not_passage():
    (row,) = [r for r in consent_rows() if not passed_action(r)]
    assert row["bill"] == "SB1017" and row["date"] == "2026-08-27"
    assert any("concurred in" in a for a in row["same_day_actions"])
    assert label(row) == []
    # and the words alone never label it
    assert classify_motion("ca", row["motion_text"]) == []


def test_every_other_stored_text_classifies_as_before():
    consent = {id(r) for r in consent_rows()}
    for r in VOTES:
        if id(r) in consent:
            continue
        # as before = the rule without the action; the action never changes a non-consent text
        assert label(r) == classify_motion("ca", r["motion_text"]), r["motion_text"]


def test_a_committee_do_pass_to_consent_calendar_stays_not_passage():
    rows = [
        r
        for r in VOTES
        if r["motion_text"].startswith("Do pass") and "onsent" in r["motion_text"]
    ]
    assert len(rows) >= 10
    for r in rows:
        assert label(r) == []
        # even if a same-day passage action existed
        assert (
            classify_motion(
                "ca", r["motion_text"], "Read third time. Passed. (Ayes 5. Noes 0.)"
            )
            == []
        )


PASS_ACT = (
    "Read third time. Passed. (Ayes 37. Noes 0. Page 3699.) Ordered to the Assembly."
)


@pytest.mark.parametrize(
    "text",
    [
        "Consent Calendar 2nd Amend By SANCHEZ Set #1",
        "SB 7 Smith Consent Calendar Second Day Appeal the Decision of the Speaker By Lee",
        "Special Consent SB1 Concurrence",
        "Consent Calendar 2nd Motion to Lay on the Table By Lee",
        "Special Consent SB1 Reconsideration",
        "Consent Calendar 2nd Motion to Reconsider By Lee",
        "Consent Calendar 2nd Withdrawn By Lee",
        "Special Consent SB 9 Withdrawn",
        "Be ordered to Consent Calendar",
    ],
)
def test_a_suffix_naming_an_amendment_appeal_concurrence_or_table_is_not_passage(text):
    assert classify_motion("ca", text, PASS_ACT) == []


@pytest.mark.parametrize(
    "text",
    [
        "Consent Calendar 2nd",
        "special consent SB9 X et al.",
        "AB 3 X Consent Calendar Second Day",
        "Consent Calendar Second Day",
    ],
)
def test_the_three_wordings_need_the_passage_action(text):
    assert classify_motion("ca", text, PASS_ACT) == ["passage"]
    assert classify_motion("ca", text) == []
    assert classify_motion("ca", text, "Assembly amendments concurred in.") == []
    assert (
        classify_motion("ca", text, "Read third time and amended.") == []
    )  # an amendment, not passage


DAY = datetime.date(2026, 8, 27)


@pytest.mark.parametrize(
    "measure_type", ["SCR", "ACR", "AJR", "SJR", "ACA", "SCA", "HR", "SR"]
)
# the scraper fetches only AB, ACA, ACR, AJR, HR, SB, SCA, SCR, SJR, SR and GRP (ca/bills.py bill_types): no extraordinary-session
# ABX/SBX types exist in its data, and the title branch (bills.py: measure_type in ("AB", "SB")) already draws the same line
def test_a_resolution_never_gets_a_passage_action(measure_type):
    """Only bills count: a consent-calendar resolution is never bill passage, even if its action read 'Passed.'"""
    seen = {("upper", PASS_ACT, DAY)}
    assert same_day_passage_action(measure_type, seen, "upper", DAY) is None
    # so the vote's label stays empty
    assert classify_motion("ca", "Consent Calendar 2nd", None) == []


@pytest.mark.parametrize("measure_type", ["AB", "SB"])
def test_a_bill_gets_its_same_day_same_chamber_passage_action(measure_type):
    seen = {("upper", PASS_ACT, DAY), ("lower", "Read first time.", DAY)}
    assert same_day_passage_action(measure_type, seen, "upper", DAY) == PASS_ACT
    assert same_day_passage_action(measure_type, seen, "lower", DAY) is None
    assert (
        same_day_passage_action(measure_type, seen, "upper", datetime.date(2026, 8, 28))
        is None
    )


# OPEN-1549: the scraper classifies the motion text after its " Regular Session" ending is removed (real raw texts, 2025-26)
NIELLO = "SB 1082 Niello Consent Calendar Second Day Regular Session"
NIELLO_ACT = (
    "Read third time. Passed. (Ayes 71. Noes 0. Page 6086.) Ordered to the Senate."
)


def classify_as_scraper(raw, action=None):
    return classify_motion("ca", strip_session_suffix(raw), action)


def test_second_house_consent_calendar_second_day_with_session_suffix_is_passage():
    # the raw text, as the scraper used to pass it, is refused: this is the bug
    assert classify_motion("ca", NIELLO, NIELLO_ACT) == []
    assert classify_as_scraper(NIELLO, NIELLO_ACT) == ["passage"]


def test_extraordinary_session_suffix_is_stripped_too():
    raw = "SB 1 Smith Consent Calendar Second Day Extraordinary Session"
    assert classify_as_scraper(raw, NIELLO_ACT) == ["passage"]


def test_session_suffix_without_a_same_day_passage_action_is_still_not_passage():
    assert classify_as_scraper(NIELLO) == []
    assert classify_as_scraper(NIELLO, "Assembly amendments concurred in.") == []


@pytest.mark.parametrize(
    "word",
    [
        "Amend",
        "Concurrence",
        "Appeal the Decision of the Speaker",
        "Table",
        "Reconsider",
        "Withdrawn",
    ],
)
def test_the_refused_consent_texts_stay_refused_with_the_suffix(word):
    raw = "SB 1082 Niello Consent Calendar Second Day %s By Lee Regular Session" % word
    assert classify_as_scraper(raw, NIELLO_ACT) == []


@pytest.mark.parametrize(
    "raw", ["Consent Calendar 2nd", "Special Consent SB9 X et al."]
)
def test_the_other_two_wordings_behave_as_before(raw):
    assert classify_as_scraper(raw, NIELLO_ACT) == ["passage"]
    assert classify_as_scraper(raw + " Regular Session", NIELLO_ACT) == ["passage"]
