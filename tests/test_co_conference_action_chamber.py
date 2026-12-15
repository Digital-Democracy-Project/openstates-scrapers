"""OPEN-1725: a Colorado conference committee action is filed under "legislature", not the unknown "joint".

Five 2026A bills (HB26-1038, 1084, 1184, 1206, 1258) were saved by the scraper but never stored: each has one action
"First Conference Committee Result was to Adopt Rerevised w/ Amendments" whose page actor is "ConfComm". The scraper
filed it under "joint", which is not an organization classification core accepts, so core skipped the whole bill
without a log line. Reproduced against core's importer on a throwaway Postgres (7cb0a21e): 0 bills stored with
"joint", all 5 with "legislature" (64 vote events). The dates and text below are the five real rows (govbot copy);
the page is built here around them, no live calls.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
from openstates.data.common import ORGANIZATION_CLASSIFICATIONS  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from openstates.utils import _make_pseudo_id  # noqa: E402

from co.bills import COBillScraper  # noqa: E402

CONF = "First Conference Committee Result was to Adopt Rerevised w/ Amendments"
FIVE = [
    ("HB26-1038", "04/10/2026"),
    ("HB26-1084", "04/29/2026"),
    ("HB26-1184", "05/07/2026"),
    ("HB26-1206", "05/13/2026"),
    ("HB26-1258", "05/07/2026"),
]


def actions(rows):
    html = "<div id='bill-histories'><table><tbody>%s</tbody></table></div>" % "".join(
        "<tr><td><span>%s</span></td><td><span>%s</span></td><td><span>%s</span></td></tr>"
        % row
        for row in rows
    )
    scraper = COBillScraper.__new__(COBillScraper)
    bill = Bill("HB 1038", legislative_session="2026A", title="t")
    scraper.scrape_actions(bill, lxml.html.fromstring(html))
    return bill.actions


@pytest.mark.parametrize("bill, date", FIVE)
def test_the_conference_action_is_filed_under_an_accepted_organization(bill, date):
    (action,) = actions([(date, "ConfComm", CONF)])
    assert action["description"] == CONF
    assert action["organization_id"] == _make_pseudo_id(classification="legislature")
    assert "legislature" in ORGANIZATION_CLASSIFICATIONS


@pytest.mark.parametrize("bill, date", FIVE)
def test_every_organization_a_bill_names_is_one_core_accepts(bill, date):
    # a bill with every kind of actor the page has: none may name a classification core would fail to resolve
    rows = [
        ("06/04/2026", "Governor", "Governor Signed"),
        (date, "ConfComm", CONF),
        ("04/01/2026", "Senate", "Senate Third Reading Passed - No Amendments"),
        ("03/01/2026", "House", "House Third Reading Passed - No Amendments"),
    ]
    for action in actions(rows):
        classification = action["organization_id"].split('"')[3]
        assert classification in ORGANIZATION_CLASSIFICATIONS


def test_the_other_actors_keep_their_chamber():
    rows = [
        ("06/04/2026", "Governor", "Governor Signed"),
        ("04/01/2026", "Senate", "Senate Third Reading Passed - No Amendments"),
        ("03/01/2026", "House", "House Third Reading Passed - No Amendments"),
    ]
    got = {a["description"]: a["organization_id"] for a in actions(rows)}
    assert got == {
        "Governor Signed": _make_pseudo_id(classification="executive"),
        "Senate Third Reading Passed - No Amendments": _make_pseudo_id(
            classification="upper"
        ),
        "House Third Reading Passed - No Amendments": _make_pseudo_id(
            classification="lower"
        ),
    }
