"""OPEN-1149: Ohio's roll calls are labelled by the API's committee and amended flags first, then by the "oh" block of
scrapers/config/motion_classification.yaml.

The table is prod's read of the 100-bill probe sample (dev-probe-oh-20261201-v110-100, 65 roll calls, note d03007b,
counts only): each motion text with the labels the scraper stored before this change. The block is built to change none of
them: "Passed" is passage, "Reported" is a committee report ("Concurred in Senate amendments" was passage until OPEN-1629). The House form of the
concurrence ("Concurred in House amendments") is NOT in the sample and is constructed here.
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion, is_lost_motion  # noqa: E402
from oh.bills import OHBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

# (motion_text, committee flag, amended flag, labels stored before, roll calls in the sample)
SAMPLE = [
    ("Passed", None, False, ["passage"], 30),
    ("Reported", "Judiciary", False, ["committee-passage"], 25),
    ("Reported", "Judiciary", True, ["amendment", "committee-passage"], 6),
    ("Concurred in Senate amendments", None, False, [], 4),  # OPEN-1629: was passage
]


def run(description, cmte, amended, result="Passed", bill_id="HB 1", title="A bill"):
    scraper = OHBillScraper.__new__(OHBillScraper)
    scraper.legislators = {"a1": "Ann Able", "b2": "Bob Baker"}
    actions = [
        {
            "description": description,
            "occurred": "2026-02-04T00:00:00",
            "chamber": "House",
            "cmte_name": cmte,
            "amended": amended,
            "result": result,
            "revno": 7,
            "yeas": ["a1", "b2"],
            "nays": [],
        }
    ]
    scraper.get = lambda url: types.SimpleNamespace(json=lambda: actions)
    scraper.warning = lambda *a, **k: None
    bill = Bill(bill_id, "136", title, chamber="lower")
    (vote,) = list(scraper.scrape_votes_api(bill, "136", {"number": "hb1"}))
    return vote


def test_the_sample_is_the_whole_read():
    assert sum(n for *_, n in SAMPLE) == 65


@pytest.mark.parametrize("text,cmte,amended,stored,n", SAMPLE)
def test_every_sampled_wording_keeps_the_label_it_was_stored_with(
    text, cmte, amended, stored, n
):
    assert run(text, cmte, amended).motion_classification == stored


def test_the_text_rule_alone_names_the_wordings():
    assert classify_motion("oh", "Passed") == ["passage"]
    assert classify_motion("oh", "Concurred in Senate amendments") == []
    assert classify_motion("oh", "Reported") == ["committee-passage"]


def test_the_house_form_of_the_concurrence_is_not_passage_either():
    # constructed: the Senate's bills get this wording
    assert classify_motion("oh", "Concurred in House amendments") == []
    assert run("Concurred in House amendments", None, False).motion_classification == []


def test_a_wording_not_yet_seen_stays_passage_as_before():
    assert run("Adopted", None, False, result="Adopted").motion_classification == [
        "passage"
    ]
    assert classify_motion("oh", "Some new wording") == ["passage"]


def test_the_committee_flag_still_wins_over_the_text():
    # a committee's "Passed" keeps the committee label
    assert run("Passed", "Judiciary", False).motion_classification == [
        "committee-passage"
    ]


def test_an_amended_floor_passed_vote_is_passage():
    # OPEN-1313: the amended flag says the bill was amended, not that the vote was on an amendment
    assert run("Passed", None, True).motion_classification == ["passage"]


def test_the_one_label_that_changes_is_a_report_without_the_committee_flag():
    # not in the sample (all 31 "Reported" carry the flag): it was passage, it is now the committee report it says it is
    assert run("Reported", None, False).motion_classification == ["committee-passage"]


# OPEN-1149: the four real "Conference report agreed to" votes (Mac replica 2026-12-11), with the committee flag the API
# gave and the label stored before: HB 96 and SB 56 each have one stored as committee-passage and one as passage.
CONFERENCE_LINES = [
    # (bill, chamber, date, committee flag, label stored before)
    ("HB 96", "House", "2025-06-26", None, ["passage"]),
    ("HB 96", "Senate", "2025-06-26", "Conference Committee", ["committee-passage"]),
    ("SB 56", "House", "2025-11-20", "Conference Committee", ["committee-passage"]),
    ("SB 56", "Senate", "2025-12-09", None, ["passage"]),
]


@pytest.mark.parametrize("bill,chamber,date,cmte,before", CONFERENCE_LINES)
def test_every_conference_report_adoption_is_passage(bill, chamber, date, cmte, before):
    vote = run("Conference report agreed to", cmte, False)
    assert vote.motion_classification == ["passage"]


def test_a_conference_report_with_the_amended_flag_is_passage_not_amendment():
    vote = run("Conference report agreed to", "Conference Committee", True)
    assert vote.motion_classification == ["passage"]


def test_a_rejected_conference_report_is_passage_with_result_fail():
    # the Ohio wording of a rejection is not stored yet: any "Conference report ..." text is the same kind of vote
    vote = run(
        "Conference report not agreed to",
        "Conference Committee",
        False,
        result="Failed",
    )
    assert vote.motion_classification == ["passage"]
    assert vote.result == "fail"


def test_the_conference_rule_is_text_only_committee_reports_keep_their_label():
    assert run("Reported", "Conference Committee", False).motion_classification == [
        "committee-passage"
    ]
    assert run("Reported", "Finance", True).motion_classification == [
        "amendment",
        "committee-passage",
    ]


def test_concurrence_and_refusal_are_not_passage_and_conference_report_is():
    # OPEN-1629: a vote on the other chamber's amendment never counts (the broker row no longer has to hide it)
    for text in (
        "Refused to concur in Senate amendments",
        "Refused to concur in House amendments",
    ):
        assert run(text, None, False, result="Failed").motion_classification == []
    assert classify_motion("oh", "Conference report agreed to") == ["passage"]


def test_a_line_item_veto_override_is_not_passage():
    # HB 96, House 2025-07-21 61-28 and Senate 2025-10-01 21-11 (Mac replica); Rule 2: a line-item override never counts
    text = "Item passed notwithstanding objections of the Governor"
    assert run(text, None, False).motion_classification == []
    assert classify_motion("oh", text) == []


# OPEN-1635 (Ramon 2026-12-12, "bills plus constitutional amendments only"): real titles and wordings from the Mac replica
# (session 136): 85 "Adopted" + "Resolution Adopted" (HR 9) + "Resolution for Immediate Adoption - Agreed To" (SJR 5).
RESOLUTION_ROWS = [
    ("HR 9", "Urge Congress to act", "Resolution Adopted"),
    ("SR 5", "Honor a teacher", "Adopted"),
    ("HCR 3", "Delegate who writes ballot arguments for amendments", "Adopted"),
    ("SCR 4", "Recognize a day", "Adopted"),
    (
        "SJR 5",
        "Confirm the appointment of James Tressel as Lieutenant Governor",
        "Adopted",
    ),
    (
        "SJR 5",
        "Confirm the appointment of James Tressel as Lieutenant Governor",
        "Resolution for Immediate Adoption - Agreed To",
    ),
    # the subject tag "Constitutional Amendment" is on these, but the titles say they only apply to Congress
    ("HJR 2", "Applies to Congress for a Convention of the States", "Adopted"),
    ("HJR 3", "Apply for Convention of the States re: term limits", "Adopted"),
    (
        "SJR 3",
        "Apply to Congress: Constitutional Convention for certain purposes",
        "Adopted",
    ),
    ("SJR 6", "Apply for Convention of the States re: term limits", "Adopted"),
    # an amendment-looking title on a plain resolution is still not counted: only a joint resolution can be one
    ("HR 20", "CA: Something", "Adopted"),
    ("HCR 20", "CA: Something", "Adopted"),
    # only the literal marker counts: anything else stays out until someone reads it
    ("SJR 11", "ca: lower case", "Adopted"),
    ("SJR 12", " CA: leading space", "Adopted"),
]
AMENDMENT_ROWS = [
    ("SJR 10", "CA: Require identification to vote", "Adopted"),
    (
        "HJR 4",
        "CA:Reconcile same sex marriage law; right to interracial marriage",
        "Adopted",
    ),
    ("HJR 1", "CA: Establish a constitutional right to hunt and fish", "Adopted"),
]


@pytest.mark.parametrize("bill_id,title,text", RESOLUTION_ROWS)
def test_a_resolution_adoption_is_not_passage(bill_id, title, text):
    vote = run(text, None, False, result="Adopted", bill_id=bill_id, title=title)
    assert vote.motion_classification == []


@pytest.mark.parametrize("bill_id,title,text", AMENDMENT_ROWS)
def test_a_ca_joint_resolution_adoption_is_still_passage(bill_id, title, text):
    vote = run(text, None, False, result="Adopted", bill_id=bill_id, title=title)
    assert vote.motion_classification == ["passage"]


def test_a_committee_report_on_a_resolution_keeps_its_label():
    vote = run("Reported", "Government Oversight", False, bill_id="SR 5", title="Honor")
    assert vote.motion_classification == ["committee-passage"]


def test_bills_are_unchanged_whatever_the_title_says():
    for bill_id in ("HB 5", "SB 7"):
        assert run(
            "Passed", None, False, bill_id=bill_id, title="x"
        ).motion_classification == ["passage"]
        assert run(
            "Adopted", None, False, result="Adopted", bill_id=bill_id, title="x"
        ).motion_classification == ["passage"]


def test_a_failed_resolution_vote_is_not_passage_either():
    vote = run("Adopted", None, False, result="Failed", bill_id="HR 1", title="x")
    assert vote.motion_classification == [] and vote.result == "fail"


# OPEN-1754: the real wordings of the Governor-objection votes on the Mac replica (session 136, read 2026-12-19) with the
# tallies the legislature's status pages show for them. "Objection of the Governor sustained" is a LOST override vote (the
# veto stands): the API calls it "Passed", the tallies are under three fifths (60 of 99 House, 20 of 33 Senate).
SUSTAINED = [
    # (bill, chamber, yeas, nays)
    ("HB 96", "House", 52, 44),
    ("HB 96", "House", 48, 47),
    ("HB 96", "House", 52, 40),
    ("HB 96", "Senate", 19, 13),
    ("SB 278", "House", 59, 36),
    ("SB 278", "House", 59, 36),
]


@pytest.mark.parametrize("bill,chamber,yeas,nays", SUSTAINED)
def test_an_objection_sustained_is_a_lost_override_not_a_passage(
    bill, chamber, yeas, nays
):
    needed = 60 if chamber == "House" else 20
    assert yeas < needed  # the tally itself says the override lost
    vote = run("Objection of the Governor sustained", None, False, bill_id=bill)
    assert vote.result == "fail"
    assert vote.motion_classification == []


def test_the_other_override_wordings_keep_result_and_label():
    # HB 96 House 2026-12-16 63-32 (over 60) and SB 61 / SB 278 Senate 22-10, 23-9 (over 20): the override won
    item = run("Item passed notwithstanding objections of the Governor", None, False)
    assert item.result == "pass" and item.motion_classification == []
    whole = run(
        "Passed notwithstanding objections of the Governor",
        None,
        False,
        bill_id="SB 61",
    )
    assert whole.result == "pass" and whole.motion_classification == ["passage"]
    assert classify_motion(
        "oh", "Passed notwithstanding objections of the Governor"
    ) == ["passage"]


def test_only_the_exact_sustained_wording_is_a_lost_motion():
    assert is_lost_motion("oh", "  Objection of the Governor sustained ")
    assert not is_lost_motion("oh", "Passed")
    assert not is_lost_motion(
        "oh", "Item passed notwithstanding objections of the Governor"
    )
    assert not is_lost_motion("ca", "Objection of the Governor sustained")


# OPEN-1754: every other odd wording of the 227 leftovers (212 unlabelled, 15 odd passage) is already what Ramon's rules say
# (OPEN-1629, OPEN-1635, OPEN-1149); this pins the real texts with their stored label so a later edit cannot move them.
LEFTOVERS = [
    # (text, bill, title, result, label)
    ("Concurred in Senate amendments", "HB 1", "x", "Passed", []),
    ("Concurred in House amendments", "SB 1", "x", "Passed", []),
    ("Refused to concur in Senate amendments", "HB 1", "x", "Failed", []),
    ("Refused to concur in House amendments", "SB 1", "x", "Failed", []),
    ("Conference report agreed to", "HB 96", "x", "Passed", ["passage"]),
    ("Conference report agreed to", "SB 56", "x", "Passed", ["passage"]),
    ("Failed passage", "SB 281", "x", "Failed", ["passage"]),
    ("Adopted", "SJR 10", "CA: Require identification to vote", "Adopted", ["passage"]),
    ("Adopted", "SJR 7", "Apply for a convention", "Adopted", []),
    ("Adopted", "HR 29", "x", "Adopted", []),
    ("Adopted", "SCR 13", "x", "Adopted", []),
]


@pytest.mark.parametrize("text,bill,title,result,label", LEFTOVERS)
def test_the_other_leftover_wordings_are_labelled_by_the_decided_rules(
    text, bill, title, result, label
):
    vote = run(text, None, False, result=result, bill_id=bill, title=title)
    assert vote.motion_classification == label
