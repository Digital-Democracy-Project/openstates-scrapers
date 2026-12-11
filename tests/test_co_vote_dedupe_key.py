"""OPEN-1544: every Colorado roll call carries its own dedupe_key (its roll-call page address).

The first Colorado scrape (12-10) collected fine and the load stopped with DuplicateItemError on a vote event
'COW * (S.001)', 2026-03-23, fail: two roll calls of one bill with the same chamber, day and wording. Kentucky,
Arizona, California and Alabama give each roll call a dedupe_key from its own page address for the same reason.
The two bill-page layouts are constructed here as in test_co_vote_labels.py.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

from co.bills import COBillScraper  # noqa: E402

COMMITTEE_PAGE = """<div id="bill-activity-committees"><div class="gen-accordion">
<button><h4>03/23/2026 | Senate Education (4)</h4></button><table><tbody>
<tr><td><span>Adopt amendment L.004</span></td><td><span>failed</span></td>
<td><span><a href="https://leg.colorado.gov/committee_meeting_hearing_items/1/votes/11">votes</a></span></td></tr>
<tr><td><span>Adopt amendment L.004</span></td><td><span>failed</span></td>
<td><span><a href="https://leg.colorado.gov/committee_meeting_hearing_items/1/votes/12">votes</a></span></td></tr>
</tbody></table></div></div>"""

FLOOR_ROW = """<tr><td><span>03/23/2026</span></td><td><span>x</span></td><td><span>COW * (S.001)</span></td>
<td><span class="bill-votes-count-yes">{yes}</span><span class="bill-votes-count-no">{no}</span>
<span class="bill-votes-count-others">0</span></td>
<td><span><a href="https://leg.colorado.gov/bill_votes/{n}">votes</a></span></td></tr>"""

FLOOR_PAGE = """<button aria-controls="bill-votes-first-chamber"><h4>Senate Votes (2)</h4></button>
<div id="bill-votes-first-chamber"><table><tbody>{rows}</tbody></table></div>"""

VOTES_PAGE = "<html><body><div class='standard-table'></div></body></html>"


def scrape(extra_floor=""):
    # two floor roll calls with the same chamber, day and wording, told apart by their page only
    floor = (
        FLOOR_ROW.format(yes=10, no=20, n=101)
        + FLOOR_ROW.format(yes=12, no=18, n=102)
        + extra_floor
    )
    page = lxml.html.fromstring(
        f"<html><body>{COMMITTEE_PAGE}{FLOOR_PAGE.format(rows=floor)}</body></html>"
    )
    scraper = COBillScraper.__new__(COBillScraper)
    scraper.get = lambda url, **kw: types.SimpleNamespace(content=VOTES_PAGE.encode())
    scraper.info = lambda *a, **k: None
    bill = Bill("SB 1", "2026A", "A bill", chamber="upper")
    return list(scraper.scrape_votes(bill, page, "upper"))


def test_every_roll_call_gets_its_own_page_address_as_dedupe_key():
    votes = scrape()
    assert [v.dedupe_key for v in votes] == [
        "https://leg.colorado.gov/committee_meeting_hearing_items/1/votes/11#Adopt amendment L.004",
        "https://leg.colorado.gov/committee_meeting_hearing_items/1/votes/12#Adopt amendment L.004",
        "https://leg.colorado.gov/bill_votes/101",
        "https://leg.colorado.gov/bill_votes/102",
    ]


def test_same_chamber_day_and_wording_still_means_two_different_keys():
    votes = scrape()
    floor = [v for v in votes if v.motion_text == "COW * (S.001)"]
    assert len(floor) == 2
    assert (floor[0].organization, floor[0].start_date, floor[0].motion_text) == (
        floor[1].organization,
        floor[1].start_date,
        floor[1].motion_text,
    )
    assert floor[0].dedupe_key != floor[1].dedupe_key
    assert len({v.dedupe_key for v in votes}) == len(votes)
    for v in votes:
        v.validate()


def test_a_roll_call_listed_twice_on_one_bill_is_yielded_once():
    votes = scrape(extra_floor=FLOOR_ROW.format(yes=10, no=20, n=101))
    keys = [v.dedupe_key for v in votes]
    assert len(keys) == len(set(keys)) == 4
    assert keys.count("https://leg.colorado.gov/bill_votes/101") == 1
