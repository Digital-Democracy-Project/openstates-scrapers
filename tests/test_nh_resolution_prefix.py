"""OPEN-1612: New Hampshire counts bills, CACR and joint resolutions only (Ramon 2026-12-11).

A floor vote on a simple or concurrent resolution (HR, SR, HCR, SCR) keeps its result and counts but gets no passage
label. Texts and bills are real (replica, NH 2026): HR 19 "OTP", HR 35 "OTPA", HR 42 "OTP", HR 45 "OTPA", HCR 12 "ITL".
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from nh.bills import NHBillScraper, nh_motion_classification  # noqa: E402


@pytest.mark.parametrize(
    "bill_id,text",
    [
        ("HR19", "OTP"),
        ("HR35", "OTPA"),
        ("HR42", "OTP"),
        ("HR45", "OTPA"),
        ("HCR12", "ITL"),
        ("SR1", "OTP"),
        ("SCR1", "Ought to Pass"),
        ("hr19", "OTP"),
    ],
)
def test_resolution_votes_are_unlabelled(bill_id, text):
    assert nh_motion_classification(bill_id, text) == []


@pytest.mark.parametrize(
    "bill_id,text",
    [
        ("HB1", "OTP"),
        ("HB1", "OTPA"),
        ("SB1", "Ought to Pass"),
        ("SB1", "ITL"),
        ("CACR1", "OTP"),
        ("CACR1", "ITL"),
        ("HJR1", "OTP"),
        ("SJR1", "OTPA"),
        ("HB1", "Adopt CofC Report"),
        ("SB1", "Veto Override"),
    ],
)
def test_bills_cacr_and_joint_resolutions_stay_passage(bill_id, text):
    assert nh_motion_classification(bill_id, text) == ["passage"]


@pytest.mark.parametrize(
    "text", ["Ought to Pass w/ Amendment - Remainder", "Conference Committee Report"]
)
def test_other_texts_follow_the_yaml_block_for_a_bill(text):
    from classify_motion import classify_motion

    assert nh_motion_classification("HB1", text) == classify_motion("nh", text)


def _summary(num, body, bill, motion):
    fields = [
        "2026",
        body,
        str(num),
        "05/07/2026 10:00:00 AM",
        bill,
        "10",
        "5",
        "0",
        "0",
        "",
        "",
        motion,
        "",
        "",
    ]
    return "|".join(fields)


def test_scraper_keeps_resolution_result_and_counts_without_a_label():
    rows = [
        _summary(1, "H", "HR19", "OTP"),
        _summary(2, "H", "HB1", "OTP"),
        _summary(3, "H", "HCR12", "ITL"),
    ]
    members = (
        "<html><body><select name='ctl00$pageBody$lstMembers'></select></body></html>"
    )
    pages = {
        "byAnyMember": types.SimpleNamespace(content=members.encode()),
        "RollCallSummary": types.SimpleNamespace(content="\n".join(rows).encode()),
        "RollCallHistory": types.SimpleNamespace(content=b""),
    }
    scraper = NHBillScraper.__new__(NHBillScraper)
    scraper.get = lambda url, **kw: next(v for k, v in pages.items() if k in url)
    scraper.warning = lambda *a, **k: None
    scraper.legislators = {}
    scraper.bills_by_id = {
        "HR19": Bill("HR 19", "2026", "t", chamber="lower"),
        "HB1": Bill("HB 1", "2026", "t", chamber="lower"),
        "HCR12": Bill("HCR 12", "2026", "t", chamber="lower"),
    }
    votes = {v.identifier: v for v in scraper.scrape_votes("2026")}
    assert votes["1"].motion_classification == []
    assert votes["3"].motion_classification == []
    assert votes["1"].result == "pass"
    assert [c["value"] for c in votes["1"].counts if c["option"] == "yes"] == [10]
    assert votes["2"].motion_classification == ["passage"]


def test_only_the_passage_label_is_removed(monkeypatch):
    # a non-passage label from the nh block would survive for a resolution (the block has none today)
    monkeypatch.setattr("nh.bills.classify_motion", lambda j, m: ["passage", "other"])
    assert nh_motion_classification("HR19", "OTP") == ["other"]
    assert nh_motion_classification("HB1", "OTP") == ["passage", "other"]
