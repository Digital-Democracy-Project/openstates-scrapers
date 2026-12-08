"""OPEN-1400: a New Hampshire veto override passes only with two thirds of those voting (yes / (yes + no)).

VETO is every veto-override roll call of the 112-event NH probe sample (v156, 2026-12-08): (motion, yes, no, expected
result). The old rule (yeas > nays) stored the House's SB 434 (165-140) and SB 552 (161-142) as pass. The Senate's 16-8
(two thirds exactly) passes. If the saved vote_event files are on this machine, the same lines are also read from them.
"""
import glob
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nh.bills import NHBillScraper, vote_result  # noqa: E402

VETO = [
    ("Veto Override", 165, 140, "fail"),  # SB 434
    ("Veto Override", 161, 142, "fail"),  # SB 552
    ("Veto Override", 84, 216, "fail"),
    ("Veto Override", 257, 44, "pass"),
    ("VETO MESSAGE - Roll Call Required", 16, 8, "pass"),  # exactly two thirds
    ("VETO MESSAGE - Roll Call Required", 23, 1, "pass"),
    ("VETO MESSAGE - Roll Call Required", 8, 16, "fail"),
    ("VETO MESSAGE - Roll Call Required", 5, 19, "fail"),
    ("VETO MESSAGE - Roll Call Required", 0, 24, "fail"),
]


@pytest.mark.parametrize("motion,yes,no,expected", VETO)
def test_veto_override_needs_two_thirds(motion, yes, no, expected):
    assert vote_result(motion, yes, no) == expected


def test_one_vote_short_of_two_thirds_fails():
    assert vote_result("Veto Override", 200, 100) == "pass"
    assert vote_result("Veto Override", 199, 100) == "fail"


@pytest.mark.parametrize(
    "motion",
    ["OTP", "Ought to Pass", "ITL", "Concur", "Adopt Floor Amendment", "Table"],
)
def test_other_votes_stay_yeas_over_nays(motion):
    assert vote_result(motion, 165, 140) == "pass"
    assert vote_result(motion, 140, 165) == "fail"
    assert vote_result(motion, 10, 10) == "fail"


SAMPLE = "/Users/agentsmith/.claude/jobs/d9b8eda9/tmp/follow/nh-v156/_probe/nh/vote_event_*.json"


@pytest.mark.skipif(
    not glob.glob(SAMPLE), reason="saved NH probe vote events not on this machine"
)
def test_saved_sample_lines():
    seen_veto = 0
    for path in glob.glob(SAMPLE):
        event = json.load(open(path))
        counts = {c["option"]: c["value"] for c in event["counts"]}
        yes, no = counts["yes"], counts["no"]
        got = vote_result(event["motion_text"], yes, no)
        if event["motion_text"] in (
            "Veto Override",
            "VETO MESSAGE - Roll Call Required",
        ):
            seen_veto += 1
            assert got == (
                "pass" if yes * 3 >= (yes + no) * 2 and yes else "fail"
            ), path
        else:
            assert got == event["result"] == ("pass" if yes > no else "fail"), path
    assert (
        seen_veto == 13
    )  # 4 Veto Override + 9 VETO MESSAGE events; VETO lists each distinct line once


def test_scraper_stores_the_two_thirds_result():
    rows = []
    for i, (motion, yes, no, _) in enumerate(VETO[:2] + VETO[4:5], start=1):
        body = "S" if motion.startswith("VETO") else "H"
        fields = [
            "2026",
            body,
            str(i),
            "05/07/2026 10:00:00 AM",
            "SB1",
            str(yes),
            str(no),
            "0",
            "0",
            "",
            "",
            motion,
            "",
            "",
        ]
        rows.append("|".join(fields))
    rows.append(
        "|".join(
            [
                "2026",
                "H",
                "9",
                "05/07/2026 10:00:00 AM",
                "SB1",
                "165",
                "140",
                "0",
                "0",
                "",
                "",
                "OTP",
                "",
                "",
            ]
        )
    )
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
        "SB1": __import__("openstates.scrape", fromlist=["Bill"]).Bill(
            "SB 1", "2026", "t", chamber="upper"
        )
    }
    got = [
        (v.motion_text, v.counts[0]["value"], v.result)
        for v in scraper.scrape_votes("2026")
    ]
    assert got == [
        ("Veto Override", 165, "fail"),
        ("Veto Override", 161, "fail"),
        ("VETO MESSAGE - Roll Call Required", 16, "pass"),
        ("OTP", 165, "pass"),
    ]
