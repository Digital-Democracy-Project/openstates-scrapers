"""OPEN-1073: a Vermont roll call is labelled passage only when its text does not name an amendment vote.

vt/bills.py used to hard-code classification="passage" on every roll call (an action with a VoteHeaderID). The rule
is now the "vt" block of scrapers/config/motion_classification.yaml. The first two texts are real, saved by the
Fargate probes (v107 11-30 and v110 12-01; H 2's roll call 2025-03-12 failed 55-86 after "Rep. Maguire of Rutland
City moved to amend the report of the Committee on Judiciary"). The third is a plain "Passed" wording shaped like
the scraper's own result check ("Passed -- "); no real third-reading roll call text was in the samples, so it only
pins that an unseen wording keeps its old label.
"""
import json
import os
import sys
import types

import lxml.html
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from vt.bills import VTBillScraper  # noqa: E402

DISAGREED = "Which was disagreed to on a Roll Call Failed -- Needed 71 of 141 to Pass -- Yeas = 55, Nays = 86"
# shaped like the saved v107 text, with the "agreed" form (the probe report names both forms; its numbers are not kept)
AGREED = "Which was agreed to on a Roll Call Passed -- Needed 71 of 141 to Pass -- Yeas = 100, Nays = 41"
PROPOSAL = (
    "Proposal of amendment agreed to on roll call, requested by Senator Collamore, "
    "Passed -- Needed 15 of 30 to Pass -- Yeas = 17, Nays = 13"
)
UNSEEN_PASSED = "Read 3rd time & passed on a roll call Passed -- Needed 76 of 150 to Pass -- Yeas = 100, Nays = 40"


def scrape_votes(
    full_status,
    chamber_code="H",
    previous_action=None,
    request_line=None,
    members=None,
    header_id="14",
):
    pages = {
        "loadBillsReleased": {
            "data": [{"BillNumber": "H. 2", "Title": "t", "Body": "H"}]
        },
        "loadBillsIntroduced": {"data": []},
        "loadAllResolutionsByChamber": {"data": []},
        "loadBillDetailedStatus": {
            "data": (
                [
                    {
                        "FullStatus": text,
                        "ChamberCode": chamber_code,
                        "StatusDate": "03/12/2025",
                        "keywords": "",
                    }
                    for text in (previous_action, request_line)
                    if text
                ]
            )
            + [
                {
                    "FullStatus": full_status,
                    "ChamberCode": chamber_code,
                    "StatusDate": "03/12/2025",
                    "keywords": "",
                    "VoteHeaderID": header_id,
                }
            ]
        },
        "loadBillRollCallDetails": {
            "data": members
            or [
                {"MemberName": "Maguire of Rutland City", "MemberVote": "Yea"},
                {"MemberName": "Smith of Elsewhere", "MemberVote": "Nay"},
            ]
        },
    }

    def get(url):
        (key,) = [k for k in pages if k in url]
        text = json.dumps(pages[key])
        return types.SimpleNamespace(
            text=text, headers={"Content-Type": "application/json"}
        )

    scraper = VTBillScraper.__new__(VTBillScraper)
    scraper.get = get
    scraper.warning = lambda *a, **k: None
    scraper.jurisdiction = types.SimpleNamespace(get_year_slug=lambda s: "2026")
    # the page's internal id is read from the serialised document: put the quoted path in its text
    scraper.lxmlize = lambda url: lxml.html.fromstring(
        '<html><body><script>"bill/loadBillDetailedStatus/2026/123"</script></body></html>'
    )
    return [
        o
        for o in scraper.scrape(session="2025-2026")
        if o.__class__.__name__ == "VoteEvent"
    ]


@pytest.mark.parametrize("text", [DISAGREED, AGREED, PROPOSAL])
def test_amendment_roll_calls_are_not_passage(text):
    (vote,) = scrape_votes(text)
    assert vote.motion_text == text
    assert vote.motion_classification == []


def test_failed_amendment_keeps_its_fail_result():
    (vote,) = scrape_votes(DISAGREED)
    assert vote.result == "fail"


def test_unseen_wording_keeps_the_old_passage_label():
    (vote,) = scrape_votes(UNSEEN_PASSED)
    assert vote.motion_classification == ["passage"] and vote.result == "pass"


# OPEN-1393: the five real vote events of the v152 probe (counts only), each with the action just before it.
CONFERENCE_ADOPTED = "Which was agreed to on a Roll Call Passed -- Needed 67 of 134 to Pass -- Yeas = 92, Nays = 42"
CONFERENCE_ACTION = "Committee of Conference report adopted (House bill)"
RELIEF = "Which was disagreed to on a Roll Call Failed -- Needed 67 of 134 to Pass -- Yeas = 48, Nays = 86"
REAL = [
    (CONFERENCE_ADOPTED, CONFERENCE_ACTION, ["passage"]),  # H 91, House 2025-05-29
    (
        PROPOSAL,
        "Reported favorably by Senator Lyons for Committee on Appropriations",
        [],
    ),  # H 91 Senate
    (
        RELIEF,
        "Rep. Galfetti of Barre Town moved to relieve the Committee on Environment",
        [],
    ),  # H 70 2026-02-05
    (
        RELIEF,
        "Rep. Higley of Lowell moved to relieve the Committee on Environment",
        [],
    ),  # H 70 2026-05-12
    (
        DISAGREED,
        "Rep. Maguire of Rutland City moved to amend the report of the Committee on Judiciary",
        [],
    ),  # H 2
]


@pytest.mark.parametrize("text,previous,label", REAL)
def test_conference_report_adoption_is_passage_only_after_its_own_action(
    text, previous, label
):
    (vote,) = scrape_votes(text, previous_action=previous)
    assert vote.motion_classification == label
    assert (
        vote.motion_text == text
    )  # the stored text and the identifier do not carry the action
    assert previous not in vote.identifier


def test_failed_conference_report_adoption_is_passage_too():
    # unseen in the samples: the broker reads the label, never the result (11-24 rule)
    (vote,) = scrape_votes(
        DISAGREED,
        previous_action="Committee of Conference report not adopted (House bill)",
    )
    assert vote.motion_classification == ["passage"] and vote.result == "fail"


def test_conference_action_does_not_rescue_an_amendment_text():
    (vote,) = scrape_votes(PROPOSAL, previous_action=CONFERENCE_ACTION)
    assert vote.motion_classification == []


def test_roll_call_with_no_previous_action_keeps_its_label():
    (vote,) = scrape_votes(DISAGREED)
    assert vote.motion_classification == []


# OPEN-1492: real Senate texts of the first full scrape (vt-aeb6b252ac6f, read on the Mac replica 2026-12-10), each
# with the action the scraper hands the classifier (the one before the roll call, past a request line).
RECOMMENDATION = (
    "Recommendation of amendment by Committee on Judiciary agreed to on roll call, requested by Senator Hardy, "
    "Passed -- Needed 15 of 30 to Pass -- Yeas = 17, Nays = 13"
)
RECOMMENDATION_AS_AMENDED = (
    "Recommendation of amendment, as amended, agreed to on roll call requested by Senator Ingalls, "
    "Passed -- Needed 15 of 30 to Pass -- Yeas = 17, Nays = 13"
)
COMMIT = (
    "Senator(s) Heffernan motion to commit bill to Committee on Education disagreed to on roll call "
    "requested by Sen. Weeks, Failed -- Needed 15 of 30 to Pass -- Yeas = 8, Nays = 22"
)
MOTION_TO_AMEND = (
    "Pending third reading, motion to amend Senate proposal of amendment disagreed to on roll call, "
    "requested by Senator Collamore, Failed -- Needed 15 of 30 to Pass -- Yeas = 13, Nays = 17"
)
THIRD_READING = (
    "Read 3rd time & passed on roll call, requested by Senator Mattos, "
    "Passed -- Needed 15 of 30 to Pass -- Yeas = 20, Nays = 10"
)
THIRD_READING_REFUSED = (
    "3rd reading refused on roll call, requested by Senator Ram Hinsdale, "
    "Failed -- Needed 15 of 30 to Pass -- Yeas = 12, Nays = 18"
)


def bare(senator, result, needed="15 of 30", yeas=17, nays=13):
    return (
        f"Roll Call, requested by Senator {senator}, {result} -- Needed {needed} to Pass -- "
        f"Yeas = {yeas}, Nays = {nays}"
    )


@pytest.mark.parametrize(
    "text", [RECOMMENDATION, RECOMMENDATION_AS_AMENDED, COMMIT, MOTION_TO_AMEND]
)
def test_senate_committee_amendment_and_commit_motion_votes_are_not_passage(text):
    (vote,) = scrape_votes(text, chamber_code="S")
    assert vote.motion_classification == []


@pytest.mark.parametrize("text", [THIRD_READING, THIRD_READING_REFUSED])
def test_senate_third_reading_votes_stay_passage(text):
    # a failed one too: the broker reads the label, never the result (11-24 rule)
    (vote,) = scrape_votes(text, chamber_code="S")
    assert vote.motion_classification == ["passage"]


# the bare "Roll Call, requested by Senator X" vote: (bill, action before it, its text, label)
BARE = [
    ("H 454", "Proposal of amendment by Senator(s) Beck; text", bare("Beck", "Failed", yeas=13, nays=17), []),
    ("H 454", "Rules suspended on motion of Senator Baruth", bare("Gulick", "Passed", "22 of 29", 26, 3), []),
    ("H 489", "Sen. Baruth moved to suspend rules to take up for immediate consideration", bare("White", "Failed", "22 of 29", 16, 13), []),
    ("H 931", "Proposal of amendment not agreed to", bare("Weeks", "Failed", yeas=11, nays=19), []),
    ("H 657", "Motion disagreed to", bare("Weeks", "Failed", yeas=13, nays=17), []),
    ("H 740", "Motion to substitute proposal of amendment agreed to", bare("Ram Hinsdale", "Passed"), []),
    ("H 493", "Point of order on ground of lack of germaneness raised by Senator Baruth sustained", bare("Beck", "Failed", "23 of 30", 13, 17), []),
    ("H 740", "Committee of Conference report adopted", bare("Watson", "Passed"), ["passage"]),
    ("S 325", "Committee of Conference report adopted", bare("Watson", "Passed", yeas=28, nays=2), ["passage"]),
    ("S 190", "House proposal of amendment concurred in", bare("Collamore", "Passed"), ["passage"]),
    ("S 193", "House proposal of amendment concurred in", bare("Hashim", "Passed", yeas=29, nays=1), ["passage"]),
]  # fmt: skip


@pytest.mark.parametrize("bill,previous,text,label", BARE)
def test_bare_senate_roll_call_is_passage_only_after_a_final_action(
    bill, previous, text, label
):
    (vote,) = scrape_votes(text, chamber_code="S", previous_action=previous)
    assert vote.motion_classification == label


def test_bare_senate_roll_call_with_no_previous_action_is_unlabelled():
    (vote,) = scrape_votes(bare("Beck", "Passed"), chamber_code="S")
    assert vote.motion_classification == []


def test_request_line_is_passed_over_to_the_action_the_vote_was_taken_on():
    # H 740 2026-05-27: "Committee of Conference report adopted", "Roll Call, Requested by Sen. Watson", then the vote
    (vote,) = scrape_votes(
        bare("Watson", "Passed"),
        chamber_code="S",
        previous_action="Committee of Conference report adopted",
        request_line="Roll Call, Requested by Sen. Watson",
    )
    assert vote.motion_classification == ["passage"]


def test_request_line_after_a_non_final_action_stays_unlabelled():
    (vote,) = scrape_votes(
        bare("Hardy", "Failed", yeas=7, nays=23),
        chamber_code="S",
        previous_action="Proposal of amendment not agreed to",
        request_line="Roll Call, Requested by Sen. Hardy",
    )
    assert vote.motion_classification == []


def test_conference_action_does_not_rescue_a_committee_amendment_vote():
    (vote,) = scrape_votes(
        RECOMMENDATION,
        chamber_code="S",
        previous_action="Committee of Conference report adopted",
    )
    assert vote.motion_classification == []
