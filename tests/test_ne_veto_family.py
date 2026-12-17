"""OPEN-1743: Nebraska's governor-veto family is read as what it is.

The lines are real, as the Mac replica stores them (2026-12-17; counts there: "Presented to Governor" 371, "Approved by
Governor" 362, "Returned by Governor without approval" 7, "Failed to become law notwithstanding ..." 6, "Becomes law
without Governor's signature" 2, the override motion "filed" 6). The test puts them in a bill page's history table and
runs the scraper's own action reader over it. No test makes a live call.

No "Passed notwithstanding ..." line is stored for Nebraska yet; its test uses the wording the Wisconsin and Utah
scrapers' failed-override lines mirror and only pins the tag, so it is an assumption, not a seen line.
"""
from html import escape

import lxml.html
import pytest
from openstates.scrape import Bill

from ne.bills import NEBillScraper

EXEC = '~{"classification": "executive"}'
LEG = '~{"classification": "legislature"}'

VETO = "Returned by Governor without approval on April 16, 2026"
MOTION = "Cavanaugh, J. MO585 That LB1256 becomes law notwithstanding the objections of the Governor filed"
FAILED = "Failed to become law notwithstanding the objections of the Governor 24-24-1"


def scrape(*texts):
    rows = "".join(
        f"<tr><td>Apr 16, 2026</td><td>{escape(t)}</td></tr>" for t in reversed(texts)
    )
    page = lxml.html.fromstring(
        f'<html><body><table class="history"><tbody>{rows}</tbody></table></body></html>'
    )
    scraper = NEBillScraper(jurisdiction="x", datadir="/tmp")
    bill = Bill("LB 1256", "109", "A bill", chamber="legislature")
    scraper.scrape_actions(bill, page)
    return {a["description"]: a for a in bill.actions}


def test_the_veto_line_is_an_executive_veto_filed_under_the_executive():
    a = scrape(VETO)[VETO]
    assert a["classification"] == ["executive-veto"]
    assert a["organization_id"] == EXEC


def test_a_failed_override_is_the_legislatures_and_a_veto_override_failure():
    a = scrape(FAILED)[FAILED]
    assert a["classification"] == ["veto-override-failure"]
    assert a["organization_id"] == LEG


def test_the_override_motion_is_the_legislatures_and_stays_a_filing():
    a = scrape(MOTION)[MOTION]
    assert a["classification"] == ["filing"]
    assert a["organization_id"] == LEG


def test_a_passed_override_is_a_veto_override_passage_of_the_legislature():
    text = "Passed notwithstanding the objections of the Governor 30-19-0"
    a = scrape(text)[text]
    assert a["classification"] == ["veto-override-passage"]
    assert a["organization_id"] == LEG


def test_becomes_law_without_signature_is_became_law_under_the_executive():
    text = "Becomes law without Governor's signature"
    a = scrape(text)[text]
    assert a["classification"] == ["became-law"]
    assert a["organization_id"] == EXEC


@pytest.mark.parametrize(
    "text,tag",
    [
        ("Presented to Governor on  April 10, 2026", ["executive-receipt"]),
        ("Approved by Governor on April 14, 2026", ["executive-signature"]),
        ("Message from Governor", []),
    ],
)
def test_other_governor_lines_keep_their_tag_and_the_executive(text, tag):
    a = scrape(text)[text]
    assert a["classification"] == tag
    assert a["organization_id"] == EXEC
