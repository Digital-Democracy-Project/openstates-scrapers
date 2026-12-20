"""OPEN-1762 follow-up: a sponsor's member page with no <h1>, or that fails to load, must not stop Arkansas.

The first 2026S1 run (Part B) died with `IndexError: list index out of range` in scrape_chamber
(`page.xpath("//h1")[0]`): a co-sponsor's member page had no h1. Which page it was is NOT known (the
production log did not print the url), and no saved page without an h1 exists. So the "no h1" page here is
built HONESTLY: the real saved Eaves member page with its <h1> element removed. Everything else is real:
the HB 1001 and SB 1 bill pages and the Eaves and Dismang member pages were saved from the live site on
2026-12-20 (trimmed to the <main> element). Member pages of every other name are a stub with an h1.
"""
import os
import sys
import urllib.parse
from unittest import mock

import lxml.html
from openstates.scrape import Bill

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ar import Arkansas  # noqa: E402
from ar.bills import ARBillScraper  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "ar")


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return handle.read()


RANGE_PAGE = fixture("arkleg_search_by_range_2026S1_page.html")
HB1001 = fixture("arkleg_2026S1_bill_information_HB1001_cosponsors.html")
SB1 = fixture("arkleg_2026S1_bill_information_SB1.html")
EAVES = fixture("arkleg_member_Eaves_2026S1.html")
DISMANG = fixture("arkleg_member_Dismang_2026S1.html")


def without_h1(html):
    """The real page with its <h1> removed (the only honest stand-in for the unknown failing page)."""
    doc = lxml.html.fromstring(html)
    for h1 in doc.xpath("//h1"):
        h1.drop_tree()
    assert not doc.xpath("//h1")
    return lxml.html.tostring(doc, encoding="unicode")


EAVES_NO_H1 = without_h1(EAVES)
EAVES_URL = (
    "https://www.arkleg.state.ar.us/Legislators/Detail"
    "?member=Eaves&ddBienniumSession=2025%2F2026S1"
)
DISMANG_URL = (
    "https://www.arkleg.state.ar.us/Legislators/Detail"
    "?member=J.+Dismang&ddBienniumSession=2025%2F2026S1"
)


def make_scraper():
    scraper = ARBillScraper(Arkansas(), "/tmp/")
    scraper.slug = "2026S1"
    scraper.session_name = "2026 First Extraordinary Session"
    scraper.biennium = "2025"
    scraper.votes = []
    scraper.bills = {}
    scraper.history = {}
    scraper.sponsors_chamber_cache = (
        {}
    )  # the class attribute is shared between instances
    return scraper


class Site:
    """scraper.get(url) over the saved pages. `overrides` maps a member name to a page or an exception."""

    def __init__(self, overrides=None):
        self.overrides = overrides or {}
        self.urls = []

    def member_name(self, url):
        return urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["member"][0]

    def get(self, url, *args, **kwargs):
        self.urls.append(url)
        if "SearchByRange" in url:
            return mock.Mock(text=RANGE_PAGE)
        if "measureno=HB1001" in url:
            return mock.Mock(text=HB1001)
        if "measureno=SB1" in url:
            return mock.Mock(text=SB1)
        if (
            "/Bills/Votes" in url
        ):  # no vote page was saved: a "not yet official" page yields no vote
            return mock.Mock(text="This vote is not yet official")
        name = self.member_name(url)
        if name in self.overrides:
            page = self.overrides[name]
            if isinstance(page, Exception):
                raise page
            return mock.Mock(text=page)
        if name == "Eaves":
            return mock.Mock(text=EAVES)
        if name == "J. Dismang":
            return mock.Mock(text=DISMANG)
        return mock.Mock(
            text=f"<html><body><h1>Representative {name} (R)</h1></body></html>"
        )

    def asked(self, url):
        return self.urls.count(url)


def scraper_on(site):
    scraper = make_scraper()
    scraper.get = site.get
    return scraper


def chamber_of(bill, name):
    found = [s for s in bill.as_dict()["sponsorships"] if s["name"] == name]
    assert len(found) == 1, name
    return found[0]["person_id"]


def test_the_fixture_without_h1_really_has_none_and_the_real_pages_have_one():
    assert lxml.html.fromstring(EAVES).xpath("//h1")[0].text_content().strip() == (
        "Representative Les D. Eaves (R)"
    )
    assert lxml.html.fromstring(DISMANG).xpath("//h1")[0].text_content().strip() == (
        "Senator Jonathan Dismang (R)"
    )
    assert lxml.html.fromstring(EAVES_NO_H1).xpath("//h1") == []


def test_normal_member_pages_still_give_lower_and_upper():
    scraper = scraper_on(Site())
    assert scraper.scrape_chamber(EAVES_URL, "HB 1001") == "lower"
    assert scraper.scrape_chamber(DISMANG_URL, "HB 1001") == "upper"


def test_member_page_without_h1_gives_empty_chamber_and_warns_with_bill_and_link():
    scraper = scraper_on(Site({"Eaves": EAVES_NO_H1}))
    with mock.patch.object(scraper, "warning") as warning:
        assert scraper.scrape_chamber(EAVES_URL, "HB 1001") == ""
    warning.assert_called_once()
    message = warning.call_args[0][0]
    assert "HB 1001" in message and EAVES_URL in message and "no h1" in message


def test_member_page_that_raises_http_error_is_tolerated_the_same_way():
    scraper = scraper_on(Site({"Eaves": RuntimeError("500 Server Error")}))
    with mock.patch.object(scraper, "warning") as warning:
        assert scraper.scrape_chamber(EAVES_URL, "HB 1001") == ""
    warning.assert_called_once()
    message = warning.call_args[0][0]
    assert (
        "HB 1001" in message and EAVES_URL in message and "500 Server Error" in message
    )


def test_the_empty_result_is_cached_so_the_page_is_asked_once():
    for bad in (EAVES_NO_H1, RuntimeError("500 Server Error")):
        site = Site({"Eaves": bad})
        scraper = scraper_on(site)
        assert scraper.scrape_chamber(EAVES_URL, "HB 1001") == ""
        assert scraper.scrape_chamber(EAVES_URL, "SB 1") == ""
        assert site.asked(EAVES_URL) == 1


def test_a_good_result_is_cached_too():
    site = Site()
    scraper = scraper_on(site)
    assert scraper.scrape_chamber(EAVES_URL, "HB 1001") == "lower"
    assert scraper.scrape_chamber(EAVES_URL, "HB 1001") == "lower"
    assert site.asked(EAVES_URL) == 1


def test_bill_page_with_a_cosponsor_page_lacking_h1_still_yields_every_sponsor():
    for bad in (EAVES_NO_H1, RuntimeError("503 Service Unavailable")):
        scraper = scraper_on(Site({"Eaves": bad}))
        bill = Bill(
            "HB 1001",
            legislative_session="2026S1",
            chamber="lower",
            title="x",
            classification="bill",
        )
        with mock.patch.object(scraper, "warning") as warning:
            list(scraper.scrape_bill_page(bill, html=HB1001))
        sponsorships = bill.as_dict()["sponsorships"]
        assert len(sponsorships) == 75  # 2 primary + 73 co-sponsors on the real page
        assert chamber_of(bill, "Eaves") == '~{"chamber": "", "name": "Eaves"}'
        assert '"chamber": "upper"' in chamber_of(bill, "J. Dismang")
        assert any(
            "HB 1001" in c[0][0] and EAVES_URL in c[0][0]
            for c in warning.call_args_list
        )


def test_range_scrape_of_both_real_bills_survives_a_bad_member_page_and_keeps_everything():
    site = Site({"Eaves": EAVES_NO_H1, "Evans": RuntimeError("500 Server Error")})
    scraper = scraper_on(site)
    with mock.patch.object(scraper, "warning") as warning:
        for chamber in ("lower", "upper"):
            scraper.scrape_bills_by_range(chamber, "2026S1")
    assert sorted(scraper.bills) == ["HB 1001", "SB 1"]
    hb, sb = scraper.bills["HB 1001"].as_dict(), scraper.bills["SB 1"].as_dict()
    assert len(hb["sponsorships"]) == 75 and len(sb["sponsorships"]) == 30
    assert len(hb["actions"]) == 13 and len(sb["actions"]) == 15
    assert [v["note"] for v in hb["versions"]] == ["Introduced", "Act 1"]
    assert [v["note"] for v in sb["versions"]] == ["Introduced", "Act 2"]
    messages = [c[0][0] for c in warning.call_args_list]
    assert any("HB 1001" in m and "no h1" in m for m in messages)
    assert any("SB 1" in m or "HB 1001" in m for m in messages if "Evans" in m)
    # Eaves' page is asked once for the whole run although both bills list him
    assert site.asked(EAVES_URL) == 1
