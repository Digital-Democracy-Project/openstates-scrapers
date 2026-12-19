"""OPEN-1750: a Michigan Substitute version never takes a committee web page as its text link.

The inputs are CONSTRUCTED minimal History markup shaped like the stored evidence (no saved bill page exists on
disk): HB 4101's rows (Mac replica, 2026-12-19) are "reported with recommendation for referral to Committee on
Rules with substitute (H-1)" (stored as the committee page /Committees/CBR?committeeID=1980) and the later rows
whose stored links are GetObject PDFs (H-1 - 2, H-1 - 3)."""

import os
import sys
import types

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mi.bills import MIBillScraper, substitute_document_href  # noqa: E402

COMMITTEE = "/Committees/CBR?committeeID=1980"
PDF_1 = "/Home/GetObject?objectName=2025-HCVBH-4101-0N297.pdf"
PDF_2 = "/Home/GetObject?objectName=2025-HCVBH-4101-0O3310.pdf"


def _row(day, action_html):
    return f"<tr><td>{day}</td><td>HJ 30</td><td>{action_html}</td></tr>"


def _page(*rows):
    return lxml.html.fromstring(
        "<div id='History'><table><tbody>" + "".join(rows) + "</tbody></table></div>"
    )


class _Bill:
    def __init__(self):
        self.versions = []

    def add_action(self, *a, **k):
        pass

    def add_citation(self, *a, **k):
        pass

    def add_version_link(self, name, url, **k):
        self.versions.append((name, url))


def _versions(page):
    stub = types.SimpleNamespace(
        info=lambda *a, **k: None,
        logger=types.SimpleNamespace(warning=lambda *a, **k: None),
    )
    bill = _Bill()
    MIBillScraper.scrape_actions(stub, bill, page)
    return bill.versions


REFERRAL = _row(
    "04/30/2025",
    f"reported with recommendation for referral to <a href='{COMMITTEE}'>Committee on Rules</a> "
    "with substitute (H-1)",
)
REPORTED = _row(
    "05/15/2025",
    f"<a href='{PDF_1}'>reported with recommendation with substitute (H-1)</a>",
)
ADOPTED = _row("05/21/2025", f"<a href='{PDF_2}'>substitute (H-1) adopted</a>")


def test_committee_link_is_not_a_document():
    assert substitute_document_href([COMMITTEE]) is None
    assert substitute_document_href(["https://legislature.mi.gov" + COMMITTEE]) is None


def test_other_committee_page_shapes_are_not_documents():
    # the site's other committee paths (reachability note 2026-08-24: /Committees/CBRs, /Committees/Meetings)
    for href in ("/Committees/CBRs", "/Committees/Meetings?committeeID=5", "/committees/Rules"):
        assert substitute_document_href([href]) is None


def test_committee_first_then_document_takes_the_document():
    assert substitute_document_href([COMMITTEE, PDF_1]) == PDF_1


def test_normal_row_link_unchanged():
    assert substitute_document_href([PDF_1]) == PDF_1
    assert substitute_document_href([PDF_1, PDF_2]) == PDF_1


def test_committee_only_row_stores_nothing_and_keeps_later_names():
    got = _versions(_page(REFERRAL, REPORTED, ADOPTED))
    assert all("/Committees/" not in url for _, url in got)
    # the skipped row still used the first number: stored names "- 2", "- 3" stay
    assert got == [("Substitute (H-1) - 2", PDF_1), ("Substitute (H-1) - 3", PDF_2)]


def test_row_with_committee_and_document_links_takes_the_document():
    row = _row(
        "04/30/2025",
        f"<a href='{COMMITTEE}'>Committee on Rules</a> with substitute (H-1) <a href='{PDF_1}'>text</a>",
    )
    assert _versions(_page(row)) == [("Substitute (H-1)", PDF_1)]


def test_normal_substitute_rows_same_as_before():
    assert _versions(_page(REPORTED, ADOPTED)) == [
        ("Substitute (H-1)", PDF_1),
        ("Substitute (H-1) - 2", PDF_2),
    ]
