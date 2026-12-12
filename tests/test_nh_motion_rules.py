"""OPEN-1399: New Hampshire's votes are labelled by the "nh" block of scrapers/config/motion_classification.yaml.

TABLE is every distinct motion text of the 112 vote events of the NH probe sample (v156, 2026-12-08), with the number of
events. Before this change the scraper stored "passage" on all of them.
"""
import os
import sys
import types
from collections import defaultdict

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion, yes_is_against  # noqa: E402
from nh.bills import NHBillScraper  # noqa: E402

PASSAGE_TEXTS = {
    "OTPA": 19,
    "OTP": 5,
    "Ought to Pass": 6,
    "Ought to Pass w/Amendment": 9,
    "Adopt CofC Report": 1,
    "Veto Override": 4,
    "VETO MESSAGE - Roll Call Required": 9,
}
ITL_TEXTS = {"Inexpedient to Legislate": 15, "ITL": 7}
NOT_PASSAGE_TEXTS = {
    "Concur": 5,  # OPEN-1612: a vote on the other chamber's amendment, not the whole-bill vote
    "Adopt Floor Amendment": 9,
    "Adopt Amendment": 7,
    "Floor Amendment": 1,
    "Committee Amendment": 2,
    "Table": 4,
    "Laid on Table": 2,
    "Reconsider": 1,
    "Reconsideration": 1,
    "Interim Study": 2,
    "Refer to Interim Study": 2,
    "Indefinitely Postpone": 1,
}


@pytest.mark.parametrize("text", list(PASSAGE_TEXTS) + list(ITL_TEXTS))
def test_passage_wordings(text):
    assert classify_motion("nh", text) == ["passage"]


@pytest.mark.parametrize("text", list(NOT_PASSAGE_TEXTS))
def test_procedural_wordings_are_not_passage(text):
    assert classify_motion("nh", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "Concur with amendment",  # plausible wordings that merely start like a passage text
        "Ought to Pass motion failed",
        "Non-concur",
        "ITL Amendment",
        "Some new wording",
    ],
)
def test_unseen_wording_is_unlabelled(text):
    assert classify_motion("nh", text) == []


def test_concur_is_never_passage():
    # OPEN-1612: real replica texts, any casing; fails if a '^concur' passage rule comes back
    for text in ["Concur", "concur", "CONCUR"]:
        assert classify_motion("nh", text) == []
    # whole-bill votes next to it are untouched
    for text in ["OTP", "OTPA", "ITL", "Ought to Pass", "Inexpedient to Legislate", "Adopt CofC Report"]:
        assert classify_motion("nh", text) == ["passage"]


def test_table_is_the_sample():
    everything = {**PASSAGE_TEXTS, **ITL_TEXTS, **NOT_PASSAGE_TEXTS}
    assert sum(everything.values()) == 112
    assert len(everything) == 21
    # coverage after (before: 112 of 112 were "passage"): 53 passage, 22 passage with a YES against, 37 unlabelled (OPEN-1612: Concur is no longer passage)
    assert (sum(PASSAGE_TEXTS.values()), sum(ITL_TEXTS.values()), sum(NOT_PASSAGE_TEXTS.values())) == (53, 22, 37)


def test_only_itl_is_a_yes_against():
    assert all(yes_is_against("nh", t) for t in ITL_TEXTS)
    assert not any(yes_is_against("nh", t) for t in list(PASSAGE_TEXTS) + list(NOT_PASSAGE_TEXTS))


def _summary(num, body, bill, motion, yeas=10, nays=5):
    fields = ["2026", body, str(num), "05/07/2026 10:00:00 AM", bill, str(yeas), str(nays), "0", "0", "", "", motion, "", ""]
    return "|".join(fields)


def test_scraper_labels_each_kind_of_vote():
    rows = [
        _summary(1, "H", "SB1", "OTP"),
        _summary(2, "H", "SB1", "ITL"),
        _summary(3, "S", "SB1", "Adopt Floor Amendment"),
        _summary(4, "S", "SB1", "Concur"),
    ]
    members = "<html><body><select name='ctl00$pageBody$lstMembers'></select></body></html>"
    pages = {
        "byAnyMember": types.SimpleNamespace(content=members.encode()),
        "RollCallSummary": types.SimpleNamespace(content="\n".join(rows).encode()),
        "RollCallHistory": types.SimpleNamespace(content=b""),
    }

    def get(url, **kwargs):
        return next(v for k, v in pages.items() if k in url)

    scraper = NHBillScraper.__new__(NHBillScraper)
    scraper.get = get
    scraper.warning = lambda *a, **k: None
    scraper.legislators = {}
    scraper.bills_by_id = {"SB1": __import__("openstates.scrape", fromlist=["Bill"]).Bill("SB 1", "2026", "t", chamber="upper")}
    votes = list(scraper.scrape_votes("2026"))
    got = {v.motion_text: (v.motion_classification, v.extras.get("ddp_yes_is_against")) for v in votes}
    assert got == {
        "OTP": (["passage"], None),
        "ITL": (["passage"], True),
        "Adopt Floor Amendment": ([], None),
        "Concur": ([], None),
    }


# OPEN-1592: the six Senate floor votes that carried other wordings (replica 2026-12-12, NH 2026, 403 events)
SIX_SENATE_TEXTS = [
    "Ought to Pass with Amendment- Sections 1-10 and the effective date",  # HB 1268
    "Ought to Pass w/ Amendment Sections 14, 15 & effective date",  # HB 751
    "Ought To Pass w/ Amendment - Remainder",  # HB 751, HB 1735
    "Conference Committee Report",  # HB 1300, HB 609
]


@pytest.mark.parametrize("text", SIX_SENATE_TEXTS)
def test_senate_wordings_are_passage(text):
    assert classify_motion("nh", text) == ["passage"]


@pytest.mark.parametrize(
    "text",
    [
        "Floor Amendment - Remainder",
        "Floor Amendment- Sections 14, 15, & effective date",
        "Adopt Floor Amendment",
        "Committee Amendment",
        "Conference Committee Report Filed",
        "Ought to Pass with Amendment on the Remainder",  # not a stored text: stays unlabelled
    ],
)
def test_amendment_and_near_miss_texts_stay_unlabelled(text):
    assert classify_motion("nh", text) == []
