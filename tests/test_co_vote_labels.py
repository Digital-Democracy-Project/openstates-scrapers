"""OPEN-1019: Colorado's votes are labelled from the motion and the list they come from, not all "passage".

The scraper hard-coded "passage" on both lists of a bill page: the committee accordion ("Refer House Bill 26-1033, as
amended, to the Committee of the Whole.", "Adopt amendment L.004") and the floor tables (a code as the motion: BILL,
REPASS, CONCUR ...). The rule is the "co" block of scrapers/config/motion_classification.yaml.

fixtures/co_open1019/saved_votes.json is the 10-31 probe sample (10 bills, 153 votes from a Fargate dry scrape: the
list each came from, the motion text and the result; no member names). The meaning of each floor code is read from the
bill's own action on the vote's day in the same sample (see the yaml block). The two bill pages the scraper reads are
constructed here (the selectors the scraper uses, around a real committee and a real floor row), as no saved Colorado
page is in the repo.
"""
import collections
import json
import os
import re
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
import pytest  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

from classify_motion import classify_motion  # noqa: E402
from co.bills import COBillScraper  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "co_open1019", "saved_votes.json"
)
SAVED = json.load(open(FIXTURE))

PASSAGE = ["passage"]
COMMITTEE = ["committee-passage"]
AMENDMENT = ["amendment"]


def wording(motion):
    """The motion with its bill number and amendment name taken out."""
    m = re.sub(r"(House Bill|Senate|HB) ?\d{2}-?\d+", r"\1 N", motion)
    return re.sub(r"\bL\.\d+( \([^)]*\))?|J\.001", "AMD", m)


# the label each wording must get, written from the legislature's own words (action text) and the rule in the yaml
LABELS = {
    ("floor", "BILL"): PASSAGE,
    ("floor", "REPASS"): PASSAGE,
    # BROKER-662 (Ramon 2026-12-11): a vote on the other chamber's amendments or on a conference report is not the
    # vote on the bill; the REPASS after it is
    ("floor", "CONCUR"): [],
    ("floor", "ADOPT"): [],
    ("floor", "ADOPT CCR"): [],
    ("floor", "NOT CNCR"): [],
    ("floor", "PERM"): [],
    ("floor", "AMD (L.019)"): AMENDMENT,
    ("floor", "AMD (H.001)"): AMENDMENT,
    ("floor", "AMEND (L.031)"): AMENDMENT,
    ("floor", "AMEND (L.016)"): AMENDMENT,
}


def expected(source, motion):
    if (source, motion) in LABELS:
        return LABELS[(source, motion)]
    w = wording(motion)
    if source == "committee":
        if w.startswith("Adopt amendment"):
            return AMENDMENT
        if re.match(r"Refer .+ to the Committee (of the Whole|on )", w):
            return COMMITTEE
        if w.startswith(("Postpone", "Move the draft", "Reconsider")):
            return []
    raise AssertionError(f"no expected label for {source}: {motion}")


@pytest.fixture
def scraper():
    return COBillScraper.__new__(COBillScraper)


def test_every_saved_vote_gets_the_label_its_wording_names(scraper):
    assert len(SAVED) == 153
    for row in SAVED:
        assert scraper.vote_type(row["motion"], row["source"]) == expected(
            row["source"], row["motion"]
        ), row


def test_label_counts_on_the_saved_votes_before_and_after(scraper):
    after = collections.Counter(
        (r["source"], tuple(scraper.vote_type(r["motion"], r["source"]))) for r in SAVED
    )

    # before: all 153 were "passage". After, by list:
    assert after == {
        (
            "floor",
            ("passage",),
        ): 30,  # BILL 20, REPASS 10
        ("floor", ("amendment",)): 4,  # AMD / AMEND (...)
        ("floor", ()): 13,  # PERM 2, NOT CNCR 1, CONCUR 8, ADOPT 1, ADOPT CCR 1
        (
            "committee",
            ("committee-passage",),
        ): 37,  # "Refer ... to the Committee of the Whole / on ..."
        ("committee", ("amendment",)): 66,  # "Adopt amendment ..."
        (
            "committee",
            (),
        ): 3,  # "Postpone ... indefinitely", "Reconsider SB ...", "Move the draft of ... Conference Committee"
    }
    assert (
        sum(1 for r in SAVED if "passage" not in expected(r["source"], r["motion"]))
        == 123
    )


@pytest.mark.parametrize(
    "source,motion,label",
    [
        # a lost vote carries the same label as a won one: the result says it failed
        ("floor", "BILL", PASSAGE),
        ("floor", "REPASS", PASSAGE),
        # BROKER-662: the texts of the Mac replica of 2026A (4,465 vote events), each one's own label
        ("floor", "CONCUR", []),
        ("floor", "ADOPT", []),
        ("floor", "ADOPT CCR", []),
        ("floor", "NOT CNCR", []),
        ("floor", "RES", []),
        ("floor", "RESOLUTION", []),
        ("floor", "PERM", []),
        # the committee's amendment and a referral never count as passage, whatever the list
        ("committee", "Adopt amendment L.004", AMENDMENT),
        ("committee", "Adopt amendment L.004, as amended", AMENDMENT),
        (
            "committee",
            "Refer Senate Bill 26-087 to the Committee of the Whole.",
            COMMITTEE,
        ),
        (
            "committee",
            "Refer House Bill 26-1033 to the Committee of the Whole and with a recommendation that it be placed on the consent calendar.",
            COMMITTEE,
        ),
        # constructed (not in the saved sample): a code in a committee row, a motion nothing names, and no text
        ("committee", "BILL", []),
        ("floor", "MISC", []),
        # read on HB26-1410 (2026-11-29, OPEN-1019): the MISC calendar's motion, a floor amendment in Committee of the Whole
        ("floor", "LIMIT", []),
        ("floor", "AMD (H.006)", AMENDMENT),
        ("floor", "", []),
        ("floor", "Floor vote", []),
    ],
)
def test_the_co_wordings(scraper, source, motion, label):
    assert scraper.vote_type(motion, source) == label


def test_the_rule_reads_the_source_for_a_committee_referral():
    # a referral wording is committee-passage only from the committee list
    text = "Refer House Bill 26-1033 to the Committee of the Whole."
    assert classify_motion("co", text, bill_action=f"committee: {text}") == COMMITTEE
    assert classify_motion("co", text, bill_action=f"floor: {text}") == []


COMMITTEE_PAGE = """<div id="bill-activity-committees"><div class="gen-accordion">
<button><h4>04/27/2026 | House Appropriations (2)</h4></button><table><tbody>
<tr><td><span>Refer House Bill 26-1033, as amended, to the Committee of the Whole.</span></td><td><span>passed</span></td>
<td><span><a href="https://leg.colorado.gov/committee_meeting_hearing_items/1/votes/1">votes</a></span></td></tr>
<tr><td><span>Adopt amendment L.004</span></td><td><span>passed</span></td>
<td><span><a href="https://leg.colorado.gov/committee_meeting_hearing_items/1/votes/2">votes</a></span></td></tr>
</tbody></table></div></div>"""

FLOOR_ROW = """<tr><td><span>{date}</span></td><td><span>x</span></td><td><span>{motion}</span></td>
<td><span class="bill-votes-count-yes">40</span><span class="bill-votes-count-no">20</span>
<span class="bill-votes-count-others">5</span></td>
<td><span><a href="https://leg.colorado.gov/bill_votes/{n}">votes</a></span></td></tr>"""

FLOOR_PAGE = """<button aria-controls="bill-votes-first-chamber"><h4>House Votes (3)</h4></button>
<div id="bill-votes-first-chamber"><table><tbody>{rows}</tbody></table></div>"""

VOTES_PAGE = "<html><body><div class='standard-table'></div></body></html>"


def scrape(motions):
    floor = "".join(
        FLOOR_ROW.format(date="04/28/2026", motion=m, n=i)
        for i, m in enumerate(motions)
    )
    page = lxml.html.fromstring(
        f"<html><body>{COMMITTEE_PAGE}{FLOOR_PAGE.format(rows=floor)}</body></html>"
    )
    scraper = COBillScraper.__new__(COBillScraper)
    scraper.get = lambda url, **kw: types.SimpleNamespace(content=VOTES_PAGE.encode())
    scraper.info = lambda *a, **k: None
    bill = Bill("HB 1033", "2026A", "A bill", chamber="lower")
    return list(scraper.scrape_votes(bill, page, "lower"))


def test_scrape_votes_labels_each_list_by_its_own_rule_and_validates():
    votes = scrape(["BILL", "AMD (L.019)", "PERM", "CONCUR"])

    assert [(v.motion_text, v.motion_classification) for v in votes] == [
        (
            "Refer House Bill 26-1033, as amended, to the Committee of the Whole.",
            COMMITTEE,
        ),
        ("Adopt amendment L.004", AMENDMENT),
        ("BILL", PASSAGE),
        ("AMD (L.019)", AMENDMENT),
        ("PERM", []),
        ("CONCUR", []),
    ]
    for v in votes:
        v.validate()


# OPEN-1779: the 13 Colorado committee votes of 2026A that stayed unlabelled (texts from the Mac replica, trimmed)
OPEN_1779_LABELLED = [
    ("committee", "Referred to Full House for final action.", COMMITTEE),
    ("committee", "Amended, referred to Full House for final action.", COMMITTEE),
    (
        "committee",
        "Referred to Full Senate for final action and with a recommendation that it be placed on the consent calendar.",
        COMMITTEE,
    ),
    (
        "committee",
        "Move Senate Resolution 26-001 to the full Senate with a favorable recommendation",
        COMMITTEE,
    ),
    ("committee", "L.004", AMENDMENT),
    ("committee", "J.001", AMENDMENT),
    ("committee", "Amendment J.003", AMENDMENT),
    (
        "committee",
        'Adopt a conceptual amendment to amendment L.002 on page 1, line 9, add "strike" before "lines".',
        AMENDMENT,
    ),
    (
        "committee",
        "This is a conceptual amendmen:reverse L001 that was passed in the House.",
        AMENDMENT,
    ),
]

# real texts that must keep the label they had before (unlabelled, or what the older rules give)
OPEN_1779_UNCHANGED = [
    ("committee", "Postpone House Bill 26-1222 indefinitely.", []),
    ("committee", "Reconsider SB 26-080", []),
    ("committee", "Reconsider motion to refer to the COW", []),
    ("committee", "Lay over the bill until May 14th", []),
    (
        "committee",
        "Adopt the first conference committee report to House Bill 26-1258.",
        [],
    ),
    (
        "committee",
        "Start with the Senate version of the bill but adjust the Dental Cap up",
        [],
    ),
    ("floor", "Roll Call Vote", []),
    ("floor", "COW * (S.001)", []),
    ("floor", "COMM REPORT (SA)", []),
    ("floor", "LIMIT", []),
    ("floor", "PERM", []),
    ("floor", "BILL", PASSAGE),
    (
        "committee",
        "Refer House Bill 26-1033, as amended, to the Committee of the Whole.",
        COMMITTEE,
    ),
    ("committee", "Adopt amendment L.004", AMENDMENT),
    ("floor", "AMD (L.019)", AMENDMENT),
]


@pytest.mark.parametrize(
    "source,motion,label", OPEN_1779_LABELLED + OPEN_1779_UNCHANGED
)
def test_open_1779_labels(scraper, source, motion, label):
    assert scraper.vote_type(motion, source) == label
