"""OPEN-1030: a txtFormat=amend link is labelled text/html, not application/pdf.

gc.nh.gov answers `billText.aspx?...&txtFormat=amend&id=...` with an HTML page that says "A PDF is not on file for
this bill - the text is shown below instead". amend_page_HB104_2025-3007h.html is that real page (HB 104, read from
gc.nh.gov on 2026-12-19, 3,318 bytes). The docket fixtures are the real pages of test_nh_docket_layout.py.
No request is made.
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))
from nh import NewHampshire  # noqa: E402
from nh.bills import NHBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from test_nh_docket_layout import FIXTURES, versions  # noqa: E402


def test_the_real_amend_page_is_html_not_a_pdf():
    with open(os.path.join(FIXTURES, "amend_page_HB104_2025-3007h.html"), "rb") as f:
        page = f.read()
    assert not page.startswith(b"%PDF")
    assert b"A PDF is not on file for this bill" in page


def test_amend_links_are_html():
    got = versions("live_SB134_lsr1122.html", "1122", "SB 134")
    amend = [(n, u, t) for n, u, t in got if "txtFormat=amend" in u]
    assert [u.split("id=")[-1] for _, u, _ in amend] == ["2025-0401s", "2025-3093h"]
    assert all(n.startswith("Amendment: ") for n, _, _ in amend)
    assert [t for _, _, t in amend] == ["text/html", "text/html"]


def test_html_and_pdf_links_of_other_versions_are_unchanged():
    got = versions("live_SB134_lsr1122.html", "1122", "SB 134")
    other = [t for _, u, t in got if "txtFormat=amend" not in u]
    assert other == ["text/html", "application/pdf"] * 3


def test_a_version_without_an_amend_link_is_unchanged():
    got = versions("live_HB561_lsr0001.html", "0001", "HB 561")
    assert [t for _, _, t in got] == ["text/html", "application/pdf"]


def test_house_passed_pair_is_unchanged():
    # a minimal docket page (shape of the real ones) with a House Passed link: html plus its pdf twin
    page = (
        b'<html><body><table class="docket-table"><tr><td>'
        b'<a href="billText.aspx?sy=2026&id=1&v=HP">House Passed</a>'
        b"</td></tr></table></body></html>"
    )
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    scraper.get = lambda url, **kw: mock.Mock(content=page)
    bill = Bill(
        identifier="HB 1", legislative_session="2026", title="t", chamber="lower"
    )
    scraper.scrape_versions_from_docket(bill, "0001", "2026")
    got = [lk["media_type"] for v in bill.versions for lk in v["links"]]
    assert got == ["text/html", "application/pdf"]
