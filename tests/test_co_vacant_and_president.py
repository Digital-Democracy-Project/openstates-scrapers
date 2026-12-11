"""OPEN-1565: a Colorado Senate roll call's vacant seat is no voter, and its "President" line is the President's vote.

Real shapes read on leg.colorado.gov on 2026-12-11: SB26-074's roll (bill_votes/28438, 2026-02-17) prints
"District 21 - Vacant" (counted apart: "1 Vacant") and a "President" line, 35 rows for the page's 34 counted votes;
SB26-053's roll (bill_votes/28535, 2026-03-02) prints the President's "Yes" as its last row and has no vacancy.
The row layout is the one the scraper reads (td name, span.vote-tag). The pages here are constructed, no live calls.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
import pytest  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from openstates.utils import _make_pseudo_id  # noqa: E402

from co.bills import COBillScraper  # noqa: E402
from utils import presiding_officers  # noqa: E402

FLOOR_PAGE = """<button aria-controls="bill-votes-first-chamber"><h4>Senate Votes (1)</h4></button>
<div id="bill-votes-first-chamber"><table><tbody>
<tr><td><span>02/17/2026</span></td><td><span>x</span></td><td><span>BILL</span></td>
<td><span class="bill-votes-count-yes">{yes}</span><span class="bill-votes-count-no">0</span>
<span class="bill-votes-count-others">{other}</span></td>
<td><span><a href="https://leg.colorado.gov/bill_votes/1">votes</a></span></td></tr>
</tbody></table></div>"""

ROW = '<tr><td>{n}</td><td><span class="vote-tag {o}">{o}</span></td></tr>'


def roll(rows):
    body = "".join(ROW.format(n=n, o=o) for n, o in rows)
    return (
        "<html><body><div class='standard-table'><div class='col-12'></div>"
        f"<div class='col-12'><table class='table'>{body}</table></div></div></body></html>"
    )


@pytest.fixture(autouse=True)
def manifest(monkeypatch):
    """The manifest's votes.senate_president_by_session; tests set it through `OFFICERS`."""
    OFFICERS.clear()
    monkeypatch.setattr(
        presiding_officers, "manifest_value", lambda state, key, default=None: OFFICERS
    )


OFFICERS = {}


def scrape(rows, yes, other, officers=None, session="2026A"):
    page = lxml.html.fromstring(
        f"<html><body>{FLOOR_PAGE.format(yes=yes, other=other)}</body></html>"
    )
    scraper = COBillScraper.__new__(COBillScraper)
    scraper.get = lambda url, **kw: types.SimpleNamespace(content=roll(rows).encode())
    scraper.info = lambda *a, **k: None
    scraper.warnings = []
    scraper.warning = scraper.warnings.append
    OFFICERS.update(officers or {})
    bill = Bill("SB 74", session, "A bill", chamber="upper")
    (vote,) = scraper.scrape_votes(bill, page, "upper")
    return vote, scraper


def voters(vote):
    return [(v["voter_name"], v["option"]) for v in vote.votes]


# SB26-074 shape, kept small: three senators, the vacancy and the President (the counts leave the vacancy out)
VACANCY_DAY = [
    ("Amabile", "Yes"),
    ("Catlin", "Excused"),
    ("District 21", "Vacant"),
    ("Zamora Wilson", "Yes"),
    ("President", "Yes"),
]


def test_a_vacant_seat_is_not_stored_as_a_voter():
    vote, _ = scrape(VACANCY_DAY, yes=3, other=1)
    names = [n for n, _ in voters(vote)]
    assert "District 21" not in names
    assert names == ["Amabile", "Catlin", "Zamora Wilson", "President"]


def test_the_president_vote_survives_a_day_with_a_vacancy():
    # 5 rows on the page, 4 counted (the vacancy is counted apart): the old row count dropped the President
    vote, _ = scrape(VACANCY_DAY, yes=3, other=1)
    assert ("President", "yes") in voters(vote)
    assert len(vote.votes) == sum(c["value"] for c in vote.counts)


def test_the_president_listed_twice_is_still_stored_once():
    # bill_votes/28559: 36 rows for 35 senators, the President under their own name and as "President"
    rows = [("Amabile", "Yes"), ("Coleman", "Yes"), ("President", "Yes")]
    vote, _ = scrape(rows, yes=2, other=0)
    assert [n for n, _ in voters(vote)] == ["Amabile", "Coleman"]


def test_president_line_gets_the_senate_president_from_the_manifest():
    rows = [("Amabile", "Yes"), ("President", "Yes")]
    vote, scraper = scrape(rows, yes=2, other=0, officers={"2026A": "James Coleman"})
    president = [v for v in vote.votes if v["voter_name"] == "President"][0]
    assert president["voter_id"] == _make_pseudo_id(name="James Coleman")
    assert scraper.warnings == []


def test_without_a_manifest_name_the_line_stays_as_printed_and_warns():
    rows = [("Amabile", "Yes"), ("President", "Yes")]
    vote, scraper = scrape(rows, yes=2, other=0)
    president = [v for v in vote.votes if v["voter_name"] == "President"][0]
    assert president["voter_id"] == _make_pseudo_id(name="President")
    assert len(scraper.warnings) == 1


def test_other_voters_are_left_as_printed():
    rows = [("Amabile", "Yes"), ("President", "Yes")]
    vote, _ = scrape(rows, yes=2, other=0, officers={"2026A": "James Coleman"})
    amabile = [v for v in vote.votes if v["voter_name"] == "Amabile"][0]
    assert amabile["voter_id"] == _make_pseudo_id(name="Amabile")
