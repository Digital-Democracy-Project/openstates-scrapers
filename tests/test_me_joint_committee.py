"""OPEN-1745: Maine's joint-committee lines are stored under the legislature, not under the Senate or the House.

A Maine standing committee is joint (members of both chambers), but the floor docket (LawMakerWeb dockets.asp)
files its "Placed in Legislative Files (DEAD)" line, and the "possession of the Committee" lines, under the
Senate or the House, so the website read "Died in the Senate" for a bill the joint committee never reported.
The lines below are the real ones stored on the Mac replica (Maine 132nd, 2026-12-18): LD 2197, LD 218, LD 373,
LD 1140, LD 483, LD 2044, LD 2241, LD 174, LD 16. Floor actions keep their chamber. No test makes a live call.
"""
import json
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from me.actions import joint_committee_chamber  # noqa: E402
from me.bills import MEBillScraper  # noqa: E402

# (docket chamber, real stored line)
JOINT = [
    (
        "upper",
        "Pursuant to Joint Rule 310.3 Placed in Legislative Files (DEAD)",
    ),  # LD 2197
    (
        "upper",
        "Pursuant to Joint Rule 310.3, Placed in Legislative Files (DEAD).",
    ),  # LD 426
    ("upper", "Placed in Legislative Files (DEAD)"),  # LD 218
    ("lower", "Placed in the Legislative Files. (DEAD)"),  # LD 373
    (
        "upper",
        "Died in Possession of the Committee Upon Conclusion of the 132nd Legislature and PLACED IN THE "
        "LEGISLATIVE FILES",
    ),  # LD 1140
    (
        "lower",
        "The Bill was in the possession of the Committee on Appropriations and Financial Affairs when the "
        "Legislature adjourned Sine Die and was placed in the Legislative Files. (DEAD)",
    ),  # LD 483
]
# stay with their chamber: a bill that died in a chamber's own possession, a floor vote on a report, and the
# Senate's roll call that carries a "Placed in Legislative Files (DEAD)" ending
FLOOR = [
    (
        "upper",
        "Died in Possession of the Senate when the Legislature adjourned Sine Die and was PLACED IN THE "
        "LEGISLATIVE FILES. (DEAD)",
    ),  # LD 2044
    (
        "lower",
        "The Bill was in the possession of the House when the Legislature adjourned Sine Die and was placed "
        "in the Legislative Files. (DEAD)",
    ),  # LD 2241
    (
        "upper",
        "Placed in Legislative Files (DEAD) Roll Call Number 207 Yeas 17 - Nays 14 - Excused 3 - Absent 1",
    ),  # LD 174
    (
        "lower",
        "On motion of Representative KUHN of Falmouth, the Majority Ought Not to Pass Report was ACCEPTED.",
    ),  # LD 16
    ("lower", "The Bill was REFERRED to the Committee on TAXATION."),
]


@pytest.mark.parametrize("chamber,line", JOINT)
def test_a_joint_committee_line_is_the_legislatures(chamber, line):
    assert joint_committee_chamber(line, chamber) == "legislature"


@pytest.mark.parametrize("chamber,line", FLOOR)
def test_a_floor_line_keeps_its_chamber(chamber, line):
    assert joint_committee_chamber(line, chamber) == chamber


def test_the_governor_and_legislature_are_left_alone():
    line = JOINT[2][1]
    assert joint_committee_chamber(line, "executive") == "executive"
    assert joint_committee_chamber(line, "legislature") == "legislature"


ROW = '<tr><td>{d}</td><td align="center">{c}</td><td class="sectionbody">{a}</td></tr>'


def stored_through_the_scraper(rows):
    """Run the scraper's docket reader over a docket page of (date, chamber name, line) rows."""
    html = (
        "<html><body><table><tr><td><div><b>Date</b></div></td><td><b>Chamber</b></td><td><b>Action</b></td></tr>"
        + "".join(ROW.format(d=d, c=c, a=a) for d, c, a in rows)
        + "</table></body></html>"
    )
    scraper = MEBillScraper(jurisdiction="x", datadir="/tmp")
    scraper.dockets = {"u": html}
    bill = Bill("LD 1", "132R1", "", chamber="upper")
    with mock.patch.object(scraper, "get", return_value=mock.Mock(text=html)):
        scraper.scrape_actions(bill, "u")
    # organization_id is '~{"classification": "upper"}'
    return [
        (a["description"], json.loads(a["organization_id"][1:])["classification"])
        for a in bill.actions
    ]


def test_the_docket_reader_files_the_joint_lines_under_the_legislature():
    rows = [
        ("3/1/2025", "House", "The Bill was REFERRED to the Committee on TAXATION."),
        ("4/1/2026", "Senate", JOINT[0][1]),
        ("4/2/2026", "House", JOINT[3][1]),
        ("4/3/2026", "Senate", FLOOR[0][1]),
    ]
    got = stored_through_the_scraper(rows)
    assert got == [
        (rows[0][2], "lower"),
        (rows[1][2], "legislature"),
        (rows[2][2], "legislature"),
        (rows[3][2], "upper"),
    ]
