"""OPEN-1571: Colorado's bill page lists the history newest first; the scraper stores it oldest first.

The page is built here with the selectors scrape_actions reads (div#bill-histories tbody tr, td 1 date, td 2 chamber,
td 3 text), around the rows of a real page (HB26-1079, read 2026-12-11): newest first, three actions on 05/19 in
page order (Sent to the Governor, Signed by the President, Signed by the Speaker), and one row dated 04/06 listed
out of date sequence.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

from co.bills import COBillScraper  # noqa: E402

PAGE_ROWS = [  # newest first, as the page lists them
    ("05/26/2026", "Governor", "Governor Signed"),
    (
        "04/06/2026",
        "Senate",
        "Senate Second Reading Laid Over to 04/02/2026 - No Amendments",
    ),
    ("05/19/2026", "Governor", "Sent to the Governor"),
    ("05/19/2026", "Senate", "Signed by the President of the Senate"),
    ("05/19/2026", "House", "Signed by the Speaker of the House"),
    ("04/07/2026", "Senate", "Senate Third Reading Passed - No Amendments"),
    ("04/06/2026", "Senate", "Senate Second Reading Passed - No Amendments"),
    ("02/02/2026", "House", "Introduced In House - Assigned to Transportation"),
]


def stored(rows):
    html = "<div id='bill-histories'><table><tbody>%s</tbody></table></div>" % "".join(
        "<tr><td><span>%s</span></td><td><span>%s</span></td><td><span>%s</span></td></tr>"
        % row
        for row in rows
    )
    scraper = COBillScraper.__new__(COBillScraper)
    bill = Bill("HB 1079", legislative_session="2026A", title="t")
    scraper.scrape_actions(bill, lxml.html.fromstring(html))
    return [(str(a["date"]), a["description"]) for a in bill.actions]


def test_actions_are_stored_oldest_first():
    dates = [d for d, _ in stored(PAGE_ROWS)]
    assert dates == sorted(dates)
    assert dates[0] == "2026-02-02" and dates[-1] == "2026-05-26"


def test_a_day_keeps_the_page_order_reversed():
    day = [t for d, t in stored(PAGE_ROWS) if d == "2026-05-19"]
    assert day == [
        "Signed by the Speaker of the House",
        "Signed by the President of the Senate",
        "Sent to the Governor",
    ]


def test_an_out_of_sequence_row_lands_by_its_date():
    got = stored(PAGE_ROWS)
    laid = [i for i, (_, t) in enumerate(got) if "Laid Over" in t][0]
    passed = [i for i, (_, t) in enumerate(got) if "Second Reading Passed" in t][0]
    # same day 04/06: the page lists Laid Over above Passed, so after the reverse Passed comes first
    assert passed < laid
    assert got[laid][0] == "2026-04-06"


def test_one_action_and_no_history():
    assert stored(PAGE_ROWS[:1]) == [("2026-05-26", "Governor Signed")]
    assert stored([]) == []
