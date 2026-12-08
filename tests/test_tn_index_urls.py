"""OPEN-1026: the first Tennessee 115th scrape (run tn-dc32738c2b60) got a 403 on its very
first request, GET http://wapp.capitol.tn.gov/apps/indexes/BillsByIndex/?year=115. The
regular-session index URL was plain http (the special-session one was already https); from
a dev machine the http URL gave 403 and the https URL 200. These tests pin the scheme of
both index URLs, and that the links read from the index page (made absolute against it)
stay on https. Saved pages only: nothing here touches the network.
"""
import logging
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from tn.bills import TNBillScraper  # noqa: E402

# A relative link, as the real index page carries: made absolute against the index URL.
REGULAR_INDEX = (
    "<html><body><table><tr>"
    '<td class="webindex"><a href="BillIndex.aspx?startNum=HB0001&amp;endNum=HB0100&amp;ga=115">'
    "HB 1</a></td></tr></table></body></html>"
)
SPECIAL_INDEX = "<html><body></body></html>"


class FakeResponse:
    def __init__(self, text):
        self.text = text
        self.content = text.encode()


def requested_urls(monkeypatch, session, classification, index_html):
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")
    scraper.jurisdiction = SimpleNamespace(
        sessions_by_id={session: {"classification": classification}}
    )
    urls = []

    def fake_get(url):
        urls.append(url)
        # The first call is the index page; anything after it is a bill listing page.
        return FakeResponse(index_html if len(urls) == 1 else "<html></html>")

    monkeypatch.setattr(scraper, "get", fake_get, raising=False)
    list(scraper.scrape(session=session, chamber="lower"))
    return urls


def test_regular_session_index_is_https(monkeypatch):
    urls = requested_urls(monkeypatch, "115", "primary", REGULAR_INDEX)
    assert urls[0] == "https://wapp.capitol.tn.gov/apps/indexes/BillsByIndex/?year=115"


def test_regular_session_listing_links_stay_https(monkeypatch):
    urls = requested_urls(monkeypatch, "115", "primary", REGULAR_INDEX)
    assert len(urls) == 2
    assert urls[1].startswith("https://wapp.capitol.tn.gov/apps/indexes/BillsByIndex/")


def test_special_session_index_is_https(monkeypatch):
    urls = requested_urls(monkeypatch, "114S1", "special", SPECIAL_INDEX)
    assert urls == [
        "https://wapp.capitol.tn.gov/apps/Indexes/SpecialSessionBillIndex?ga=114&specsessNum=1"
    ]
