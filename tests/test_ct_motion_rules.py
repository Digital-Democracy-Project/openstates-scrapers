"""OPEN-1598: Connecticut's `ct` motion rules label only a chamber's whole-bill vote as passage.

The motion texts below are the shapes the scraper writes from the 751 roll calls stored for session 2026 (Mac replica,
read-only, 2026-12-11: every distinct "Taken on" label and "Necessary for" word, with the vote numbers and amendment
letters kept as they are stored). The "conference report" texts are NOT real: no conference-report vote is stored, so
their wording is a guess at the shape. No test makes a live call.
"""
import os
import sys
import types
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import KNOWN_JURISDICTIONS, _config, classify_motion  # noqa: E402
from ct import votes as ct_votes  # noqa: E402
from ct.votes import CTVoteScraper, ct_motion_text, roll_call_label  # noqa: E402

PASSAGE = ["passage"]


def label(text):
    return classify_motion("ct", text)


# (text as the scraper writes it, expected label)
REAL_TEXTS = [
    # House bill vote: "Necessary for Passage". Includes the first chamber's whole-bill RE-VOTE after the other chamber
    # amended the bill (header "AS AMENDED"; 148 stored) and the passage votes taken with an emergency certification.
    ("House Roll Call Vote 98 on HB5468: AS AMENDED (Necessary for Passage)", PASSAGE),
    ("House Roll Call Vote 12 on HB5001: (Necessary for Passage)", PASSAGE),
    ("House Roll Call Vote 40 on HB5100: EMERGENCY CERTIFICATION (Necessary for Passage)", PASSAGE),
    # Senate bill votes say "Necessary for Adoption" whatever they decide
    ("Senate Roll Call Vote 221 on HB5350: PASS (Necessary for Adoption)", PASSAGE),
    ("Senate Roll Call Vote 30 on SB100: PASS AS AMENDED BY SEN A (Necessary for Adoption)", PASSAGE),
    ("Senate Roll Call Vote 30 on SB100: PASS AS AMENDED BY SEN A & B (Necessary for Adoption)", PASSAGE),
    ("Senate Roll Call Vote 31 on SB101: ADOPT AS AMENDED BY SEN A (Necessary for Adoption)", PASSAGE),
    ("Senate Roll Call Vote 32 on SB102: AS AMENDED BY SEN A (Necessary for Adoption)", PASSAGE),
    ("Senate Roll Call Vote 33 on SB103: (Necessary for Adoption)", PASSAGE),  # blank label, 76 stored
    # OPEN-1628: resolutions are not passage (Ramon 2026-12-11, "None: bills only"; 180 stored roll calls, 153 nominations)
    ("Senate Roll Call Vote 5 on SJ3: ADOPT (Necessary for Adoption)", []),
    ("Senate Roll Call Vote 5 on SR3: (Necessary for Adoption)", []),
    ("House Roll Call Vote 9 on HJ7: CONSENT CALENDAR (Necessary for Adoption)", []),
    ("House Roll Call Vote 9 on HR7: (Necessary for Adoption)", []),
    ("House Roll Call Vote 9 on HJ7: (Necessary for Adoption)", []),
    # NEVER: an amendment vote
    ("Senate Roll Call Vote 258 on HB5001: ADOPT SENATE AMD A LCO 5904 (Necessary for Adoption)", []),
    ("Senate Roll Call Vote 258 on SB7: ADOPT SENATE AMD BLCO 5904 (Necessary for Adoption)", []),
    ("House Roll Call Vote 77 on HB5001: (Necessary for Adoption)", []),  # House amendment vote, blank label (36 stored)
    ("House Roll Call Vote 77 on SB5: AS AMENDED (Necessary for Adoption)", []),  # House "Adoption" on a bill (1 stored)
    # NEVER: the Speaker's emergency-certification vote, an appeal of the chair
    ("House Roll Call Vote 41 on HB5100: EMERGENCY CERTIFICATION (Necessary for Adoption)", []),
    ("Senate Roll Call Vote 60 on SB9: APPEAL THE RULING OF THE CHAIR (Necessary for Adoption)", []),
]


@pytest.mark.parametrize("text,expected", REAL_TEXTS)
def test_real_texts(text, expected):
    assert label(text) == expected


# Conference reports (Ramon 2026-12-11: adoption AND rejection count). The label is the same for both; the result says which.
CONFERENCE = [
    "House Roll Call Vote 300 on HB5001: ADOPT CONFERENCE COMMITTEE REPORT (Necessary for Adoption)",
    "Senate Roll Call Vote 300 on SB5: CONFERENCE COMMITTEE REPORT (Necessary for Adoption)",
    "Senate Roll Call Vote 301 on SB5: ADOPT CONFERENCE REPORT (Necessary for Adoption)",
]


@pytest.mark.parametrize("text", CONFERENCE)
def test_conference_report_counts(text):
    assert label(text) == PASSAGE


def test_house_bill_adoption_is_not_passage_unless_it_names_a_conference_report():
    # a House bill vote that is "Necessary for Adoption" is an amendment or certification vote
    assert label("House Roll Call Vote 5 on HB1: (Necessary for Adoption)") == []
    assert label("House Roll Call Vote 5 on HB1: CONFERENCE COMMITTEE REPORT (Necessary for Adoption)") == PASSAGE


@pytest.mark.parametrize(
    "text",
    [
        "Senate Roll Call Vote 9 on SB5: ADOPT HOUSE AMD A (Necessary for Adoption)",  # other wording of an amendment vote
        "Senate Roll Call Vote 9 on SB5: REJECT SENATE AMD B LCO 1 (Necessary for Adoption)",
        "Senate Roll Call Vote 9 on SB5: ADOPT AMENDMENT A (Necessary for Adoption)",
        "Senate Roll Call Vote 9 on SB5: APPEAL OF THE RULING OF THE CHAIR (Necessary for Adoption)",
    ],
)
def test_other_wordings_of_amendment_and_appeal_votes_are_never_passage(text):
    assert label(text) == []


def test_amendment_to_a_conference_report_is_still_an_amendment():
    assert label("Senate Roll Call Vote 9 on SB5: ADOPT SENATE AMD A LCO 1234 (Necessary for Adoption)") == []


def test_no_rule_reads_the_word_concur():
    patterns = [p for key in ("passage", "not_passage", "committee_passage") for p in _config["jurisdictions"]["ct"].get(key, [])]
    assert not any("concur" in p.lower() for p in patterns)
    # and the word alone decides nothing in either direction
    assert label("Senate Roll Call Vote 9 on SB5: CONCUR (Necessary for Adoption)") == PASSAGE  # a Senate bill vote
    assert label("House Roll Call Vote 9 on HB5: CONCUR (Necessary for Adoption)") == []  # a House bill "Adoption" vote


def test_ct_key_is_known_and_default_is_null():
    assert "ct" in KNOWN_JURISDICTIONS
    assert _config["jurisdictions"]["ct"]["default"] is None
    # an unseen shape is never passage
    assert label("House Roll Call Vote 1 on XB1: whatever") == []


# --- the scraper: text, label, result and roll-call number from a PDF page -----------------------------------------


class FakeDoc:
    def __init__(self, text):
        self.page = types.SimpleNamespace(get_text=lambda: text)

    def __getitem__(self, i):
        return self.page


def page(taken_on, yes, no, necessary_word, necessary):
    return f"""STATE OF CONNECTICUT
Vote for HB-5350 Sequence Number 362
Taken on 5/6 {taken_on}
The following is the result of the vote at 3:30 p.m.:
Total Number Voting ........ {yes + no}
Necessary for {necessary_word} ........ {necessary}
Those voting Yea ........ {yes}
Those voting Nay ........ {no}
Those absent and not voting ........ 1
Y 1 Alpha, A.
N 2 Bravo, B.
"""


def run(text, url, chamber):
    scraper = CTVoteScraper.__new__(CTVoteScraper)
    scraper.get = lambda u: types.SimpleNamespace(content=b"%PDF")
    scraper.error = mock.Mock()
    with mock.patch.object(ct_votes.fitz, "open", return_value=FakeDoc(text)):
        (vote,) = list(scraper.parse_vote(url, "2026", chamber))
    return vote.as_dict(), vote


SENATE_URL = "https://www.cga.ct.gov/2026/vote/s/pdf/2026SV-00221-R00HB05350-SV.PDF"
HOUSE_URL = "https://www.cga.ct.gov/2026/vote/h/pdf/2026HV-00098-R00HB05468-HV.PDF"


def test_hb5350_senate_18_to_17_at_the_necessary_number_passes():
    d, vote = run(page("PASS", 18, 17, "Adoption", 18), SENATE_URL, "upper")
    assert d["result"] == "pass"
    assert d["motion_classification"] == PASSAGE
    assert d["motion_text"] == "Senate Roll Call Vote 221 on HB5350: PASS (Necessary for Adoption)"


def test_one_short_of_the_necessary_number_fails():
    d, _ = run(page("PASS", 17, 18, "Adoption", 18), SENATE_URL, "upper")
    assert d["result"] == "fail"


def test_amendment_vote_is_not_passage_and_keeps_its_result():
    d, _ = run(page("ADOPT SENATE AMD A LCO 5904", 11, 25, "Adoption", 19), SENATE_URL, "upper")
    assert d["motion_classification"] == []
    assert d["result"] == "fail"


def test_house_re_vote_after_amendment_is_passage():
    d, _ = run(page("AS AMENDED", 90, 50, "Passage", 76), HOUSE_URL, "lower")
    assert d["motion_classification"] == PASSAGE
    assert d["motion_text"] == "House Roll Call Vote 98 on HB5468: AS AMENDED (Necessary for Passage)"


def test_rollcall_num_extra_per_chamber():
    _, senate = run(page("PASS", 20, 10, "Adoption", 18), SENATE_URL, "upper")
    _, house = run(page("AS AMENDED", 90, 50, "Passage", 76), HOUSE_URL, "lower")
    assert senate.extras["senate-rollcall-num"] == "221"
    assert "house-rollcall-num" not in senate.extras
    assert house.extras["house-rollcall-num"] == "98"


def test_label_reader():
    assert roll_call_label("Taken on 5/6 ADOPT SENATE AMD A LCO 5904\nThe following") == "ADOPT SENATE AMD A LCO 5904"
    assert roll_call_label("Taken on 04/23 AS AMENDED\nThe Speaker") == "AS AMENDED"
    assert roll_call_label("Taken on 5/ 4\nThe following is") == ""


def test_text_builder_without_label_or_roll_call():
    assert ct_motion_text(HOUSE_URL, None, "HB1", "", "Adoption") == "House Roll Call Vote on HB1: (Necessary for Adoption)"
