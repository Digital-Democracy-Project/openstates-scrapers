"""OPEN-1109: SC bill-history chamber cell is read with surrounding spaces (" Senate ")."""
import os
import sys

import lxml.html
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from sc.bills import action_chamber  # noqa: E402


# The real cell texts: " Senate " from the prod probe report f65bd8d.
@pytest.mark.parametrize(
    "text,expected",
    [
        (" Senate ", "upper"),
        (" House ", "lower"),
        ("Senate", "upper"),
        ("House", "lower"),
        ("\xa0Senate\xa0", "upper"),
        ("\tHouse\n", "lower"),
        (None, "legislature"),
        ("", "legislature"),
        ("  ", "legislature"),
    ],
)
def test_known_cells(text, expected):
    warnings = []
    assert action_chamber(text, warnings.append) == expected
    assert warnings == []


def test_unknown_cell_warns_not_raises():
    warnings = []
    assert action_chamber(" Joint ", warnings.append) == "legislature"
    assert len(warnings) == 1 and "Joint" in warnings[0]


def test_unknown_cell_without_warn_callback():
    assert action_chamber("Other") == "legislature"


# Row shape of the real history table: three tds, chamber cell padded with spaces.
HISTORY = """<div><table>
<tr><td>1/14/26</td><td> Senate </td><td>Introduced and read first time</td></tr>
<tr><td>1/15/26</td><td> House </td><td>Referred to Committee</td></tr>
<tr><td>1/16/26</td><td></td><td>Scrubbed</td></tr>
</table></div>"""


def test_history_rows_parse_like_scraper():
    div = lxml.html.fromstring(HISTORY)
    got = []
    for row in div.xpath("table/tr"):
        _, chamber_td, _ = row.xpath("td")
        got.append(action_chamber(chamber_td.text))
    assert got == ["upper", "lower", "legislature"]


# End to end through SCBillScraper.scrape_details with a synthetic saved-shape page
# (no live request): the action chambers come out right with the padded cells.
BILL_PAGE = """<html><body>
<div style="margin:0 0 40px 0;"><span>General Bill</span>
Short title of the bill<br/>
Longer description of the bill<br/>
<a href="/member.php?code=1&chamber=S">Smith</a>
<a href="/prever/1_20260114.htm">As introduced</a>
<a href="/billsearch.php?view=full text">View full text</a>
<table>
<tr><td>1/14/26</td><td> Senate </td><td>Introduced and read first time (Senate Journal-page 5)</td></tr>
<tr><td>1/15/26</td><td> House </td><td>Referred to Committee</td></tr>
<tr><td>1/16/26</td><td></td><td>Scrubbed</td></tr>
</table></div></body></html>"""


def test_scrape_details_survives_padded_chamber_cells():
    from sc.bills import SCBillScraper
    from unittest import mock

    class R:
        def __init__(self, text):
            self.text = text

    scraper = SCBillScraper.__new__(SCBillScraper)
    scraper.get = lambda url, **kw: R(
        BILL_PAGE if "bill.php" in url else '<a href="/prever/x.htm">v</a>'
    )
    scraper.warning = mock.Mock()
    scraper._seen_vote_ids = set()
    bill = next(
        iter(
            scraper.scrape_details(
                "https://www.scstatehouse.gov/bill.php?x", "2025-2026", "upper", "S 1"
            )
        )
    )
    actions = bill.actions
    assert [a["description"] for a in actions] == [
        "Introduced and read first time",
        "Referred to Committee",
        "Scrubbed",
    ]
    assert [a["organization_id"] for a in actions] == [
        '~{"classification": "upper"}',
        '~{"classification": "lower"}',
        '~{"classification": "legislature"}',
    ]
