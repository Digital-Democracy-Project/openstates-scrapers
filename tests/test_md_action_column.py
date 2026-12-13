"""OPEN-1654 (upstream openstates-scrapers #6144): Maryland's bill-page history table moved the action text from the
4th column to the 3rd. The scraper reads the column the "Action" header names, so both layouts work.

The pages here are HAND-BUILT from the real saved 2026RS table in tests/fixtures/md_open813 (old layout, 5 columns)
and from upstream's #6144 description (new layout: the "Legislative Date" column is gone, so the action is the 3rd
cell). No saved real page of the new layout exists in the repo; the live layout was not checked.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

from md.bills import MDBillScraper  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "md_open813", "hb0998_2026RS.html"
)

NEW_LAYOUT = """<table id="detailsHistory"><thead><tr><th>Chamber</th><th>Calendar Date</th><th>Action</th>
<th>Proceedings</th></tr></thead><tbody>
<tr><td>House</td><td>2/06/2026</td><td>First Reading Government, Labor, and Elections</td><td>

</td></tr>
<tr><td></td><td></td><td> <a href="/2026RS/bills/hb/hb0998f.pdf">Text - First - A title</a></td><td>

</td></tr>
<tr><td>House</td><td>2/13/2026</td><td>Hearing 2/23 at 1:00 p.m.</td><td><a href="/media">1 <span>Click</span></a></td></tr>
<tr><td>House</td><td>2/14/2026</td><td>   </td><td></td></tr>
<tr><td>House</td><td></td><td>   </td><td></td></tr>
<tr><td>House</td><td>not a date</td><td></td><td></td></tr>
<tr><td> </td><td>2/15/2026</td><td>Row with no chamber</td><td></td></tr>
</tbody></table>"""


def run(html):
    bill = Bill("HB 998", "2026RS", "A bill", chamber="lower")
    MDBillScraper.scrape_bill_actions(
        None, bill, lxml.html.fromstring(f"<html><body>{html}</body></html>")
    )
    return bill


def test_the_new_layout_reads_the_action_from_the_third_column():
    bill = run(NEW_LAYOUT)
    assert [(a["date"], a["description"]) for a in bill.actions] == [
        ("2026-02-06", "First Reading Government, Labor, and Elections"),
        ("2026-02-13", "Hearing 2/23 at 1:00 p.m."),
    ]
    assert bill.actions[0]["classification"] == ["referral-committee"]


def test_the_new_layout_still_collects_the_bill_text_link():
    bill = run(NEW_LAYOUT)
    assert [v["links"][0]["url"] for v in bill.versions] == [
        "/2026RS/bills/hb/hb0998f.pdf"
    ]


def test_blank_action_rows_and_rows_without_a_chamber_are_skipped():
    descriptions = [a["description"] for a in run(NEW_LAYOUT).actions]
    assert "" not in descriptions
    assert "Row with no chamber" not in descriptions


def test_the_real_saved_old_layout_page_still_reads_from_the_fourth_column():
    doc = lxml.html.fromstring(open(FIXTURE, encoding="utf8").read())
    bill = Bill("HB 998", "2026RS", "A bill", chamber="lower")
    MDBillScraper.scrape_bill_actions(None, bill, doc)
    texts = [a["description"] for a in bill.actions]
    assert "First Reading Government, Labor, and Elections" in texts
    assert "Favorable Report by Government, Labor, and Elections" in texts
    assert all(t for t in texts)
    assert len(bill.versions) >= 1


def test_without_a_readable_header_the_fourth_cell_wins_else_the_third():
    old = (
        '<table id="detailsHistory"><tbody><tr><td>House</td><td>2/06/2026</td><td>2/06/2026</td>'
        "<td>Pre-filed</td><td></td></tr></tbody></table>"
    )
    new = (
        '<table id="detailsHistory"><tbody><tr><td>House</td><td>2/06/2026</td><td>Pre-filed</td>'
        "<td></td></tr></tbody></table>"
    )
    assert [a["description"] for a in run(old).actions] == ["Pre-filed"]
    assert [a["description"] for a in run(new).actions] == ["Pre-filed"]
