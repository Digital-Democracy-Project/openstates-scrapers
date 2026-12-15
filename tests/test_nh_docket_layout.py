"""OPEN-1734: New Hampshire's carry-over fallback reads the docket page's links from the live layout.

232 of 1,387 bills of 2026 (carried over from 2024/2025, so absent from LsrsOnly.txt) took the docket-page
fallback and got no version at all: it read `//table[@id='Table1']`, but gc.nh.gov's live page has
`<table class="docket-table">` with no id.

Fixtures: live_*.html are real bill_docket.aspx pages of four of the 232 (SB 134 lsr 1122, HB 54 lsr 0010,
HB 561 lsr 0001, HB 1592 lsr 2925), read from gc.nh.gov on 2026-12-15. legacy_layout_HB54_lsr0010.html is
the HB 54 page with its table changed back to the old `id="Table1"` (no real legacy page is served any
more). scraper.get serves them; no request is made.
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nh import NewHampshire  # noqa: E402
from nh.bills import NHBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "nh_open1734")
BASE = "https://gc.nh.gov/bill_status/legacy/bs2016/billText.aspx"


def versions(fixture, lsr="0010", bill_id="HB 54"):
    with open(os.path.join(FIXTURES, fixture), "rb") as f:
        content = f.read()
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    scraper.get = lambda url, **kw: mock.Mock(content=content)
    bill = Bill(
        identifier=bill_id,
        legislative_session="2026",
        title="t",
        chamber="lower",
    )
    scraper.scrape_versions_from_docket(bill, lsr, "2026")
    return [
        (v["note"], lk["url"], lk["media_type"])
        for v in bill.versions
        for lk in v["links"]
    ]


def test_live_layout_sb134_finds_its_five_distinct_links():
    got = versions("live_SB134_lsr1122.html", "1122", "SB 134")
    urls = [u for _, u, _ in got]
    # read independently from the saved page: 10 links, 5 distinct hrefs; html ones also get a pdf twin
    assert urls == [
        f"{BASE}?sy=2026&v=SI&id=11222026&txtFormat=html",
        f"{BASE}?sy=2026&v=SI&id=11222026&txtFormat=pdf",
        f"{BASE}?sy=2026&txtFormat=amend&id=2025-0401s",
        f"{BASE}?sy=2026&txtFormat=html&v=SA&id=11222026",
        f"{BASE}?sy=2026&txtFormat=pdf&v=SA&id=11222026",
        f"{BASE}?sy=2026&txtFormat=html&v=HA&id=11222026",
        f"{BASE}?sy=2026&txtFormat=pdf&v=HA&id=11222026",
        f"{BASE}?sy=2026&txtFormat=amend&id=2025-3093h",
    ]
    assert got[0][0] == "Introduced"


def test_live_layout_other_sampled_bills_find_their_text():
    hb54 = versions("live_HB54_lsr0010.html")
    assert [n for n, _, t in hb54 if t == "text/html"] == [
        "Introduced",
        "Ought to Pass",
    ]
    hb561 = versions("live_HB561_lsr0001.html", "0001", "HB 561")
    assert [n for n, _, t in hb561 if t == "text/html"] == ["Introduced"]
    hb1592 = versions("live_HB1592_lsr2925.html", "2925", "HB 1592")
    assert [n for n, _, t in hb1592 if t == "text/html"] == ["Introduced"]


def test_legacy_layout_still_reads_the_same_links():
    assert versions("legacy_layout_HB54_lsr0010.html") == versions(
        "live_HB54_lsr0010.html"
    )
    assert len(versions("legacy_layout_HB54_lsr0010.html")) == 4


def test_a_page_with_neither_table_gives_no_versions():
    with open(os.path.join(FIXTURES, "live_HB54_lsr0010.html"), "rb") as f:
        page = f.read().replace(b"docket-table", b"something-else")
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    scraper.get = lambda url, **kw: mock.Mock(content=page)
    bill = Bill(
        identifier="HB 54", legislative_session="2026", title="t", chamber="lower"
    )
    scraper.scrape_versions_from_docket(bill, "0010", "2026")
    assert bill.versions == []
