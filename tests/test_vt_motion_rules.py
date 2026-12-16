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

from vt.bills import VTBillScraper, vote_classification  # noqa: E402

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
    bill_number="H. 2",
):
    pages = {
        "loadBillsReleased": {
            "data": [{"BillNumber": bill_number, "Title": "t", "Body": "H"}]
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
    assert "passage" not in vote.motion_classification
    # OPEN-1068: the Senate's own text names the amendment; the generic House text with no action before it stays unlabelled
    assert vote.motion_classification == (["amendment"] if text == PROPOSAL else [])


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
        ["amendment"],  # OPEN-1068: the Senate's own text names the amendment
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
        ["amendment"],  # OPEN-1068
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
    assert vote.motion_classification == ["amendment"]  # OPEN-1068: an amendment, still not passage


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


def bare(senator, result, needed="15 of 30", yeas=17, nays=13):
    return (
        f"Roll Call, requested by Senator {senator}, {result} -- Needed {needed} to Pass -- "
        f"Yeas = {yeas}, Nays = {nays}"
    )


@pytest.mark.parametrize(
    "text,label",
    [
        (RECOMMENDATION, []),  # names a committee: left unlabelled (OPEN-1068)
        (RECOMMENDATION_AS_AMENDED, []),
        (COMMIT, []),
        (MOTION_TO_AMEND, ["amendment"]),  # OPEN-1068
    ],
)
def test_senate_committee_amendment_and_commit_motion_votes_are_not_passage(text, label):
    (vote,) = scrape_votes(text, chamber_code="S")
    assert vote.motion_classification == label


def test_senate_third_reading_vote_stays_passage():
    (vote,) = scrape_votes(THIRD_READING, chamber_code="S")
    assert vote.motion_classification == ["passage"]


# the bare "Roll Call, requested by Senator X" vote: (bill, action before it, its text, label)
BARE = [
    ("H 454", "Proposal of amendment by Senator(s) Beck; text", bare("Beck", "Failed", yeas=13, nays=17), []),
    ("H 454", "Rules suspended on motion of Senator Baruth", bare("Gulick", "Passed", "22 of 29", 26, 3), []),
    ("H 489", "Sen. Baruth moved to suspend rules to take up for immediate consideration", bare("White", "Failed", "22 of 29", 16, 13), []),
    ("H 931", "Proposal of amendment not agreed to", bare("Weeks", "Failed", yeas=11, nays=19), ["amendment"]),
    ("H 657", "Motion disagreed to", bare("Weeks", "Failed", yeas=13, nays=17), []),
    ("H 740", "Motion to substitute proposal of amendment agreed to", bare("Ram Hinsdale", "Passed"), ["amendment"]),
    ("H 493", "Point of order on ground of lack of germaneness raised by Senator Baruth sustained", bare("Beck", "Failed", "23 of 30", 13, 17), []),
    ("H 740", "Committee of Conference report adopted", bare("Watson", "Passed"), ["passage"]),
    ("S 325", "Committee of Conference report adopted", bare("Watson", "Passed", yeas=28, nays=2), ["passage"]),
    ("S 190", "House proposal of amendment concurred in", bare("Collamore", "Passed"), []),  # OPEN-1606: a vote on the other chamber's amendment
    ("S 193", "House proposal of amendment concurred in", bare("Hashim", "Passed", yeas=29, nays=1), []),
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


def test_request_line_after_a_non_final_action_is_not_passage():
    (vote,) = scrape_votes(
        bare("Hardy", "Failed", yeas=7, nays=23),
        chamber_code="S",
        previous_action="Proposal of amendment not agreed to",
        request_line="Roll Call, Requested by Sen. Hardy",
    )
    assert vote.motion_classification == ["amendment"]  # OPEN-1068: an amendment vote, not passage


def test_conference_action_does_not_rescue_a_committee_amendment_vote():
    (vote,) = scrape_votes(
        RECOMMENDATION,
        chamber_code="S",
        previous_action="Committee of Conference report adopted",
    )
    assert vote.motion_classification == []


# OPEN-1606 (the owner, 2026-12-11): real texts of the 12-10 scrape (Mac replica, read 2026-12-11), each with the action
# the scraper hands the classifier. Passage is the chamber's whole-bill vote, a failed one too, and a constitutional amendment.
HOUSE_PASSED = "Which was agreed to on a Roll Call Passed -- Needed 72 of 143 to Pass -- Yeas = 119, Nays = 24"  # H 218
HOUSE_IN_CONCURRENCE = "Which was agreed to on a Roll Call Passed -- Needed 70 of 139 to Pass -- Yeas = 85, Nays = 54"  # S 218
HOUSE_PR3 = "Which was agreed to on a Roll Call Passed -- Needed 70 of 140 to Pass -- Yeas = 125, Nays = 15"  # PR 3
HOUSE_CONCURRED_IN_AMENDMENT = "Which was agreed to on a Roll Call Passed -- Needed 68 of 135 to Pass -- Yeas = 133, Nays = 2"  # H 657
HOUSE_THIRD_READING_ORDERED = "Which was agreed to on a Roll Call Passed -- Needed 69 of 138 to Pass -- Yeas = 87, Nays = 51"  # H 141
HOUSE_COMMITTEE_REPORT = "Which was agreed to on a Roll Call Passed -- Needed 71 of 141 to Pass -- Yeas = 120, Nays = 21"  # H 772
SENATE_PR = "Proposed Constitutional Amendment agreed to on roll call, Passed -- Needed 15 of 29 to Pass -- Yeas = 29, Nays = 0"
SENATE_ORDERED = "3rd reading ordered on roll call Passed -- Needed 15 of 30 to Pass -- Yeas = 29, Nays = 1"  # S 44
SENATE_REFUSED = (
    "3rd reading refused on roll call, requested by Senator Ram Hinsdale, "
    "Failed -- Needed 16 of 30 to Pass -- Yeas = 15, Nays = 16"
)  # H 772
SENATE_PASSED_IN_CONCURRENCE = (
    "Read 3rd time & passed in concurrence on roll call, requested by Senator Beck, "
    "Passed -- Needed 15 of 30 to Pass -- Yeas = 17, Nays = 13"
)  # H 489
SENATE_ADOPTED = (
    "Read 3rd time & adopted on roll call requested by Senator Ingalls, "
    "Passed -- Needed 14 of 27 to Pass -- Yeas = 27, Nays = 0"
)  # SR 25
VETO = "Veto of the Governor sustained by a vote of Yeas = 83, Nays = 52"  # H 727

HOUSE_PASSAGE = [
    ("H. 218", HOUSE_PASSED, "Passed"),
    ("S. 218", HOUSE_IN_CONCURRENCE, "Passed in concurrence"),
    ("S. 126", HOUSE_PASSED, "Read third time and passed in concurrence with proposal of amendment"),
    ("PR. 3", HOUSE_PR3, "Adopted in concurrence"),
]  # fmt: skip


@pytest.mark.parametrize("number,text,previous", HOUSE_PASSAGE)
def test_house_passage_and_adoption_roll_calls_are_passage(number, text, previous):
    (vote,) = scrape_votes(text, previous_action=previous, bill_number=number)
    assert vote.motion_classification == ["passage"]


def test_house_failed_passage_vote_is_passage_too():
    text = HOUSE_PASSED.replace("agreed", "disagreed").replace("Passed --", "Failed --")
    (vote,) = scrape_votes(text, previous_action="Passed", bill_number="H. 218")
    assert vote.motion_classification == ["passage"] and vote.result == "fail"


@pytest.mark.parametrize(
    "text,previous",
    [
        (HOUSE_THIRD_READING_ORDERED, "Third Reading ordered"),
        (HOUSE_COMMITTEE_REPORT, "Report of Committee on General and Housing, as amended, agreed to"),
        (HOUSE_CONCURRED_IN_AMENDMENT, "Senate proposal of amendment concurred in"),
        (DISAGREED, "Rep. Maguire of Rutland City demanded yeas and nays"),
    ],
)  # fmt: skip
def test_house_second_reading_committee_report_and_concurrence_in_amendment_are_not_passage(
    text, previous
):
    (vote,) = scrape_votes(text, previous_action=previous, bill_number="H. 141")
    assert vote.motion_classification == []


@pytest.mark.parametrize(
    "number,text,previous,chamber",
    [
        ("H.R. 12", HOUSE_PASSED, "Adopted", "H"),  # House resolution
        ("J.R.S. 56", HOUSE_PR3, "Adopted in concurrence", "H"),  # adjournment joint resolution
        ("S.R. 25", SENATE_ADOPTED, "Rules suspended & bill placed on all remaining stages of passage", "S"),
        ("J.R.S. 42", SENATE_ORDERED, None, "S"),
        ("H.C.R. 1", HOUSE_PASSED, "Passed", "H"),
        ("J.R.H. 1", THIRD_READING, None, "S"),
    ],
)  # fmt: skip
def test_a_resolution_other_than_a_constitutional_amendment_is_never_passage(
    number, text, previous, chamber
):
    (vote,) = scrape_votes(
        text, chamber_code=chamber, previous_action=previous, bill_number=number
    )
    assert vote.motion_classification == []


@pytest.mark.parametrize("number", ["PR. 3", "PR. 4"])
def test_constitutional_amendment_adoption_is_passage_in_both_chambers(number):
    (senate,) = scrape_votes(SENATE_PR, chamber_code="S", bill_number=number)
    (house,) = scrape_votes(
        HOUSE_PR3, previous_action="Adopted in concurrence", bill_number=number
    )
    assert senate.motion_classification == [
        "passage"
    ] and house.motion_classification == ["passage"]


def test_senate_second_reading_ordered_and_refused_are_not_passage():
    (ordered,) = scrape_votes(SENATE_ORDERED, chamber_code="S", bill_number="S. 44")
    (refused,) = scrape_votes(SENATE_REFUSED, chamber_code="S", bill_number="H. 772")
    assert ordered.motion_classification == [] and refused.motion_classification == []
    assert refused.result == "fail"


def test_senate_passed_in_concurrence_is_passage_but_concurred_in_amendment_is_not():
    (passed,) = scrape_votes(
        SENATE_PASSED_IN_CONCURRENCE, chamber_code="S", bill_number="H. 489"
    )
    (concurred,) = scrape_votes(
        bare("Collamore", "Passed"),
        chamber_code="S",
        previous_action="House proposal of amendment concurred in",
        bill_number="S. 190",
    )  # fmt: skip
    assert passed.motion_classification == ["passage"]
    assert concurred.motion_classification == []


def test_whole_bill_veto_override_stays_passage():
    (vote,) = scrape_votes(
        VETO,
        previous_action="Rules suspended and taken up for immediate consideration",
        bill_number="H. 727",
    )
    assert vote.motion_classification == ["passage"] and vote.result == "fail"


@pytest.mark.parametrize("bill_type", ["bill", "constitutional amendment"])
def test_the_gate_keeps_passage_for_a_bill_and_a_constitutional_amendment(bill_type):
    assert vote_classification(SENATE_PASSED_IN_CONCURRENCE, None, bill_type) == [
        "passage"
    ]


@pytest.mark.parametrize(
    "bill_type", ["resolution", "joint resolution", "concurrent resolution"]
)
def test_the_gate_removes_passage_for_a_resolution_of_any_kind(bill_type):
    assert vote_classification(SENATE_PASSED_IN_CONCURRENCE, None, bill_type) == []


@pytest.mark.parametrize(
    "previous",
    [
        "Passed over",  # not seen: shaped like the real ones, to pin that the rule is not a prefix match
        "Adopted recommendation of amendment by Committee on Judiciary",
        "Passed in concurrence with Senate proposal of amendment, motion to amend",
        "Read third time and passed in concurrence with proposal of amendment, as amended",
    ],
)
def test_house_passage_rule_is_not_a_prefix_match(previous):
    (vote,) = scrape_votes(HOUSE_PASSED, previous_action=previous, bill_number="H. 218")
    assert vote.motion_classification == []
