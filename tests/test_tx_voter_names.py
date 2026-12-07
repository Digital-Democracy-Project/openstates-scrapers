"""OPEN-1372: Texas journal voter names are cleaned before they are matched to the people file.

Three scraper-side faults left about 400 of the 833 blank voters of the 892 session:
  * "Present, not voting - Mr. Speaker(C)." (fewer than 7 names, so the comma fallback ran) stored "Present" as a voter;
    "Absent, Excused - Garcia, J." stored "Absent" in the same way,
  * the chair marker "(C)" stayed glued to the name (Harris(C), Landgraf(C), Vasut(C), Geren(C), Mr. Speaker(C)),
  * the period after a lone initial was dropped (Morales, C / Garcia, J ...); the people file spells "Morales, C.".
The fixtures are real vote blocks from the 892 House journals (journals.house.texas.gov HJRNL/892, 89C2DAY05C and
89C2DAY09C), styles removed and one closing line added so the parser has a next element.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402

from tx.votes import clean_vote_name, names, votes  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "tx_open1372")


def names_of(text):
    return names(lxml.html.fromstring("<div>%s</div>" % text))


def voters_of(fixture):
    with open(os.path.join(FIXTURES, fixture), encoding="utf-8") as f:
        root = lxml.html.fromstring(f.read())
    events = list(votes(root, "892", "lower"))
    assert len(events) == 1
    return events[0], {(v["option"], v["voter_name"]) for v in events[0].votes}


def test_present_and_absent_labels_are_not_voters():
    assert names_of("Present, not voting — Mr. Speaker(C).") == ["Mr. Speaker(C)"]
    assert names_of("Absent, Excused — Garcia, J.") == ["Garcia, J."]
    assert names_of("Present, not voting — Mr. Speaker; Harris(C).") == [
        "Mr Speaker",
        "Harris(C)",
    ]


def test_dotless_initial_keeps_its_period():
    # last name of the sentence: the closing period must not eat the initial's own
    assert names_of("Absent, Excused — Davis, A.") == ["Davis, A."]
    # a list too short for the semicolon split, ending in an initial
    assert names_of("Absent \u2014 Allen; Davis, A.; Morales, C.") == [
        "Allen",
        "Davis, A.",
        "Morales, C.",
    ]
    # a real surname that ends the sentence still loses the sentence period
    assert names_of("Absent — Allen; Morales Shaw.")[-1] == "Morales Shaw"


def test_chair_marker_is_stripped_and_nothing_else():
    assert clean_vote_name("Harris(C)") == "Harris"
    assert clean_vote_name("Mr. Speaker(C)") == "Mr. Speaker"
    assert clean_vote_name("Excused — Geren(C)") == "Geren"
    assert clean_vote_name("Morales, C.") == "Morales, C."
    assert clean_vote_name("Cole") == "Cole"
    assert clean_vote_name("Smith (Chair)") == "Smith (Chair)"


def test_real_journal_vote_with_speaker_in_the_chair():
    # SB 8 request for extended speaking time, Record 107
    event, voters = voters_of("house_speaker_chair.html")
    assert ("not voting", "Mr. Speaker") in voters
    assert ("absent", "Morales, C.") in voters
    assert ("absent", "Garcia, J.") in voters
    assert ("absent", "Davis, A.") in voters
    assert not [n for _, n in voters if n in ("Present", "Absent") or "(C)" in n]
    assert not [n for _, n in voters if n.endswith(", C") or n.endswith(", J")]


def test_real_journal_vote_with_a_member_in_the_chair():
    # HB 1 motion to table Amendment No. 2, Record 36
    event, voters = voters_of("house_member_chair.html")
    assert ("not voting", "Harris") in voters
    assert ("absent", "Morales, C.") in voters
    assert ("absent", "Davis, A.") in voters
    assert not [n for _, n in voters if n in ("Present", "Absent") or "(C)" in n]
