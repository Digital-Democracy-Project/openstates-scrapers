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


def scrape_votes(full_status, chamber_code="H", previous_action=None):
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
                        "FullStatus": previous_action,
                        "ChamberCode": chamber_code,
                        "StatusDate": "03/12/2025",
                        "keywords": "",
                    }
                ]
                if previous_action
                else []
            )
            + [
                {
                    "FullStatus": full_status,
                    "ChamberCode": chamber_code,
                    "StatusDate": "03/12/2025",
                    "keywords": "",
                    "VoteHeaderID": "14",
                }
            ]
        },
        "loadBillRollCallDetails": {
            "data": [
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
