"""OPEN-1706: Colorado floor roll calls carry their roll-call page id as the order key the broker reads.

Colorado stores votes with a date only and empty extras, so the broker kept BOTH votes of a chamber's same-day pair
(HB 1312 House 05-04, HB 1360 and HB 1413 Senate 04-16, SB 166 Senate 04-28, SB 190 Senate 05-11, SB 121 Senate 04-17).
Ramon (12-14): the later vote replaces the earlier. The page ids below are the stored ones of those pairs (stored 2026A,
Mac replica). A committee row's address is another id series and gets no key.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
import pytest  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

from co.bills import ROLL_CALL_ID, COBillScraper  # noqa: E402

ROW = """<tr><td><span>{day}</span></td><td><span>x</span></td><td><span>{motion}</span></td>
<td><span class="bill-votes-count-yes">{yes}</span><span class="bill-votes-count-no">{no}</span>
<span class="bill-votes-count-others">0</span></td>
<td><span><a href="{url}">votes</a></span></td></tr>"""
COMMITTEE = """<div id="bill-activity-committees"><div class="gen-accordion">
<button><h4>05-11-2026 | House Judiciary (1)</h4></button><table><tbody>
<tr><td><span>Refer Senate Bill 26-190 to the Committee of the Whole.</span></td><td><span>passed</span></td>
<td><span><a href="https://leg.colorado.gov/committee_meeting_hearing_items/30984/votes/45626">votes</a></span></td></tr>
</tbody></table></div></div>"""
VOTES_PAGE = "<html><body><div class='standard-table'></div></body></html>"
BASE = "https://leg.colorado.gov/bill_votes/"

# (heading, motion, yes, no, page id): the stored pairs, lower id first as stored
PAIRS = {
    "HB 1312 House": ("House", "REPASS", [(46, 18, 29577), (47, 18, 29591)]),
    "HB 1360 Senate": ("Senate", "BILL", [(27, 8, 29196), (26, 9, 29225)]),
    "HB 1413 Senate": ("Senate", "BILL", [(34, 1, 29211), (35, 0, 29222)]),
    "SB 166 Senate": ("Senate", "BILL", [(22, 12, 29405), (21, 13, 29410)]),
    "SB 190 Senate": ("Senate", "BILL", [(24, 11, 29822), (23, 12, 29823)]),
    "SB 121 Senate": ("Senate", "REPASS", [(20, 15, 29241), (19, 16, 29242)]),
}


def scrape(heading, rows, committee=""):
    html = (
        f"<html><body>{committee}<button aria-controls='bill-votes-first-chamber'><h4>{heading} Votes</h4></button>"
        f"<div id='bill-votes-first-chamber'><table><tbody>{rows}</tbody></table></div></body></html>"
    )
    scraper = COBillScraper.__new__(COBillScraper)
    scraper.get = lambda url, **kw: types.SimpleNamespace(content=VOTES_PAGE.encode())
    scraper.info = lambda *a, **k: None
    bill = Bill("SB 1", "2026A", "A bill", chamber="upper")
    return list(
        scraper.scrape_votes(
            bill,
            lxml.html.fromstring(html),
            "upper" if heading == "Senate" else "lower",
        )
    )


@pytest.mark.parametrize("name", sorted(PAIRS))
def test_the_six_stored_pairs_are_ordered_by_page_id(name):
    heading, motion, pair = PAIRS[name]
    rows = "".join(
        ROW.format(day="05/04/2026", motion=motion, yes=y, no=n, url=f"{BASE}{i}")
        for y, n, i in pair
    )
    votes = scrape(heading, rows)
    key = "house-rollcall-num" if heading == "House" else "senate-rollcall-num"
    assert [v.extras for v in votes] == [{key: str(pair[0][2])}, {key: str(pair[1][2])}]
    # the broker takes the higher whole number as the later vote
    assert int(votes[0].extras[key]) < int(votes[1].extras[key])
    for v in votes:
        v.validate()


def test_a_single_floor_vote_has_the_key_too():
    votes = scrape(
        "House",
        ROW.format(day="05/04/2026", motion="BILL", yes=40, no=20, url=BASE + "7"),
    )
    assert votes[0].extras == {"house-rollcall-num": "7"}


def test_a_committee_row_gets_no_key_and_other_fields_are_unchanged():
    rows = ROW.format(
        day="05/11/2026", motion="BILL", yes=24, no=11, url=BASE + "29822"
    )
    votes = scrape("Senate", rows, committee=COMMITTEE)
    committee, floor = votes
    assert committee.extras == {}
    assert floor.extras == {"senate-rollcall-num": "29822"}
    assert (floor.motion_text, floor.result, floor.dedupe_key) == (
        "BILL",
        "pass",
        BASE + "29822",
    )
    assert floor.motion_classification == ["passage"]


@pytest.mark.parametrize(
    "url,number",
    [
        (BASE + "29577", "29577"),
        (BASE + "00123", "123"),
        (BASE + "29577#frag", "29577"),
        (BASE + "abc", None),
        ("https://leg.colorado.gov/bill_votes/", None),
        ("https://leg.colorado.gov/somewhere/else/55", None),
    ],
)
def test_the_roll_call_id_is_a_plain_whole_number_or_nothing(url, number):
    found = ROLL_CALL_ID.search(url)
    assert (str(int(found.group(1))) if found else None) == number


def test_an_address_without_an_id_gets_no_key():
    rows = ROW.format(
        day="05/04/2026",
        motion="BILL",
        yes=40,
        no=20,
        url="https://leg.colorado.gov/bill_votes/abc",
    )
    assert scrape("House", rows)[0].extras == {}
