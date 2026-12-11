"""OPEN-1565: a Colorado joint committee's vote is the whole legislature's, not the House's.

Headings read on leg.colorado.gov on 2026-12-11: "04/23/2026 | Conference Committee - HB26-1380 (1)" (three senators and
three representatives; roll committee_meeting_hearing_items/30505/votes/45198) and "03/19/2026 | Committee on Legal
Services (1)" (SB26-083, "Refer Senate Bill 26-083 to the Committee of the Whole."). The scraper filed every heading
that does not start with "Senate" under the House, so the senators on them never matched anyone (core matches a voter by
the event's chamber). Under "legislature" core matches members of either chamber (OPEN-608, as Oregon's joint
committees). The pages here are constructed around the real headings and motions, no live calls.
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from openstates.utils import _make_pseudo_id  # noqa: E402

from co.bills import COBillScraper  # noqa: E402

PAGE = """<div id="bill-activity-committees"><div class="gen-accordion">
<button><h4>{heading}</h4></button><table><tbody>
<tr><td><span>{motion}</span></td><td><span>The motion passed on a vote of 5-0.</span></td>
<td><span><a href="https://leg.colorado.gov/committee_meeting_hearing_items/1/votes/11">votes</a></span></td></tr>
</tbody></table></div></div>"""

VOTES_PAGE = "<html><body><div class='standard-table'></div></body></html>"


def organization(heading, motion="Adopt amendment L.001"):
    page = lxml.html.fromstring(
        f"<html><body>{PAGE.format(heading=heading, motion=motion)}</body></html>"
    )
    scraper = COBillScraper.__new__(COBillScraper)
    scraper.get = lambda url, **kw: types.SimpleNamespace(content=VOTES_PAGE.encode())
    scraper.info = lambda *a, **k: None
    bill = Bill("HB 1380", "2026A", "A bill", chamber="lower")
    (vote,) = scraper.scrape_votes(bill, page, "lower")
    vote.validate()
    return vote.organization


def org(classification):
    return _make_pseudo_id(classification=classification)


@pytest.mark.parametrize(
    "heading",
    [
        "04/23/2026 | Conference Committee — HB26-1380 (1)",
        "05/13/2026 | Conference Committee — SB26-193 (1)",
        "03/19/2026 | Committee on Legal Services (1)",
    ],
)
def test_a_joint_committee_vote_is_the_legislatures(heading):
    assert organization(heading) == org("legislature")


@pytest.mark.parametrize(
    "heading,expected",
    [
        ("04/14/2026 | Senate Appropriations (2)", "upper"),
        ("04/06/2026 | House Appropriations (1)", "lower"),
        ("04/27/2026 | Senate Education (4)", "upper"),
        # near misses stay as they were: only the two joint headings move
        ("04/06/2026 | Joint Budget Committee (1)", "lower"),
        ("04/06/2026 | State, Civic, Military & Veterans Affairs (1)", "lower"),
        ("04/06/2026 | Legal Services Review (1)", "lower"),
    ],
)
def test_every_other_committee_keeps_its_chamber(heading, expected):
    assert organization(heading) == org(expected)
