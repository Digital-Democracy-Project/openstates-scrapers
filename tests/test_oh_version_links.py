"""OPEN-1836: an Ohio bill version without a "download_html" (HB 553, 2026-12-28) must not end the run.

The 12-28 nightly died with KeyError 'download_html' at scrapers/oh/bills.py after HB 553 (about a fifth of the way
through the usual run), so nothing was loaded. Now the missing link is skipped with a warning and everything else
about the version and the bill is kept.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from oh.bills import OHBillScraper  # noqa: E402


def _scraper():
    scraper = OHBillScraper.__new__(OHBillScraper)
    scraper.short_base_url = "https://example.test"
    scraper.logger = types.SimpleNamespace(
        warning=lambda msg: scraper.logged.append(msg)
    )
    scraper.logged = []
    return scraper


def _bill():
    from openstates.scrape import Bill

    return Bill("HB 553", "136", "A title", chamber="lower")


def _links(bill):
    return [
        (v["note"], link["url"], link["media_type"])
        for v in bill.versions
        for link in v["links"]
    ]


def test_a_version_with_both_links_gets_both():
    scraper, bill = _scraper(), _bill()
    scraper.add_version_links(
        bill,
        {"version": "As Introduced", "download": "/a.pdf", "download_html": "/a.html"},
    )
    assert _links(bill) == [
        ("As Introduced", "https://example.test/a.pdf", "application/pdf"),
        ("As Introduced", "https://example.test/a.html", "text/html"),
    ]
    assert scraper.logged == []


def test_a_version_without_download_html_keeps_the_pdf_and_logs_the_gap():
    # HB 553's shape: the key is absent
    scraper, bill = _scraper(), _bill()
    scraper.add_version_links(bill, {"version": "As Introduced", "download": "/a.pdf"})
    assert _links(bill) == [
        ("As Introduced", "https://example.test/a.pdf", "application/pdf")
    ]
    assert len(scraper.logged) == 1
    assert "HB 553" in scraper.logged[0] and "download_html" in scraper.logged[0]


def test_a_null_or_empty_link_is_skipped_the_same_way():
    scraper, bill = _scraper(), _bill()
    scraper.add_version_links(
        bill, {"version": "As Passed", "download": "/b.pdf", "download_html": None}
    )
    scraper.add_version_links(
        bill, {"version": "As Enrolled", "download": "", "download_html": "/c.html"}
    )
    assert _links(bill) == [
        ("As Passed", "https://example.test/b.pdf", "application/pdf"),
        ("As Enrolled", "https://example.test/c.html", "text/html"),
    ]
    assert len(scraper.logged) == 2
