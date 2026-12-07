"""Tests for OPEN-698: Maine's roll calls are classified from the motion, not all labelled passage.

The motion texts are real: the link text of every roll call on the Roll-calls tab of 485 session-132 papers
(legislature.maine.gov/LawMakerWeb/rollcalls.asp?ID=<paper>, 1,056 roll calls, read 2026-11-20). The fixtures
are real rollcall.asp pages of those papers, run through the scraper's own scrape_votes() / scrape_vote().
"""
import datetime
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from classify_motion import (  # noqa: E402
    KNOWN_JURISDICTIONS,
    classify_motion,
    yes_is_against,
)
from me import Maine  # noqa: E402
from me.bills import (  # noqa: E402
    FINAL_ROLL_CALL,
    OUGHT_TO_PASS_REPORT,
    RECEDE_AND_CONCUR,
    MEBillScraper,
    label_report_votes,
    vote_classification,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "me_open698")

# Passage: a bill's enactment, a resolve's final passage, the chamber's engrossment vote, an order's passage,
# a resolution's adoption and a whole-bill veto override. Counts are roll calls in the sample.
REAL_PASSAGE = [
    "Enactment",  # 24, House (LD 117, RC 114: "PASSED TO BE ENACTED")
    "ENACTMENT",  # 20, Senate ("PASSED TO BE ENACTED, in concurrence")
    "Enactment - Emer",  # 5
    "Enactment - Mandate",
    "Enactment - Bond Issue",
    "ENACTMENT-BOND ISSUE",
    "ENACTMENT-EMERGENCY",
    "ENACT-EMER 2/3 ELECT",
    "Final Passage",  # a resolve's final vote ("FAILED FINAL PASSAGE")
    "final passage",
    "Final Passage - Con Res",  # constitutional resolution
    "Final Passage - Emer",
    "FINAL PASSAGE-EMERGENCY 2/3 ELECTED",
    "PASSAGE TO BE ENGROSSED",  # 7
    "PASSAGE TO BE ENGROSSED AS AMENDED",  # 9
    "Passage to be Engrossed",
    "PASSAGE OF EMERGENCY MEASURE",  # House RC 13: "PASSAGE TO BE ENACTED FAILED"
    "PASSAGE",  # 13, Senate joint orders "READ and PASSED" (SP 97)
    "Passage",  # House order HO 19 "READ and PASSED"
    "ADOPTION",  # SP 10 joint resolution "FAILED ADOPTION"
    "Adoption",  # HR 1 "READ and ADOPTED"
    "Reconsideration - Veto",  # "Shall this Bill become a law notwithstanding the objections of the Governor?"
    "RECONSIDERATION - VETO",
    "reconsideration-veto",
    "VETO OVERRIDE (2/3)",
]

# Amendment roll calls (65 distinct texts in the sample, a selection of each shape).
REAL_AMENDMENT = [
    "ADOPT CAH-1",
    "ADOPT HAH-126 to CAS-44",
    "ADOPT CAH-1 AS AMENDED BY HHH-9",
    "ADOPT C A AS AM BY HRH-33",
    "ADOPT SAS-1",
    "ADOPT SENATE AMENDMENT (S-426) to COMMITTEE AMENDMENT",
    "ADOPT SENATE AMENDMENT (S-392) to LD 297",
    "ADOPT HOUSE AMENDMENT R (H-33) to COMMITEE AMENDMENT",
    "ADOPT COMMITTEE AMENDMENT AS AMENDED BY HOUSE AMENDMENT",
    "INDEF PP HAH-2 TO CAH-1",
    "INDEF PP HAH-34 TO SP 519",
    "INDEF PP HAH-47",
    "IPP HAH-640",
    "INDEFINITELY POSTPONE SENATE AMENDMENT (SAS-1)",
]

# Accepting an "Ought Not to Pass" report is passage (Ramon, OPEN-698 comment 21956), whatever else the bill has.
# A YES on it is a vote against the bill.
REAL_OUGHT_NOT_TO_PASS = [
    "ACCEPT MAJORITY OUGHT NOT TO PASS REPORT",  # 130
    "ACC MAJ OUGHT NOT TO PASS REP",  # 126 (LD 115, House RC 250: accepted, "(DEAD)")
    "ACCEPT REPORT 'B' OUGHT NOT TO PASS",
    "ACC MIN OUGHT NOT TO PASS REP",
    "ACCEPT MINORITY OUGHT NOT TO PASS REPORT",
    'ACC REPORT "B" ONTP',
    "ACCEPT REPORT 'A' OUGHT NOT TO PASS",
    "Acc Maj Ought Not to Pass Rep",
    'acc report "b" ontp',
    "ACC REPORT 'B' ONTP",
    "ACC REPORT \"B' ONTP",
    'REPORT "B" ONTP',
    'REPORT "A" ONTP',
]

# Accepting an "Ought to Pass" report: unlabelled by its text alone; scrape_votes() makes it passage when the
# same chamber held no enactment or final roll call on the bill.
REAL_OUGHT_TO_PASS = [
    "ACC MAJ OTP AS AMENDED REP",  # 139
    "ACCEPT MAJORITY OUGHT TO PASS AS AMENDED REPORT",  # 135
    "ACCEPT MAJORITY OUGHT TO PASS REPORT",
    "ACC MAJ OUGHT TO PASS REP",
    "ACCEPT MINORITY OUGHT TO PASS AS AMENDED REPORT",
    "ACCEPT REPORT 'A' OUGHT TO PASS AS AMENDED",
    'ACC REPORT "A" OTP-AM',
    "ACC OUGHT TO PASS AS AMEND REP",
    'acc report "a" otp-am by ca "a"',
    'acc otp-am by ca "a"',
    "acceptance of the otp-am report",
    "ACC MIN OTP-AM BY CA-B",
    "REPORT A OTP-AM BY CA-A",
    'report "a" ought to pass',
    "OTP-AM",  # House RC 3: "The Committee Report was READ and ACCEPTED"
]

# Left unlabelled: indefinite postponement of the bill, recede and concur, a report whose text does not say
# which, substitution, and procedure.
REAL_UNLABELLED = [
    "ACCEPT REPORT",
    "ACCEPTANCE OF REPORT",
    "ACC MAJORITY REPORT",  # a "Refer to Committee" report
    "recon of maj rep otp-am by ca-a",
    "SUBSTITUTE JOINT RES FOR COMMITTEE RPT",
    "INDEFINITELY POSTPONE",  # 13: the bill (12) or, once, an amendment (Senate RC 628)
    "RECEDE AND CONCUR",  # 70: unlabelled by its text; scrape_vote() makes a PASSED one passage (OPEN-948)
    "RECEDE",
    "INSIST",
    "INSIST/ASK FOR COMMITTEE OF CONFERENCE",
    "RECONSIDER",
    "TABLE UNTIL LATER",
    "REFERENCE",
    "REFERENCE TO JUDICIARY",
    "COMMIT",
    "SUSPEND RULES (2/3)",
    "suspend house rule 515",
    "CONFIRMATION BE OVERRIDDEN",  # 32, nominations
    "PLACE ON FILE",
    "FORTHWITH",
    "1ST READING",
    "DISPENSING OF THE READING",
    'DISPENSE THE READING OF H"D"',
    "Move the Previous Question",
    "RULE COMM",
]


@pytest.mark.parametrize("motion", REAL_PASSAGE)
def test_real_passage_motions(motion):
    assert vote_classification(motion) == ["passage"]


@pytest.mark.parametrize("motion", REAL_AMENDMENT)
def test_real_amendment_motions(motion):
    assert vote_classification(motion) == ["amendment"]


@pytest.mark.parametrize("motion", REAL_UNLABELLED)
def test_real_unlabelled_motions(motion):
    assert vote_classification(motion) == []
    assert not OUGHT_TO_PASS_REPORT.search(motion)


@pytest.mark.parametrize("motion", REAL_OUGHT_NOT_TO_PASS)
def test_ought_not_to_pass_is_passage(motion):
    assert vote_classification(motion) == ["passage"]
    assert not OUGHT_TO_PASS_REPORT.search(motion)


@pytest.mark.parametrize("motion", REAL_OUGHT_TO_PASS)
def test_ought_to_pass_is_decided_per_bill(motion):
    assert vote_classification(motion) == []
    assert OUGHT_TO_PASS_REPORT.search(motion)
    assert not FINAL_ROLL_CALL.search(motion)


@pytest.mark.parametrize(
    "motion,final",
    [
        (m, True)
        for m in ("Enactment", "ENACT-EMER 2/3 ELECT", "Final Passage - Con Res")
    ]
    + [(m, True) for m in ("PASSAGE OF EMERGENCY MEASURE", "PASSAGE", "ADOPTION")]
    + [(m, False) for m in ("PASSAGE TO BE ENGROSSED", "Reconsideration - Veto")]
    + [
        (m, False)
        for m in ("ACCEPT MAJORITY OUGHT NOT TO PASS REPORT", "RECEDE AND CONCUR")
    ],
)
def test_final_roll_call(motion, final):
    assert bool(FINAL_ROLL_CALL.search(motion)) is final


@pytest.mark.parametrize(
    "motion",
    [
        "Reconsideration - Line Item Veto",  # not seen: a line-item override is not passage
        "PASSAGE TO BE ENGROSSED FAILED RECONSIDER",
        "ADOPTION OF REPORT",
        "",
    ],
)
def test_unseen_text_stays_unlabelled(motion):
    assert vote_classification(motion) == []


def test_shared_rules_never_give_passage_for_amendment_or_unlabelled():
    for motion in REAL_AMENDMENT + REAL_UNLABELLED + REAL_OUGHT_TO_PASS:
        assert classify_motion("me", motion) == []


class _Resp:
    def __init__(self, text):
        self.text = text


def _scraper(pages):
    scraper = MEBillScraper.__new__(MEBillScraper)
    scraper.jurisdiction = Maine()
    scraper.get = lambda url, **kwargs: _Resp(pages[url])
    return scraper


def _page(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


BASE = "https://legislature.maine.gov/LawMakerWeb/"


def _bill():
    return Bill("SP 10", legislative_session="132R1", chamber="upper", title="t")


def test_sp10_roll_calls_from_the_real_page():
    # SP 10 (132): the ticket's four roll calls, all stored as passage before OPEN-698
    pages = {BASE + "rollcalls.asp?ID=280095518": _page("rollcalls_280095518.html")}
    for rc in (218, 219, 220, 221):
        url = BASE + f"rollcall.asp?ID=280095518&chamber=Senate&serialnumber={rc}"
        pages[url] = _page(f"rollcall_280095518_Senate_{rc}.html")
    votes = list(
        _scraper(pages).scrape_votes(_bill(), BASE + "rollcalls.asp?ID=280095518")
    )
    assert [
        (v.motion_text, v.motion_classification, v.result, v.identifier) for v in votes
    ] == [
        ("ACCEPT MAJORITY OUGHT NOT TO PASS REPORT", ["passage"], "fail", "S-RC 218"),
        ("SUBSTITUTE JOINT RES FOR COMMITTEE RPT", [], "fail", "S-RC 219"),
        # the joint resolution's own ADOPTION roll call replaces the Ought to Pass one
        ("ACCEPT MINORITY OUGHT TO PASS AS AMENDED REPORT", [], "pass", "S-RC 220"),
        ("ADOPTION", ["passage"], "fail", "S-RC 221"),
    ]
    # nothing is dropped: every member's vote is still recorded
    assert all(len(v.votes) == 35 for v in votes)


REAL_PAGES = [
    # (fixture id, motion, classification, result)
    ("280095523_Senate_270", "PASSAGE TO BE ENGROSSED AS AMENDED", ["passage"], "fail"),
    ("280095523_House_250", "ACC MAJ OUGHT NOT TO PASS REP", ["passage"], "pass"),
    ("280095524_House_114", "Enactment", ["passage"], "pass"),
    ("280095733_Senate_651", "ENACTMENT", ["passage"], "pass"),
    ("280095959_House_97", "Final Passage - Con Res", ["passage"], "fail"),
    ("280096902_House_16", "Adoption", ["passage"], "pass"),
    ("280096598_Senate_642", "VETO OVERRIDE (2/3)", ["passage"], "fail"),
    (
        "280097251_House_586",
        "Reconsideration - Veto",
        ["passage"],
        "fail",
    ),  # 77-63, two thirds needed
    ("280095557_House_185", "ADOPT HAH-126 to CAS-44", ["amendment"], "fail"),
    ("280095829_House_4", "INDEF PP HAH-2 TO CAH-1", ["amendment"], "pass"),
    ("280095830_Senate_628", "INDEFINITELY POSTPONE", [], "pass"),
    # OPEN-948: a passed concurrence is the chamber's deciding vote
    ("280095566_Senate_963", "RECEDE AND CONCUR", ["passage"], "pass"),
]


@pytest.mark.parametrize("fid,motion,classification,result", REAL_PAGES)
def test_real_roll_call_pages(fid, motion, classification, result):
    paper, chamber, rc = fid.split("_")
    url = BASE + f"rollcall.asp?ID={paper}&chamber={chamber}&serialnumber={rc}"
    scraper = _scraper({url: _page(f"rollcall_{fid}.html")})
    (vote,) = list(scraper.scrape_vote(_bill(), motion, url))
    assert vote.motion_classification == classification
    assert vote.result == result
    assert vote.identifier == f"{chamber[0]}-RC {rc}"
    counts = {c["option"]: c["value"] for c in vote.counts}
    assert len(vote.votes) == counts["yes"] + counts["no"] + counts["other"]


# Every distinct motion text of the 1,056 session-132 roll calls (166 texts), with how many roll calls carry
# it and its label from the text alone (empty = unlabelled), as listed in the OPEN-698 PR for review. An Ought
# to Pass text also carries how many of its roll calls became passage (no final roll call in its chamber).
with open(os.path.join(FIXTURES, "motion_texts_132.json"), encoding="utf-8") as _f:
    ALL_TEXTS_132 = json.load(_f)


def test_inventory_is_the_whole_sample():
    assert len(ALL_TEXTS_132) == 166
    assert sum(t["roll_calls"] for t in ALL_TEXTS_132) == 1056


@pytest.mark.parametrize("text", ALL_TEXTS_132, ids=lambda t: t["motion"])
def test_every_session_132_text(text):
    if "passage_where_chamber_has_no_final" in text:
        assert OUGHT_TO_PASS_REPORT.search(text["motion"])
    expected = [text["label"]] if text["label"] else []
    assert vote_classification(text["motion"]) == expected


def _scrape_bill_page(paper):
    """Every roll call on a real Roll-calls page, through scrape_votes()."""
    rollcalls = _page(f"rollcalls_{paper}.html")
    pages = {BASE + f"rollcalls.asp?ID={paper}": rollcalls}
    for name in os.listdir(FIXTURES):
        if name.startswith(f"rollcall_{paper}_"):
            _, _, chamber, rc = name[: -len(".html")].split("_")
            url = BASE + f"rollcall.asp?ID={paper}&chamber={chamber}&serialnumber={rc}"
            pages[url] = _page(name)
    votes = _scraper(pages).scrape_votes(_bill(), BASE + f"rollcalls.asp?ID={paper}")
    return [(v.identifier, v.motion_text, v.motion_classification) for v in votes]


def test_ought_to_pass_counts_on_a_bill_with_no_final_roll_call():
    # LD 5 (132): its only roll call is the House accepting the Ought to Pass report (RC 79); the bill was then
    # engrossed by voice the same day
    assert _scrape_bill_page("280095522") == [
        ("H-RC 79", "ACC MAJ OUGHT TO PASS REP", ["passage"]),
    ]


def test_ought_to_pass_counts_next_to_engrossment_and_ought_not_to_pass():
    # LD 115 (132): Senate accepts the Minority OTP-AM report (RC 232), fails engrossment (RC 270); the House
    # accepts Ought Not to Pass (RC 250, "(DEAD)"). No enactment or final roll call, so the OTP vote counts.
    assert _scrape_bill_page("280095523") == [
        ("S-RC 232", "ACCEPT MINORITY OUGHT TO PASS AS AMENDED REPORT", ["passage"]),
        ("S-RC 270", "PASSAGE TO BE ENGROSSED AS AMENDED", ["passage"]),
        ("H-RC 250", "ACC MAJ OUGHT NOT TO PASS REP", ["passage"]),
    ]


def test_enactment_replaces_ought_to_pass_only_in_its_own_chamber():
    # LD 100 (132): both chambers accept Ought to Pass (Senate RC 80, House RC 59), the House enacts by
    # roll call (RC 64). Per chamber (Ramon, OPEN-698): the House enactment replaces the House OTP vote, and
    # the Senate's OTP vote counts, since the Senate's own enactment was by voice.
    assert _scrape_bill_page("280095665") == [
        ("S-RC 80", "ACCEPT MAJORITY OUGHT TO PASS REPORT", ["passage"]),
        ("H-RC 59", "ACC MAJ OUGHT TO PASS REP", []),
        ("H-RC 64", "Enactment", ["passage"]),
    ]


# ---------------------------------------------------------------------------------------------------------------
# BROKER-564 (Ramon, OPEN-698, 2026-11-20): a YES on accepting an "Ought Not to Pass" report is a vote against the
# bill. The 14 wordings of the session-132 sample (307 roll calls), written out by hand from the OPEN-698 inventory;
# every other text of the 166 says nothing of the kind.
# ---------------------------------------------------------------------------------------------------------------

OUGHT_NOT_TO_PASS_TEXTS = {
    "ACCEPT MAJORITY OUGHT NOT TO PASS REPORT",
    "ACC MAJ OUGHT NOT TO PASS REP",
    "ACCEPT REPORT 'B' OUGHT NOT TO PASS",
    "ACC MIN OUGHT NOT TO PASS REP",
    "ACCEPT MINORITY OUGHT NOT TO PASS REPORT",
    'ACC REPORT "B" ONTP',
    'ACC REPORT "A" ONTP',
    "ACCEPT REPORT 'A' OUGHT NOT TO PASS",
    "Acc Maj Ought Not to Pass Rep",
    "ACC REPORT \"B' ONTP",
    "ACC REPORT 'B' ONTP",
    'REPORT "A" ONTP',
    'REPORT "B" ONTP',
    'acc report "b" ontp',
}


@pytest.mark.parametrize("text", ALL_TEXTS_132, ids=lambda t: t["motion"])
def test_yes_is_against_exactly_on_ought_not_to_pass(text):
    assert yes_is_against("me", text["motion"]) is (
        text["motion"] in OUGHT_NOT_TO_PASS_TEXTS
    )


def test_the_ought_not_to_pass_texts_are_the_307_roll_calls():
    found = [t for t in ALL_TEXTS_132 if t["motion"] in OUGHT_NOT_TO_PASS_TEXTS]
    assert len(found) == 14
    assert sum(t["roll_calls"] for t in found) == 307


def test_no_other_state_has_a_yes_against_rule():
    others = [j for j in KNOWN_JURISDICTIONS if j != "me"]
    assert others
    for jurisdiction in others:
        for text in OUGHT_NOT_TO_PASS_TEXTS:
            assert yes_is_against(jurisdiction, text) is False, jurisdiction


def test_a_real_ought_not_to_pass_roll_call_is_marked():
    # LD 115, House RC 250: "ACC MAJ OUGHT NOT TO PASS REP", accepted (the bill died)
    url = BASE + "rollcall.asp?ID=280095523&chamber=House&serialnumber=250"
    scraper = _scraper({url: _page("rollcall_280095523_House_250.html")})
    (vote,) = list(scraper.scrape_vote(_bill(), "ACC MAJ OUGHT NOT TO PASS REP", url))
    assert vote.motion_classification == ["passage"]
    assert vote.extras == {"ddp_yes_is_against": True, "house-rollcall-num": "250"}


@pytest.mark.parametrize(
    "fid,motion",
    [
        ("280095524_House_114", "Enactment"),
        ("280095523_Senate_270", "PASSAGE TO BE ENGROSSED AS AMENDED"),
        ("280095557_House_185", "ADOPT HAH-126 to CAS-44"),
    ],
)
def test_other_real_roll_calls_are_not_marked(fid, motion):
    paper, chamber, rc = fid.split("_")
    url = BASE + f"rollcall.asp?ID={paper}&chamber={chamber}&serialnumber={rc}"
    scraper = _scraper({url: _page(f"rollcall_{fid}.html")})
    (vote,) = list(scraper.scrape_vote(_bill(), motion, url))
    assert "ddp_yes_is_against" not in vote.extras


# ---------------------------------------------------------------------------------------------------------------
# OPEN-948 (BROKER-631): a passed "RECEDE AND CONCUR" is passage, a failed one (the chamber insisted) is not.
# ---------------------------------------------------------------------------------------------------------------


def _recede_and_concur(outcome, motion="RECEDE AND CONCUR"):
    # SP 963 (132), Senate RC 963, which prevailed; a failed one is the same page with the outcome flipped
    url = BASE + "rollcall.asp?ID=280095566&chamber=Senate&serialnumber=963"
    html = _page("rollcall_280095566_Senate_963.html")
    assert "PREVAILS" in html
    scraper = _scraper({url: html.replace("PREVAILS", outcome)})
    (vote,) = list(scraper.scrape_vote(_bill(), motion, url))
    return vote


def test_passed_recede_and_concur_is_passage():
    vote = _recede_and_concur("PREVAILS")
    assert (vote.result, vote.motion_classification) == ("pass", ["passage"])


def test_failed_recede_and_concur_is_not_passage():
    vote = _recede_and_concur("FAILS")
    assert (vote.result, vote.motion_classification) == ("fail", [])


@pytest.mark.parametrize(
    "motion", ["RECEDE", "recede and concur with amendment", "INSIST"]
)
def test_other_recede_texts_stay_unlabelled_even_when_passed(motion):
    assert _recede_and_concur("PREVAILS", motion).motion_classification == []


def test_recede_and_concur_matches_the_class_of_text_not_one_case():
    assert RECEDE_AND_CONCUR.search("Recede and Concur")
    assert RECEDE_AND_CONCUR.search("RECEDE AND CONCUR")
    assert not RECEDE_AND_CONCUR.search("RECEDE")


# OPEN-948 (BROKER-631): the page's roll-call number orders two same-day roll calls of one chamber.
# ---------------------------------------------------------------------------------------------------------------


def _scrape_one(fid, motion):
    paper, chamber, rc = fid.split("_")
    url = BASE + f"rollcall.asp?ID={paper}&chamber={chamber}&serialnumber={rc}"
    scraper = _scraper({url: _page(f"rollcall_{fid}.html")})
    (vote,) = list(scraper.scrape_vote(_bill(), motion, url))
    return vote


def test_roll_call_number_is_the_pages_own_number_under_the_chamber_key():
    # LD 100 (132): House RC 59 (accept OTP) and RC 64 (enactment); Senate RC 80
    first = _scrape_one("280095665_House_59", "ACC MAJ OUGHT TO PASS REP")
    second = _scrape_one("280095665_House_64", "Enactment")
    senate = _scrape_one("280095665_Senate_80", "ACCEPT MAJORITY OUGHT TO PASS REPORT")
    assert first.extras == {"house-rollcall-num": "59"}
    assert second.extras == {"house-rollcall-num": "64"}
    assert senate.extras == {"senate-rollcall-num": "80"}
    assert int(first.extras["house-rollcall-num"]) < int(
        second.extras["house-rollcall-num"]
    )


@pytest.mark.parametrize(
    "fid,motion",
    [
        ("280095524_House_114", "Enactment"),
        ("280095733_Senate_651", "ENACTMENT"),
        ("280095523_Senate_270", "PASSAGE TO BE ENGROSSED AS AMENDED"),
    ],
)
def test_roll_call_number_matches_the_identifier(fid, motion):
    vote = _scrape_one(fid, motion)
    (number,) = vote.extras.values()
    assert vote.identifier.endswith(f"-RC {number}")
    assert list(vote.extras) == [
        "senate-rollcall-num" if vote.identifier[0] == "S" else "house-rollcall-num"
    ]


# ---------------------------------------------------------------------------------------------------------------
# OPEN-1359: 18 bill-chambers held a recorded floor vote that counted nothing because the text did not match.
# report_votes.json holds the real docket lines (same chamber, same day, Mac replica read 2026-12-07) of each of the
# 18 unlabelled pairs, with the text and the label the rule must give; plus 5 more bare "ACCEPT REPORT" roll calls
# found by the replay (LD 1587 House's 'OTP-AM BY CA "A"', and three whose docket says "REFERRED"; LD 2156's Senate report vote is
# replaced by its enactment roll call, which test_a_bare_report_vote_in_a_chamber_with_a_final_roll_call_is_replaced covers).
# ---------------------------------------------------------------------------------------------------------------

REPORT_ROWS = json.load(
    open(
        os.path.join(
            os.path.dirname(__file__), "fixtures", "me_open1359", "report_votes.json"
        )
    )
)


class _Vote:
    """The few fields of a VoteEvent that label_report_votes() reads and writes."""

    def __init__(self, identifier, motion, date):
        self.identifier = identifier
        self.motion_text = motion
        self.start_date = date
        self.motion_classification = vote_classification(motion)
        self.extras = {}


def _action(chamber, date, text):
    return {
        "description": text,
        "date": date,
        "organization_id": '~{"classification": "%s"}' % chamber,
    }


def _label(votes, actions):
    label_report_votes(votes, actions)
    return [v.motion_classification for v in votes]


@pytest.mark.parametrize(
    "row", REPORT_ROWS, ids=lambda r: f"{r['bill']}-{r['chamber']}"
)
def test_real_docket_decides_the_bare_report_vote(row):
    chamber = "upper" if row["chamber"] == "S" else "lower"
    vote = _Vote(row["identifier"], row["motion"], row["date"])
    actions = [_action(chamber, row["date"], t) for t in row["docket"]]
    # an action of the other chamber on the same day must not be read
    actions.append(
        _action(
            "lower" if chamber == "upper" else "upper",
            row["date"],
            "Ought Not to Pass Report ACCEPTED",
        )
    )
    assert _label([vote], actions) == [row["label"]]
    assert "ddp_yes_is_against" not in vote.extras


def test_the_ticket_counts_14_labelled_and_4_left_unlabelled():
    ticket = {
        ("LD 2066", "H"), ("LD 128", "S"), ("LD 1498", "S"), ("LD 161", "S"), ("LD 2127", "S"), ("LD 524", "S"),
        ("LD 916", "S"), ("LD 2059", "H"), ("LD 1893", "S"), ("LD 209", "S"), ("LD 2149", "S"), ("LD 2173", "S"),
        ("LD 364", "S"), ("LD 1705", "H"),
    }  # fmt: skip
    left = {("LD 335", "H"), ("LD 2104", "S"), ("LD 2143", "S"), ("LD 2229", "S")}
    got = {(r["bill"], r["chamber"]) for r in REPORT_ROWS if r["label"] == ["passage"]}
    assert ticket <= got
    assert {(r["bill"], r["chamber"]) for r in REPORT_ROWS if r["label"] == []} >= left
    assert not left & got


@pytest.mark.parametrize(
    "motion",
    [
        'OTP-AM BY CA "A"',  # LD 2059 House, LD 1587 House
        'AC OTP-AM BY CA "A"',  # LD 2066 House
        'otp-am by ca "b"',
        "OTP-AM",
        "OTP",
    ],
)
def test_otp_report_texts_with_a_by_ca_tail(motion):
    assert OUGHT_TO_PASS_REPORT.search(motion)
    assert not yes_is_against("me", motion)


@pytest.mark.parametrize(
    "motion",
    [
        "ACCEPT REPORT",
        "ACCEPTANCE OF REPORT",
        "ACC MAJORITY REPORT",
        "ACCEPT TO REJECT REPORT AND REFER BILL TO COMMITTEE",
        "ACCEPT MAJORITY TO REFER TO COMMITTEE",
    ]
    + ['ONTP BY CA "A"', "ACC ONTP", "ACT REPORT", "AC REPORT"],
)
def test_texts_that_are_not_ought_to_pass_reports(motion):
    assert not OUGHT_TO_PASS_REPORT.search(motion)


def test_final_enactment_is_passage_and_a_final_roll_call():
    assert vote_classification("FINAL ENACTMENT") == ["passage"]
    assert vote_classification("Final Enactment") == ["passage"]
    assert FINAL_ROLL_CALL.search("FINAL ENACTMENT")


def test_final_enactment_replaces_the_same_chambers_report_vote():
    votes = [
        _Vote("H-RC 1", 'OTP-AM BY CA "A"', "2026-03-03"),
        _Vote("H-RC 2", "FINAL ENACTMENT", "2026-03-04"),
    ]
    assert _label(votes, []) == [[], ["passage"]]


# Evidence rules, each on the docket lines it reads. The Ought Not to Pass cases are written by hand: none of the 18 real
# pairs is one (the replay finds no bare ONTP report), so they test the direction rule, not data.
OTP_LINE = 'ACCEPTANCE of the Ought to Pass As Amended by Committee Amendment "A" (S-494) Report PREVAILED.'
ONTP_LINE = "On motion of Senator X the Majority Ought Not to Pass Report was ACCEPTED."
ENGROSSED_LINE = 'READ A SECOND TIME and PASSED TO BE ENGROSSED AS AMENDED by Committee Amendment "A" (S-1)'


def _bare(lines, other_votes=(), day="2026-02-12"):
    vote = _Vote("S-RC 9", "ACCEPT REPORT", day)
    actions = [_action("upper", day, t) for t in lines]
    label_report_votes([vote, *other_votes], actions)
    return vote


def test_ought_to_pass_named_is_passage_not_reversed():
    vote = _bare([OTP_LINE])
    assert vote.motion_classification == ["passage"]
    assert "ddp_yes_is_against" not in vote.extras


def test_engrossed_the_same_day_is_passage_not_reversed():
    vote = _bare(["Report READ and ACCEPTED.", ENGROSSED_LINE])
    assert vote.motion_classification == ["passage"]
    assert "ddp_yes_is_against" not in vote.extras


@pytest.mark.parametrize(
    "line",
    [
        ONTP_LINE,
        'REPORT "A" ONTP ACCEPTED',
        "ACCEPTANCE of the OUGHT NOT TO PASS Report PREVAILED",
    ],
)
def test_ought_not_to_pass_named_is_passage_marked_yes_is_against(line):
    vote = _bare([line])
    assert vote.motion_classification == ["passage"]
    assert vote.extras["ddp_yes_is_against"] is True


def test_ought_not_to_pass_wins_over_an_engrossment_line():
    # an engrossment line after an ONTP line never turns it round: the direction is the named report's
    vote = _bare([ONTP_LINE, ENGROSSED_LINE])
    assert vote.extras.get("ddp_yes_is_against") is True


@pytest.mark.parametrize(
    "lines",
    [
        [],
        ["Report READ and ACCEPTED."],
        [
            "Report READ and ACCEPTED.",
            "ASSIGNED FOR SECOND READING NEXT LEGISLATIVE DAY.",
        ],  # LD 2104, 2143
        [
            "Report READ and ACCEPTED.",
            "Bills REFERRED to the Committee on HOUSING AND ECONOMIC DEVELOPMENT.",
        ],  # LD 2229
        [
            OTP_LINE,
            ONTP_LINE,
        ],  # both kinds named: which one this roll call took is not known
    ],
)
def test_no_evidence_or_both_kinds_stays_unlabelled(lines):
    vote = _bare(lines)
    assert vote.motion_classification == []
    assert "ddp_yes_is_against" not in vote.extras


def test_docket_of_another_day_or_chamber_is_not_read():
    vote = _Vote("S-RC 9", "ACCEPT REPORT", "2026-02-12")
    actions = [
        _action("upper", "2026-02-11", OTP_LINE),
        _action("lower", "2026-02-12", OTP_LINE),
    ]
    assert _label([vote], actions) == [[]]


def test_a_second_report_vote_the_same_chamber_and_day_leaves_the_bare_one_unlabelled():
    named = _Vote("S-RC 8", "ACC MIN OUGHT NOT TO PASS REP", "2026-02-12")
    vote = _bare([ONTP_LINE], other_votes=[named])
    assert vote.motion_classification == []
    bare2 = _Vote("S-RC 10", "ACCEPT REPORT", "2026-02-12")
    vote = _bare([OTP_LINE], other_votes=[bare2])
    assert vote.motion_classification == []


def test_a_bare_report_vote_in_a_chamber_with_a_final_roll_call_is_replaced():
    final = _Vote("S-RC 20", "Enactment", "2026-02-20")
    vote = _bare([OTP_LINE], other_votes=[final])
    assert vote.motion_classification == []


def test_amendment_procedure_and_recede_votes_never_become_passage():
    texts = [
        "ADOPT CAH-1",
        "INDEF PP HAH-2 TO CAH-1",
        "RECEDE",
        "INSIST",
        "ACCEPT TO REJECT REPORT AND REFER BILL TO COMMITTEE",
        "ACCEPT MAJORITY TO REFER TO COMMITTEE",
        "INDEFINITELY POSTPONE",
    ]
    votes = [_Vote(f"S-RC {i}", t, "2026-02-12") for i, t in enumerate(texts)]
    before = [v.motion_classification for v in votes]
    assert _label(votes, [_action("upper", "2026-02-12", OTP_LINE)]) == before
    assert ["passage"] not in before


def _scrape_bare_report_through_the_scraper(docket):
    """LD 5's real House roll call (RC 79, 'ACC MAJ OUGHT TO PASS REP') with the roll-calls page's link text made
    the bare 'ACCEPT REPORT', and a Bill whose docket was added by Bill.add_action, as scrape_actions() does
    (a date object, the chamber), so the actions' real shape is what scrape_votes() reads."""
    paper = "280095522"
    page = _page(f"rollcalls_{paper}.html").replace(
        "ACC MAJ OUGHT TO PASS REP", "ACCEPT REPORT"
    )
    pages = {BASE + f"rollcalls.asp?ID={paper}": page}
    for name in os.listdir(FIXTURES):
        if name.startswith(f"rollcall_{paper}_"):
            _, _, chamber, rc = name[: -len(".html")].split("_")
            url = BASE + f"rollcall.asp?ID={paper}&chamber={chamber}&serialnumber={rc}"
            pages[url] = _page(name)
    scraper = _scraper(pages)
    bill = _bill()
    (vote,) = list(scraper.scrape_votes(_bill(), BASE + f"rollcalls.asp?ID={paper}"))
    day = datetime.date.fromisoformat(vote.start_date)
    for chamber, text in docket(day):
        bill.add_action(text, day, chamber=chamber)
    (vote,) = list(scraper.scrape_votes(bill, BASE + f"rollcalls.asp?ID={paper}"))
    return vote


def test_bare_report_is_labelled_from_the_docket_through_scrape_votes():
    vote = _scrape_bare_report_through_the_scraper(
        lambda day: [("lower", "Reports READ."), ("lower", OTP_LINE)]
    )
    assert vote.motion_classification == ["passage"]
    assert "ddp_yes_is_against" not in vote.extras


def test_bare_report_ought_not_to_pass_is_marked_through_scrape_votes():
    vote = _scrape_bare_report_through_the_scraper(
        lambda day: [("lower", ONTP_LINE), ("upper", OTP_LINE)]
    )
    assert vote.motion_classification == ["passage"]
    assert vote.extras["ddp_yes_is_against"] is True


def test_bare_report_with_no_docket_evidence_stays_unlabelled_through_scrape_votes():
    vote = _scrape_bare_report_through_the_scraper(
        lambda day: [("lower", "Reports READ."), ("upper", OTP_LINE)]
    )
    assert vote.motion_classification == []
