"""OPEN-1162: California's roll calls are labelled by the "ca" block of scrapers/config/motion_classification.yaml.

tests/fixtures/ca_open1162/motion_texts.json is the prod agent's read of the v112 probe (dev-probe-ca-20261201-v112: 47 vote
events, 28 distinct texts, 2026-12-01; note 8278ffc): each motion text as stored, chamber, the label the scraper stored
before this change and the number of roll calls. Counts only. Ramon, 2026-12-01: a concurrence vote is not passage; only
the floor third-reading vote of each house is.
"""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import _config, classify_motion  # noqa: E402

HERE = os.path.dirname(__file__)
with open(os.path.join(HERE, "fixtures", "ca_open1162", "motion_texts.json")) as fh:
    SAMPLE = json.load(fh)


def is_floor_third_reading(text):
    """What the legislature's words say, written independently of the rule: the floor's third-reading vote."""
    t = text.lower()
    return bool(re.search(r"\b(third|3rd) reading\b", t)) and "concurrence" not in t


def test_the_sample_is_the_probe_read():
    assert len(SAMPLE) == 28
    assert sum(r["events"] for r in SAMPLE) == 47


@pytest.mark.parametrize("row", SAMPLE, ids=[r["motion_text"][:60] for r in SAMPLE])
def test_every_real_text_gets_the_label_its_words_call_for(row):
    expected = ["passage"] if is_floor_third_reading(row["motion_text"]) else []
    assert classify_motion("ca", row["motion_text"]) == expected


def test_no_committee_do_pass_is_labelled_passage():
    rows = [r for r in SAMPLE if r["motion_text"].lower().startswith("do pass")]
    assert len(rows) == 14
    assert all(classify_motion("ca", r["motion_text"]) == [] for r in rows)


def test_each_third_reading_vote_of_each_house_is_passage():
    rows = [
        r
        for r in SAMPLE
        if "reading" in r["motion_text"].lower()
        and "concurrence" not in r["motion_text"].lower()
    ]
    assert {r["chamber"] for r in rows} == {"upper", "lower"}
    assert len(rows) == 8 and all(
        classify_motion("ca", r["motion_text"]) == ["passage"] for r in rows
    )


def test_concurrence_is_not_passage():
    rows = [r for r in SAMPLE if "concurrence" in r["motion_text"].lower()]
    assert len(rows) == 3
    assert all(classify_motion("ca", r["motion_text"]) == [] for r in rows)
    # even when the wording carries a reading (a concurrence is the other house's amendments, never the vote on the bill)
    assert (
        classify_motion(
            "ca",
            "Unfinished Business SB1 Third Reading Concurrence in Senate Amendments",
        )
        == []
    )
    assert classify_motion("ca", "Concurrence in Assembly Amendments") == []


@pytest.mark.parametrize(
    "text",
    [
        "DO PASS",
        "Do Pass as amended",
        "do pass.",
        "Do Pass, but first be re-referred to the Committee on [X]",
    ],
)
def test_do_pass_is_not_passage_whatever_its_case(text):
    assert classify_motion("ca", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "3rd Reading",
        "3RD READING",
        "Third Reading",
        "AB 12 Smith Third Reading By Jones",
        "3rd Reading (Urgency Clause)",
    ],
)
def test_third_reading_is_passage_whatever_its_case_or_prefix(text):
    assert classify_motion("ca", text) == ["passage"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Be ordered to second reading",
        "Consent Calendar 2nd",
        "Reconsideration.",
        "Placed on suspense file",
        "Some wording not yet seen",
    ],
)
def test_other_and_unseen_wordings_stay_unlabelled(text):
    assert classify_motion("ca", text) == []


def test_the_scraper_uses_the_rules_and_keeps_no_text_test_of_its_own():
    src = open(os.path.join(HERE, "..", "scrapers", "ca", "bills.py")).read()
    src = re.sub(r"\s+", " ", src)  # the call may be wrapped over several lines (black)
    assert src.count('classify_motion("ca", motion)') == 1  # the pre-2010 branch
    assert src.count('classify_motion("ca", motion, passed_action)') == 0
    # OPEN-1426 passes the same-day action; OPEN-1549 classifies the text without its " Regular Session" ending
    assert src.count('"ca", strip_session_suffix(motion), passed_action') == 1
    assert '"Do Pass" in motion' not in src
    assert '"Third Reading" in motion' not in src


def test_each_excluded_text_is_excluded_by_a_named_rule_not_by_chance():
    """The reason, not only the empty label: every non-passage sample text matches a not_passage line of the block."""
    patterns = _config["jurisdictions"]["ca"]["not_passage"]
    for row in SAMPLE:
        if is_floor_third_reading(row["motion_text"]):
            continue
        t = row["motion_text"].lower()
        assert any(re.search(p, t) for p in patterns), row["motion_text"]


def test_a_concurrent_resolution_is_not_taken_for_a_concurrence_vote():
    assert classify_motion("ca", "SCR 5 Smith Concurrent Resolution Third Reading") == [
        "passage"
    ]


# OPEN-1390: the 12-01 trial-2 sample held an Assembly roll call "... Third Reading By X Appeal the Decision of the Speaker
# By Y" (failed 0-1) that the third-reading rule stored as passage. An appeal of the presiding officer's ruling is a
# procedural motion, never the vote on the bill.
APPEAL_TEXT = "SB 1009 Becker Senate Third Reading By Harabedian Appeal the Decision of the Speaker By BRYAN"


def test_an_appeal_of_the_speakers_decision_is_not_passage():
    assert classify_motion("ca", APPEAL_TEXT) == []


@pytest.mark.parametrize(
    "text",
    [
        "AB 12 Smith Third Reading By Jones Appeal the Ruling of the Chair By Lee",
        "SB 7 Third Reading APPEAL THE DECISION OF THE SPEAKER",
        "3rd Reading Appeal the Decision of the President",
    ],
)
def test_an_appeal_is_not_passage_whatever_its_case_bill_or_member(text):
    assert classify_motion("ca", text) == []


def test_the_same_third_reading_without_an_appeal_stays_passage():
    text = "SB 1009 Becker Senate Third Reading By Harabedian"
    assert classify_motion("ca", text) == ["passage"]
    assert classify_motion("ca", text.replace("Harabedian", "Appealing")) == [
        "passage"
    ]  # a member's name containing the stem is not the word


# OPEN-1411: the 12-01 trial-2 sample (236 vote events, 95 distinct texts) held one Assembly roll call "... Third Reading ...
# Amend By X Set #1 Motion to Lay on the Table By Y" (pass 52-19-8) that the third-reading rule stored as passage. Assembly
# Standing Rule 86: a motion to lay on the table sets the matter aside; for an amendment it does not carry the bill with it.
# It is a procedural motion, never the vote on the bill.
with open(
    os.path.join(HERE, "fixtures", "ca_open1411", "trial2_motion_texts.json")
) as fh:
    TRIAL2 = json.load(fh)
TABLE_TEXT = "SB 101 Wiener Senate Third Reading By GABRIEL Amend By SANCHEZ Set #1 Motion to Lay on the Table By AGUIAR-CURRY"


def test_the_trial2_sample_is_the_probe_read():
    assert len(TRIAL2) == 95
    assert sum(r["events"] for r in TRIAL2) == 236


def test_a_motion_to_lay_on_the_table_is_not_passage():
    assert classify_motion("ca", TABLE_TEXT) == []


@pytest.mark.parametrize(
    "text",
    [
        "AB 12 Smith Third Reading By Jones MOTION TO LAY ON THE TABLE By Lee",
        "SB 7 Third Reading Amendment laid on the table",
        "3rd Reading Motion to Table By Lee",
        "SB 7 Third Reading Tabling Motion",
        "SB 7 Third Reading Motion to Take From the Table",
    ],
)
def test_tabling_is_not_passage_whatever_its_case_bill_or_member(text):
    assert classify_motion("ca", text) == []


def test_every_trial2_text_classifies_as_before_except_the_tabling_row():
    """Old label = the label stored in the probe (the rule before OPEN-1390 and OPEN-1411)."""
    changed = [
        r["motion_text"]
        for r in TRIAL2
        if classify_motion("ca", r["motion_text"]) != r["stored"]
    ]
    # the OPEN-1390 appeal row is already fixed on main; this ticket adds only the tabling row
    assert sorted(changed) == sorted([TABLE_TEXT, APPEAL_TEXT])
    table_row = [r for r in TRIAL2 if r["motion_text"] == TABLE_TEXT]
    assert len(table_row) == 1 and (table_row[0]["yes"], table_row[0]["no"]) == (1, 0)
    assert table_row[0]["stored"] == ["passage"]


def test_a_third_reading_with_a_name_containing_table_stays_passage():
    assert classify_motion("ca", "AB 3 Stableford Third Reading By Tabler") == [
        "passage"
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Be adopted. To third reading.",
        "Be adopted. Ordered to third reading",
        "Be adopted. To Consent Calendar.",
        "BE ADOPTED. TO THIRD READING.",
        "Be adopted as amended",
    ],
)
def test_a_resolution_committee_report_to_third_reading_is_not_passage(text):
    """OPEN-1554: the committee's "Be adopted" report is the move to the floor, never the floor vote."""
    assert classify_motion("ca", text) == []


@pytest.mark.parametrize(
    "text", ["3rd Reading", "SB 1082 Niello Third Reading", "ACR 5 Smith Third Reading"]
)
def test_the_floor_third_reading_of_a_resolution_or_bill_is_still_passage(text):
    assert classify_motion("ca", text) == ["passage"]


@pytest.mark.parametrize(
    "text",
    [
        "3rd Reading AB1741 Pacheco By Rubio Reconsider",
        "3rd Reading SB734 Caballero Reconsider",
        "3rd Reading SB274 Cervantes Motion to Reconsider",
        "3rd Reading AB2764 Ahrens et al. By Menjivar Motion to Reconsider Reconsider",
        "3RD READING AB1 SMITH RECONSIDER",
    ],
)
def test_a_third_reading_reconsideration_re_vote_is_not_passage(text):
    """OPEN-1555: the re-vote sits beside the same day's real third-reading vote, so it must not be a second passage."""
    assert classify_motion("ca", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "3rd Reading AB1741 Pacheco By Rubio",
        "3rd Reading SB734 Caballero",
        "3rd Reading SB274 Cervantes",
    ],
)
def test_the_same_third_reading_without_reconsider_is_still_passage(text):
    assert classify_motion("ca", text) == ["passage"]
