"""OPEN-1145: Alaska's roll calls are labelled from the journal's action line, by the "ak" block of
scrapers/config/motion_classification.yaml.

tests/fixtures/ak_open1145/motion_texts.json is the prod agent's read of the 100-bill probe sample (dev-probe-ak-20261201-v110-100:
327 roll calls, 325 distinct texts, 2026-12-01): each motion text as stored (the journal number and, on an amendment line,
a line break and spaces after "#"), pass/fail and the number of roll calls. Counts only. The scraper labelled every roll
call "passage" before.
"""
import datetime
import json
import os
import re
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ak.bills import AKBillScraper  # noqa: E402
from classify_motion import classify_motion  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

with open(
    os.path.join(
        os.path.dirname(__file__), "fixtures", "ak_open1145", "motion_texts.json"
    )
) as fh:
    SAMPLE = json.load(fh)


def wording(text):
    """The text with its numbers, vote counts and journal number taken out: what the rule reads."""
    t = re.sub(r"#.*$", "", text, flags=re.S)
    t = re.sub(r"\b[YNEA]\d*-?(?=\s|$)", "", t)
    return re.sub(r"\s+", " ", re.sub(r"\d+", "N", t)).strip()


# the wording of every roll call in the sample and the label it must get (written from the journal's words, not from
# the rule): a vote on the bill, a vote on the other chamber's amendments or a conference report, or none of them
PASSAGE = {
    "(H) PASSED",
    "(S) PASSED",
    "(H) PASSED ON RECONSIDERATION",
    "(S) PASSED ON RECONSIDERATION",
    "(H) CONCUR AM OF (S)",
    "(H) FAILED CONCUR (S) AM",
    "(H) CC REPORT ADOPTED CCS HB N",
    "(S) CC REPORT ADOPTED CCS HB N",
    # OPEN-1684: the joint session's veto vote (Ramon, 2026-12-13, "count it")
    "(H) GOVERNOR VETO OVERRIDDEN",
    "(H) GOVERNOR VETO SUSTAINED",
}


def test_the_sample_is_the_whole_read():
    assert sum(r["events"] for r in SAMPLE) == 327 and len(SAMPLE) == 325


def test_every_sample_roll_call_gets_the_label_its_wording_names():
    labelled = {}
    for row in SAMPLE:
        label = classify_motion("ak", row["motion_text"])
        labelled.setdefault(wording(row["motion_text"]), set()).add(tuple(label))
    # one label per wording, and passage exactly for the wordings above
    assert all(len(v) == 1 for v in labelled.values())
    passage = {w for w, v in labelled.items() if v == {("passage",)}}
    assert passage == {w for w in labelled if w in PASSAGE}
    assert PASSAGE <= set(labelled)  # every wording named above was in the sample


def test_the_sample_has_106_passage_roll_calls_of_327():
    n = sum(
        r["events"]
        for r in SAMPLE
        if classify_motion("ak", r["motion_text"]) == ["passage"]
    )
    assert n == 106


@pytest.mark.parametrize(
    "text,expected",
    [
        ("(H) PASSED Y35 N2 E3 #702", ["passage"]),
        ("(S) PASSED Y19 N- A1 #1370", ["passage"]),
        ("(S) PASSED ON RECONSIDERATION Y11 N9 #834", ["passage"]),
        ("(H) CONCUR AM OF (S) Y21 N16 E3 #660", ["passage"]),
        ("(H) FAILED CONCUR (S) AM Y10 N29 E1 #2000", ["passage"]),
        ("(H) CC REPORT ADOPTED Y30 N9 CCS HB 53 #3000", ["passage"]),
        # OPEN-1341: a whole-chamber vote on the bill or resolution that lost (the five stored in the 34th Legislature)
        ("(S) FAILED PASSAGE Y9 N11 #2837", ["passage"]),
        ("(H) FAILED PASSAGE Y23 N16 E1 #1939", ["passage"]),
        ("(H) FAILED PASSAGE Y21 N19 #1179", ["passage"]),
        ("(S) FAILED PASSAGE Y12 N7 A1 #2060", ["passage"]),
        ("(H) FAILED PASSAGE Y25 N12 E3 #662", ["passage"]),
        # unchanged by OPEN-1341: a lost concur vote was already labelled passage by the OPEN-1145 rule (the broker excludes it)
        ("(H) FAILED CONCUR (S) AM Y17 N23 #2135", ["passage"]),
        # not passage
        ("(H) AM NO 3 FAILED Y9 N28 E3 #\r\n      686", []),
        ("(H) AM NO 7 ADOPTED Y21 N19 #\r\n      725", []),
        ("(H) EFFECTIVE DATE(S) ADOPTED Y28 N12 #939", []),
        ("(H) EFFECTIVE DATE(S) FAILED Y10 N30 #940", []),
        ("(H) CC REPORT FAILED Y19 N19 E2 #3182", []),
        ("(H) AM NO 5 FAILED Y9 N28 E3 #\r\n      686", []),
        ("(H) FAILED RECEDE (S) AM Y10 N29 E1 #2001", []),
        ("(H) CBRF SECTION(S) FAILED Y20 N20 #1", []),
        ("(H) RESCIND ACTION (FAILING) AM 3 PASSED Y20 N20 #4", []),
        ("(H) DISCHARGE FROM EDC, RULE 23(D), PASSED Y25 N14 E1 #5", []),
        ("(S) RECON SAME DAY VOTE Y10 N10 - IN 3RD RDG #6", []),
        ("(H) MOTION TO ADJOURN FAILED Y10 N29 E1 #7", []),
        # OPEN-1684: the joint session's veto vote, verbatim from the 34th Legislature (all 12 stored events)
        ("(H) GOVERNOR VETO SUSTAINED Y33 N27 #850", ["passage"]),
        ("(H) GOVERNOR VETO OVERRIDDEN Y46 N14 #1334", ["passage"]),
        ("(H) GOVERNOR VETO OVERRIDDEN Y45 N14 E1 #1403", ["passage"]),
        ("(S) GOVERNOR VETO OVERRIDDEN Y43 N16 E1 #1434", ["passage"]),
        ("(S) GOVERNOR VETO SUSTAINED Y35 N25 #1501", ["passage"]),
        ("(S) GOVERNOR VETO SUSTAINED Y38 N22 #2469", ["passage"]),
        ("(H) GOVERNOR VETO SUSTAINED Y33 N27 #2911", ["passage"]),
        ("(S) GOVERNOR VETO SUSTAINED Y38 N22 #3039", ["passage"]),
        ("(H) GOVERNOR VETO OVERRIDDEN Y43 N17 #3106", ["passage"]),
        ("(S) GOVERNOR VETO SUSTAINED Y39 N21 #3041", ["passage"]),
        ("(H) GOVERNOR VETO OVERRIDDEN Y45 N15 #3104", ["passage"]),
        ("(H) GOVERNOR VETO SUSTAINED Y36 N24 #3101", ["passage"]),
        # not the override vote: the motion to override is an action with no tally, a ruling of the chair is procedure
        ("(S) MOTION TO OVERRIDE VETO", []),
        ("(H) SUSTAINED RULING OF CHAIR Y21 N19 #1153", []),
        ("", []),
    ],
)
def test_the_ak_wordings(text, expected):
    assert classify_motion("ak", text) == expected


@pytest.fixture
def scraper():
    s = AKBillScraper.__new__(AKBillScraper)
    s._journal_pages = {}
    s.warning = lambda *a, **k: None
    s.get = lambda *a, **k: types.SimpleNamespace(text="<html></html>")
    return s


@pytest.mark.parametrize(
    "action,expected",
    [
        ("(H) PASSED Y35 N2 E3 ", "passage"),
        ("(H) FAILED PASSAGE Y21 N19 ", "passage"),
        ("(H) AM NO 3 FAILED Y9 N28 E3 ", None),
        ("(H) CC REPORT FAILED Y19 N19 E2 ", None),
        ("(H) EFFECTIVE DATE(S) ADOPTED Y28 N12 ", None),
    ],
)
def test_the_scraper_labels_the_roll_call_it_builds(scraper, action, expected):
    bill = Bill("HB 10", legislative_session="34", title="t")
    (vote,) = list(
        scraper.parse_vote(
            bill, "702", action, "lower", datetime.datetime(2025, 5, 7), "http://x/y"
        )
    )

    assert vote.motion_classification == ([expected] if expected else [])


FAILED_PASSAGE = [
    "(S) FAILED PASSAGE Y9 N11 #2837",
    "(H) FAILED PASSAGE Y23 N16 E1 #1939",
    "(H) FAILED PASSAGE Y21 N19 #1179",
]


def test_open1341_changes_no_other_state(monkeypatch):
    """Taking the new Alaska pattern out changes Alaska's answer and nobody else's."""
    import classify_motion as cm

    ak = cm._config["jurisdictions"]["ak"]
    assert sum("failed passage" in p for p in ak["passage"]) == 1
    # no other state's rules mention the Alaska pattern
    for key, cfg in cm._config["jurisdictions"].items():
        if key != "ak":
            assert not any("failed passage" in p for rules in cfg.values() if isinstance(rules, list) for p in rules)

    with_rule = {
        (k, t): classify_motion(k, t) for k in cm.KNOWN_JURISDICTIONS for t in FAILED_PASSAGE
    }
    monkeypatch.setitem(
        cm._config["jurisdictions"],
        "ak",
        {**ak, "passage": [p for p in ak["passage"] if "failed passage" not in p]},
    )
    without_rule = {
        (k, t): classify_motion(k, t) for k in cm.KNOWN_JURISDICTIONS for t in FAILED_PASSAGE
    }
    changed = {k for (k, t) in with_rule if with_rule[(k, t)] != without_rule[(k, t)]}
    assert changed == {"ak"}
    assert all(without_rule[("ak", t)] == [] for t in FAILED_PASSAGE)


# OPEN-1684: the 12 stored joint-session veto votes, verbatim (Mac replica, 34th Legislature, 2026-12-13): the action text as the
# scraper receives it (no journal number) and the result the journal's own wording gives. Every overridden tally is
# 43 to 46 yes of 60, every sustained one 33 to 39: two thirds of the members is 40, so wording and tally agree.
VETO_VOTES = [
    ("(H) GOVERNOR VETO SUSTAINED Y33 N27 ", "fail"),
    ("(H) GOVERNOR VETO OVERRIDDEN Y46 N14 ", "pass"),
    ("(H) GOVERNOR VETO OVERRIDDEN Y45 N14 E1 ", "pass"),
    ("(S) GOVERNOR VETO OVERRIDDEN Y43 N16 E1 ", "pass"),
    ("(S) GOVERNOR VETO SUSTAINED Y35 N25 ", "fail"),
    ("(S) GOVERNOR VETO SUSTAINED Y38 N22 ", "fail"),
    ("(H) GOVERNOR VETO SUSTAINED Y33 N27 ", "fail"),
    ("(S) GOVERNOR VETO SUSTAINED Y38 N22 ", "fail"),
    ("(H) GOVERNOR VETO OVERRIDDEN Y43 N17 ", "pass"),
    ("(S) GOVERNOR VETO SUSTAINED Y39 N21 ", "fail"),
    ("(H) GOVERNOR VETO OVERRIDDEN Y45 N15 ", "pass"),
    ("(H) GOVERNOR VETO SUSTAINED Y36 N24 ", "fail"),
]


@pytest.mark.parametrize("action,result", VETO_VOTES)
def test_open1684_a_veto_vote_is_passage_and_a_sustained_veto_fails(scraper, action, result):
    bill = Bill("HB 10", legislative_session="34", title="t")
    (vote,) = list(
        scraper.parse_vote(
            bill, "850", action, "lower", datetime.datetime(2025, 4, 22), "http://x/y"
        )
    )

    assert vote.motion_classification == ["passage"]
    assert vote.result == result


def test_open1684_the_result_of_other_votes_is_unchanged(scraper):
    bill = Bill("HB 10", legislative_session="34", title="t")
    for action, result in [
        ("(H) PASSED Y35 N2 E3 ", "pass"),
        ("(H) FAILED PASSAGE Y21 N19 ", "fail"),
        ("(H) AM NO 3 FAILED Y9 N28 E3 ", "fail"),
        ("(H) MOTION TO ADJOURN FAILED Y10 N29 E1 ", "fail"),
        ("(H) SUSTAINED RULING OF CHAIR Y21 N19 ", "pass"),
    ]:
        (vote,) = list(
            scraper.parse_vote(
                bill, "7", action, "lower", datetime.datetime(2025, 5, 7), "http://x/y"
            )
        )
        assert vote.result == result, action
