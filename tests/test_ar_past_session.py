"""OPEN-1762: Arkansas bills of a session LegislativeMeasures.txt no longer lists (2026S1).

The scraper read its bill list only from LegislativeMeasures.txt, which carries the current session
alone: 2026S1 (HB 1001 and the rest) was never imported once 2027R pre-filing began. For a session
that has no row in that file the bills now come from the legislature's own "Search by range" page
(which names the measures) and each measure's BillInformation page (title, actions, sponsors,
versions, votes). These tests run the real scrape_bill() / scrape_bills_by_range() on saved pages:
the HB 1001 page of 2026S1 and the Search by range page (its 2027R listing: the page structure is
the same for every session; the 2026S1 listing itself had not been read when this was written).
"""
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ar import Arkansas  # noqa: E402
from ar import bills as ar_bills  # noqa: E402
from ar.bills import ARBillScraper  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "ar")


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return handle.read()


# The real Search by range page of 2026S1 (read 2026-12-19: exactly two measures) and, as a larger stand-in
# for the generic behaviours (a failing page, a cap, a chamber pass), the same page of the 2027 regular
# session (54 measures: the page structure is the same for every session).
RANGE_PAGE_2026S1 = fixture("arkleg_search_by_range_2026S1_page.html")
RANGE_PAGE_2027R = fixture("arkleg_search_by_range_2027R_page.html")
HB1001_PAGE = fixture("arkleg_2026S1_bill_information_HB1001.html")

# LegislativeMeasures.txt today: only 2027R rows, so no row matches 2026S1.
CURRENT_ONLY = "H|B|1004|An act to test|x|2027R\nS|B|1|A senate act|x|2027R"
CURRENT_SESSION_ROWS = "H|B|1004|An act to test|x|2027R\nH|B|1005|Another act|x|2027R"


def make_scraper(slug="2026S1", name="2026 First Extraordinary Session"):
    scraper = ARBillScraper(Arkansas(), "/tmp/")
    scraper.slug = slug
    scraper.session_name = name
    scraper.biennium = "2025"
    scraper.votes = []
    scraper.bills = {}
    scraper.history = {}
    return scraper


class FakeSite:
    """Answers scraper.get(url): the range page, the HB 1001 page, and whatever else a test asks."""

    def __init__(self, pages=None, failing=(), range_page=None):
        self.range_page = range_page or RANGE_PAGE_2026S1
        self.pages = pages or {}
        self.failing = set(failing)
        self.urls = []

    def get(self, url, *args, **kwargs):
        self.urls.append(url)
        for measure in self.failing:
            if f"measureno={measure}" in url:
                raise RuntimeError("500 Server Error")
        if "SearchByRange" in url:
            return mock.Mock(text=self.range_page)
        for key, html in self.pages.items():
            if url.endswith(key):
                return mock.Mock(text=html)
        return mock.Mock(text="<html><body><h1>Search By Range</h1></body></html>")

    def bill_pages(self):
        return [u for u in self.urls if "BillInformation" in u]


def run_scrape_bill(scraper, site, chamber, session, measures=CURRENT_ONLY):
    with mock.patch.object(
        scraper, "get_utf_16_ftp_content", return_value=measures
    ), mock.patch.object(scraper, "get", side_effect=site.get), mock.patch.object(
        scraper, "scrape_chamber", return_value="lower"
    ), mock.patch.object(
        scraper, "scrape_vote", return_value=iter(())
    ) as scrape_vote:
        scraper.scrape_bill(chamber, session)
    return scrape_vote


def test_the_real_2026S1_range_lists_exactly_hb1001_and_sb1():
    measures = make_scraper().parse_measure_range(RANGE_PAGE_2026S1)
    assert measures == [("HB", 1001), ("SB", 1)]


def test_the_range_url_is_the_one_the_page_itself_links_for_2026S1():
    from urllib.parse import parse_qs, urlparse

    import lxml.html

    page = lxml.html.fromstring(RANGE_PAGE_2026S1)
    hrefs = page.xpath("//*[@id='billTypesListWrapper']//a/@href")
    assert hrefs and all(
        parse_qs(urlparse(h).query)["ddBienniumSession"] == ["2025/2026S1"]
        for h in hrefs
    )
    ours = urlparse(make_scraper().range_page_url())
    assert ours.path == "/Bills/SearchByRange"
    assert parse_qs(ours.query)["ddBienniumSession"] == ["2025/2026S1"]


def test_a_larger_range_page_lists_every_measure_of_every_type():
    measures = make_scraper().parse_measure_range(RANGE_PAGE_2027R)
    assert len(measures) == 40 + 1 + 13
    assert measures[0] == ("HB", 1001) and measures[39] == ("HB", 1040)
    assert ("HJR", 1001) in measures
    assert [m for m in measures if m[0] == "SB"] == [("SB", n) for n in range(1, 14)]


def test_range_url_uses_the_biennium_year_not_the_session_year():
    # the site's own option values read "2025/2026S1" (biennium year / session slug)
    assert make_scraper().range_page_url().endswith("ddBienniumSession=2025%2F2026S1")
    assert (
        make_scraper()
        .bill_page_url("HB1001")
        .endswith("/assembly/2025/2026S1/Pages/BillInformation.aspx?measureno=HB1001")
    )


def test_a_session_with_no_row_in_the_file_is_read_through_the_range_list():
    site = FakeSite(pages={"measureno=HB1001": HB1001_PAGE})
    scraper = make_scraper()
    run_scrape_bill(scraper, site, "lower", "2026S1")

    bill = scraper.bills["HB 1001"]
    assert bill.title.startswith("TO REDUCE THE INCOME TAX RATES")
    assert bill.classification == ["bill"]
    assert [v["note"] for v in bill.versions] == ["Introduced", "Act 1"]
    assert bill.versions[0]["links"][0]["url"].endswith(
        "FTPDocument?path=%2FBills%2F2026S1%2FPublic%2FHB1001.pdf"
    )
    # the House pass asks for the House's one measure and nothing else
    assert [u.rsplit("measureno=", 1)[1] for u in site.bill_pages()] == ["HB1001"]
    assert set(scraper.bills) == {"HB 1001"}


def test_the_page_actions_become_the_bills_actions_and_history():
    site = FakeSite(pages={"measureno=HB1001": HB1001_PAGE})
    scraper = make_scraper()
    run_scrape_bill(scraper, site, "lower", "2026S1")

    bill = scraper.bills["HB 1001"]
    assert len(bill.actions) == 13
    by_text = {a["description"]: a for a in bill.actions}
    assert str(by_text["Filed"]["date"]).startswith("2026-05-01")
    assert by_text["Filed"]["classification"] == ["introduction"]
    assert by_text["Notification that HB1001 is now Act 1"]["classification"] == [
        "executive-signature"
    ]
    # label_votes() reads this exactly as it reads the history scrape_actions() builds
    assert ("lower", "2026-05-01", "Filed") in scraper.history["HB 1001"]
    assert len(scraper.history["HB 1001"]) == 13


def test_the_votes_linked_from_the_page_are_read():
    site = FakeSite(pages={"measureno=HB1001": HB1001_PAGE})
    scraper = make_scraper()
    scrape_vote = run_scrape_bill(scraper, site, "lower", "2026S1")
    voted = {
        call.args[3].split("&chamber=")[1].split("&")[0]
        for call in scrape_vote.call_args_list
    }
    assert voted == {"Senate", "House"}


def test_the_sponsors_on_the_page_are_added():
    site = FakeSite(pages={"measureno=HB1001": HB1001_PAGE})
    scraper = make_scraper()
    run_scrape_bill(scraper, site, "lower", "2026S1")
    sponsors = {
        s["name"]: s["classification"] for s in scraper.bills["HB 1001"].sponsorships
    }
    assert sponsors["Eaves"] == "primary"
    assert sponsors["J. Dismang"] == "primary"


def test_only_the_asked_chamber_is_read():
    site = FakeSite()
    scraper = make_scraper()
    run_scrape_bill(scraper, site, "upper", "2026S1")
    assert [u.rsplit("measureno=", 1)[1] for u in site.bill_pages()] == ["SB1"]


def test_only_the_asked_chamber_is_read_on_a_larger_range():
    site = FakeSite(range_page=RANGE_PAGE_2027R)
    scraper = make_scraper()
    run_scrape_bill(scraper, site, "upper", "2026S1")
    assert len(site.bill_pages()) == 13
    assert all("measureno=SB" in u for u in site.bill_pages())


def test_the_senate_measure_is_asked_for_as_sb1_and_stored_as_sb_1():
    # SB 1 is the second measure of the real range; its page was not saved, so a titled page is built
    page = HB1001_PAGE.replace("HB1001 - TO REDUCE", "SB1 - A SENATE ACT TO REDUCE")
    site = FakeSite(pages={"measureno=SB1": page})
    scraper = make_scraper()
    run_scrape_bill(scraper, site, "upper", "2026S1")
    assert set(scraper.bills) == {"SB 1"}
    assert scraper.bills["SB 1"].classification == ["bill"]
    assert scraper.bills["SB 1"].title.startswith("A SENATE ACT")


def test_a_session_the_file_does_list_never_touches_the_range_page():
    # the current session: unchanged (rows match, so no range request and no per-measure page
    # beyond the one the CSV path already reads for each row)
    site = FakeSite()
    scraper = make_scraper("2027R", "2027 Regular Session")
    scraper.biennium = "2027"
    run_scrape_bill(scraper, site, "lower", "2027", measures=CURRENT_SESSION_ROWS)
    assert not [u for u in site.urls if "SearchByRange" in u]
    assert set(scraper.bills) == {"HB 1004", "HB 1005"}
    assert len(site.bill_pages()) == 2


def test_a_session_whose_rows_are_all_in_the_other_chamber_is_not_a_past_session():
    # rows exist for the session (H only): the senate pass must not fall back to the range list
    site = FakeSite()
    scraper = make_scraper("2027R", "2027 Regular Session")
    run_scrape_bill(scraper, site, "upper", "2027", measures=CURRENT_SESSION_ROWS)
    assert not [u for u in site.urls if "SearchByRange" in u]
    assert scraper.bills == {}


def test_a_failing_or_blank_measure_page_is_skipped_not_fatal():
    site = FakeSite(
        pages={"measureno=HB1001": HB1001_PAGE},
        failing=["HB1002"],
        range_page=RANGE_PAGE_2027R,
    )  # HB1003 answers a page with no title (the default fake page)
    scraper = make_scraper()
    with mock.patch.object(scraper, "warning") as warning:
        run_scrape_bill(scraper, site, "lower", "2026S1")
    assert set(scraper.bills) == {"HB 1001"}
    messages = " | ".join(str(c.args[0]) for c in warning.call_args_list)
    assert "Skipping HB1002: its page failed" in messages
    assert "Skipping HB1003: its page has no title" in messages


def test_a_range_longer_than_the_cap_is_not_read_at_all():
    # a regular session lists thousands of measures: reading the first few would look complete
    site = FakeSite(range_page=RANGE_PAGE_2027R)
    scraper = make_scraper()
    with mock.patch.object(ar_bills, "AR_RANGE_MEASURE_CAP", 3), mock.patch.object(
        scraper, "warning"
    ) as warning:
        run_scrape_bill(scraper, site, "lower", "2026S1")
    assert site.bill_pages() == []
    assert scraper.bills == {}
    messages = " | ".join(str(c.args[0]) for c in warning.call_args_list)
    assert "54 measures listed" in messages and "reading none" in messages


def test_a_range_at_the_cap_is_read():
    site = FakeSite(range_page=RANGE_PAGE_2027R)
    scraper = make_scraper()
    with mock.patch.object(ar_bills, "AR_RANGE_MEASURE_CAP", 54):
        run_scrape_bill(scraper, site, "lower", "2026S1")
    assert len(site.bill_pages()) == 41


def test_an_empty_range_page_adds_nothing():
    scraper = make_scraper()
    empty = mock.Mock(
        text="<html><body><div id='billTypesListWrapper'></div></body></html>"
    )
    with mock.patch.object(scraper, "get", return_value=empty), mock.patch.object(
        scraper, "warning"
    ) as warning:
        scraper.scrape_bills_by_range("lower", "2026S1")
    assert scraper.bills == {}
    messages = " | ".join(str(c.args[0]) for c in warning.call_args_list)
    assert "No measures listed" in messages


def run_whole_scrape(site):
    scraper = make_scraper()
    scraper.jurisdiction = Arkansas()
    with mock.patch.object(
        scraper, "get_utf_16_ftp_content", return_value=CURRENT_ONLY
    ), mock.patch.object(scraper, "get", side_effect=site.get), mock.patch.object(
        scraper, "scrape_chamber", return_value="lower"
    ), mock.patch.object(
        scraper, "scrape_actions"
    ):
        return list(scraper.scrape(session="2026S1"))


def test_a_session_with_no_measures_listed_still_raises_empty_scrape():
    from openstates.exceptions import EmptyScrape

    with pytest.raises(EmptyScrape):
        run_whole_scrape(FakeSite(range_page="<html><body></body></html>"))


def test_a_session_whose_every_measure_was_skipped_raises_a_real_error():
    # OPEN-1762: EmptyScrape is swallowed by the runner; "listed measures, all skipped" must not look clean
    from openstates.exceptions import EmptyScrape, ScrapeError

    with pytest.raises(ScrapeError) as error:
        run_whole_scrape(FakeSite())  # every measure page has no title
    assert not isinstance(error.value, EmptyScrape)


def test_a_measure_type_the_scraper_does_not_know_is_skipped_with_a_warning():
    scraper = make_scraper()
    page = mock.Mock(
        text=(
            "<div id='billTypesListWrapper'><div class='row'><div class='col-md-5'>"
            "<a href='/x'>Odd</a></div><div class='col-md-5'>HX1001 through HX1002"
            "</div></div></div>"
        )
    )
    with mock.patch.object(scraper, "get", return_value=page), mock.patch.object(
        scraper, "warning"
    ) as warning:
        scraper.scrape_bills_by_range("lower", "2026S1")
    assert scraper.bills == {}
    messages = " | ".join(str(c.args[0]) for c in warning.call_args_list)
    assert "Skipping HX1001: unknown measure type HX" in messages
    assert "Skipping HX1002: unknown measure type HX" in messages


def test_a_measure_page_with_an_empty_body_is_skipped_not_fatal():
    # an empty HTTP body is not a page at all (lxml raises), and must not abort the whole session
    site = FakeSite(
        pages={"measureno=HB1001": HB1001_PAGE, "measureno=HB1002": ""},
        range_page=RANGE_PAGE_2027R,
    )
    scraper = make_scraper()
    with mock.patch.object(scraper, "warning") as warning:
        run_scrape_bill(scraper, site, "lower", "2026S1")
    assert set(scraper.bills) == {"HB 1001"}
    messages = " | ".join(str(c.args[0]) for c in warning.call_args_list)
    assert "Skipping HB1002: its page failed" in messages


def test_a_measure_prefix_that_is_neither_house_nor_senate_is_skipped():
    scraper = make_scraper()
    page = mock.Mock(
        text=(
            "<div id='billTypesListWrapper'><div class='row'><div class='col-md-5'>"
            "<a href='/x'>Odd</a></div><div class='col-md-5'>XB1001 through XB1001"
            "</div></div></div>"
        )
    )
    with mock.patch.object(scraper, "get", return_value=page), mock.patch.object(
        scraper, "warning"
    ) as warning:
        scraper.scrape_bills_by_range("lower", "2026S1")
    assert scraper.bills == {}
    messages = " | ".join(str(c.args[0]) for c in warning.call_args_list)
    assert "Skipping XB1001: unknown measure type XB" in messages
