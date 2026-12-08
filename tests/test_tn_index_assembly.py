"""OPEN-1392: Tennessee's BillsByIndex/?year=114 now answers with the 115th General Assembly's
index (header "115th General Assembly", every range link ga=115). scrape_bill stores each bill
under the session it was asked for, so the 114 scrape would have stored 115th bills as session
114. The regular-session scrape must raise when the index's assembly is not the session's, and
write no bill. The fixture is the real saved year=114 answer (public page, 2026-12-08 probe).
Saved pages only: nothing here touches the network.
"""
import logging
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from tn.bills import TNBillScraper  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(__file__),
    "fixtures",
    "tn_open1392",
    "BillsByIndex-year-114-serves-ga115.html",
)


class FakeResponse:
    def __init__(self, text):
        self.text = text
        self.content = text.encode()


def run_scrape(monkeypatch, session, index_html, classification="primary"):
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")
    scraper.jurisdiction = SimpleNamespace(
        sessions_by_id={session: {"classification": classification}}
    )
    urls = []

    def fake_get(url):
        urls.append(url)
        return FakeResponse(index_html if len(urls) == 1 else "<html></html>")

    monkeypatch.setattr(scraper, "get", fake_get, raising=False)
    bills = list(scraper.scrape(session=session))
    return bills, urls


def index_with(ga, header=True):
    head = f"<h2>{ga}th General Assembly</h2>" if header else ""
    return (
        f"<html><body>{head}<table><tr>"
        f'<td class="webindex"><a href="https://wapp.capitol.tn.gov/apps/Indexes/BillIndex?startNum=HB0001&amp;endNum=HB0032&amp;ga={ga}">HB</a></td>'
        f'<td class="webindex"><a href="https://wapp.capitol.tn.gov/apps/Indexes/BillIndex?startNum=SB0001&amp;endNum=SB0011&amp;ga={ga}">SB</a></td>'
        "</tr></table></body></html>"
    )


def test_saved_year_114_page_for_session_114_raises(monkeypatch):
    html = open(FIXTURE, encoding="utf-8", errors="replace").read()
    with pytest.raises(Exception) as exc:
        run_scrape(monkeypatch, "114", html)
    assert "session 114" in str(exc.value) and "Assembly 115" in str(exc.value)


def test_mismatch_requests_only_the_index(monkeypatch):
    urls = []
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")
    scraper.jurisdiction = SimpleNamespace(
        sessions_by_id={"114": {"classification": "primary"}}
    )

    def fake_get(url):
        urls.append(url)
        return FakeResponse(index_with(115))

    monkeypatch.setattr(scraper, "get", fake_get, raising=False)
    with pytest.raises(Exception):
        list(scraper.scrape(session="114"))
    assert len(urls) == 1


def test_matching_assembly_114_is_accepted(monkeypatch):
    bills, urls = run_scrape(monkeypatch, "114", index_with(114))
    assert bills == []
    # index page, then both range links
    assert len(urls) == 3
    assert {u.split("?")[1] for u in urls[1:]} == {
        "startNum=HB0001&endNum=HB0032&ga=114",
        "startNum=SB0001&endNum=SB0011&ga=114",
    }


def test_session_115_with_ga_115_is_accepted(monkeypatch):
    _, urls = run_scrape(monkeypatch, "115", index_with(115))
    assert len(urls) == 3


def test_header_is_the_fallback_when_links_carry_no_ga(monkeypatch):
    html = index_with(115).replace("&amp;ga=115", "")
    with pytest.raises(Exception):
        run_scrape(monkeypatch, "114", html)
    _, urls = run_scrape(monkeypatch, "115", html)
    assert len(urls) == 3


def test_page_with_no_assembly_at_all_raises(monkeypatch):
    html = index_with(114, header=False).replace("&amp;ga=114", "")
    with pytest.raises(Exception) as exc:
        run_scrape(monkeypatch, "114", html)
    assert "not found" in str(exc.value)


def test_mixed_assemblies_raise(monkeypatch):
    html = index_with(114).replace("SB0011&amp;ga=114", "SB0011&amp;ga=115")
    with pytest.raises(Exception):
        run_scrape(monkeypatch, "114", html)


def test_special_session_does_not_read_the_index_assembly(monkeypatch):
    bills, urls = run_scrape(monkeypatch, "114S1", "<html></html>", "special")
    assert bills == []
    assert "specsessNum=1" in urls[0]
