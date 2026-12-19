"""
OPEN-1753: a Minnesota Senate resolution whose text page has no version table gets that page as its one version.
Fakes only: no request is made. The page shapes are the real ones (SR 1, 2025: the senate page has the text in
`div.xtend` and no `div#versions`).
Run directly: `python3 -m pytest scrapers/mn/tests/test_resolution_version_fallback.py`
"""
import tempfile
from types import SimpleNamespace

import lxml.html
from openstates.scrape import Bill

from ..bills import MNBillScraper

BILL_PAGE = (
    "<div>Current bill text: <div>Current bill text <a href='https://www.revisor.mn.gov/bills/text.php?"
    "number=SR1&version=latest&session=ls94&session_year=2025&session_number=0'>latest</a></div></div>"
)
TEXT_PAGE = "<html><body><div class='xtend'><var>1.1</var>A Senate resolution</div></body></html>"
TABLE_PAGE = (
    "<html><body><div id='versions'><table><tbody><tr><td><a href='/bills/94/2025/0/SR/2/versions/0/'>"
    "Introduction</a><a>x</a></td><td>Posted on 01/16/2025</td></tr></tbody></table></div></body></html>"
)


def _scraper(text_page):
    scraper = MNBillScraper(
        {"name": "Minnesota"}, tempfile.mkdtemp(), strict_validation=False
    )
    scraper.get = lambda url, **kw: SimpleNamespace(content=text_page.encode())
    return scraper


def _bill(identifier):
    bill = Bill(identifier, legislative_session="94", chamber="upper", title="t")
    bill.add_action("Introduction", "2025-01-14", chamber="upper")
    return bill


def _doc():
    return lxml.html.fromstring(
        BILL_PAGE.replace("Current bill text: <div>", "<div>", 1)
    )


def test_resolution_page_without_a_version_table_becomes_its_one_version():
    bill = _scraper(TEXT_PAGE).extract_versions(_bill("SR 1"), _doc())
    assert len(bill.versions) == 1
    version = bill.versions[0]
    assert version["note"] == "Introduction" and version["date"] == "2025-01-14"
    assert version["links"][0]["media_type"] == "text/html"
    assert version["links"][0]["url"].startswith(
        "https://www.senate.mn/resolutions/display_resolution.html?"
    )


def test_bill_that_is_not_a_resolution_still_gets_no_invented_version():
    bill = _scraper(TEXT_PAGE).extract_versions(_bill("SF 1"), _doc())
    assert bill.versions == []


def test_a_page_with_a_version_table_keeps_its_rows_and_adds_nothing():
    bill = _scraper(TABLE_PAGE).extract_versions(_bill("SR 2"), _doc())
    assert [v["note"] for v in bill.versions] == ["Introduction"]
    assert str(bill.versions[0]["date"]) == "2025-01-16"


def test_resolution_page_that_has_no_text_container_does_not_become_a_version():
    # an error page or a changed layout must not be stored as a document
    bill = _scraper(
        "<html><body><p>Service unavailable</p></body></html>"
    ).extract_versions(_bill("SR 1"), _doc())
    assert bill.versions == []
