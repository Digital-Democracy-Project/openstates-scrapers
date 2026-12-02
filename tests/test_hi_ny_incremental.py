"""OPEN-1185: Hawaii and New York have a changed-since filter under their own names (HI scrape_since, NY
window), but the collector hands a scraper only start=. Both now take start= and use their own filter.

Hawaii's listing is the site's own file listing /sessions/session<year>/rss/ (IIS directory listing, one line per
measure with the time it last changed), read 2026-12-01: tests/fixtures/hi_open1185/rss_listing_cut.html is eight of
its 7,228 lines in the site's own format (the header and line layout are the site's; the eight file names and times are
constructed to cover the cases, DC1's real line being one of them). New York's API answers are constructed (no API key
on the Mac).
"""
import datetime
import logging
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import hi  # noqa: E402
from hi.bills import HIBillScraper  # noqa: E402
from ny.bills import NYBillScraper  # noqa: E402
from openstates.exceptions import EmptyScrape  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "hi_open1185")


def listing():
    with open(os.path.join(FIX, "rss_listing_cut.html")) as fh:
        return fh.read()


# the file names in the cut listing and the day each changed (as printed)
LISTED = [
    ("DC1", "2026-01-21"),
    ("HB1", "2026-03-10"),
    ("HB2", "2026-11-18"),
    ("SB1", "2026-11-30"),
    ("SB3263", "2026-04-02"),
    ("SR20", "2026-11-30"),
    ("GM500", "2026-11-25"),
    ("HCR9", "2026-05-01"),
]


def hi_scraper(page=None):
    s = object.__new__(HIBillScraper)
    s.jurisdiction = hi.Hawaii()
    s.short_ids = {}
    s.members = None
    s.logger = logging.getLogger("test")
    s.warnings = []
    s.info = s.error = s.logger.info
    s.warning = s.warnings.append
    s.urls = []
    s.scraped = []

    def get(url, **kw):
        s.urls.append(url)
        return types.SimpleNamespace(text=listing() if page is None else page)

    s.get = get
    s.scrape_bill = lambda session, chamber, cls, url: iter([url])
    return s


def hi_run(start=None, scrape_since=None, page=None, session="2026"):
    s = hi_scraper(page)
    # the whole run's own set-up reads the site (short codes, members): not under test here
    import hi.bills as hb

    hb.get_short_codes = lambda self: None
    hb.load_members = lambda self: None
    return s, list(s.scrape(session=session, start=start, scrape_since=scrape_since))


def bills_of(urls):
    return sorted(u.split("billtype=")[1] for u in urls)


def test_the_saved_listing_is_what_the_expected_table_says():
    import re

    rows = re.findall(
        r"(\d+/\d+/\d+)\s+\d+:\d+ [AP]M\s+\d+\s+<A HREF=\"[^\"]*\">([^<]*)\.xml",
        listing(),
    )
    got = {
        n: datetime.datetime.strptime(d, "%m/%d/%Y").date().isoformat() for d, n in rows
    }
    assert got == dict((n, d) for n, d in LISTED)


def test_start_reads_only_the_measures_changed_since_the_day_before_it():
    s, urls = hi_run(start="2026-11-29T15:00:00")

    # the day before 11-29 is 11-28: HB2 (11-18) and GM500 (11-25) are older, SB1 and SR20 (11-30) are newer
    assert bills_of(urls) == [
        "SB&billnumber=1&year=2026",
        "SR&billnumber=20&year=2026",
    ]


def test_the_listing_read_is_the_sessions_own_year_not_2024s():
    s, _ = hi_run(start="2026-11-29T15:00:00")
    assert s.urls == [
        "https://data.capitol.hawaii.gov/sessions/session2026/rss/"
    ]  # make_data_url, as every HI read


def test_the_margin_is_a_day_so_the_utc_start_cannot_hide_a_hawaii_day():
    # start= 2026-11-26T02:00 UTC is still 11-25 in Hawaii: GM500 (changed 11-25) must be read, HB2 (11-18) not
    _, urls = hi_run(start="2026-11-26T02:00:00")
    assert bills_of(urls) == [
        "GM&billnumber=500&year=2026",
        "SB&billnumber=1&year=2026",
        "SR&billnumber=20&year=2026",
    ]


def test_scrape_since_days_is_still_a_manual_window():
    # ten years back reaches every dated row; DC1 is a committee-report file, not a measure the scraper reads
    _, urls = hi_run(scrape_since=3650)
    assert len(urls) == 7


def test_a_quiet_window_is_an_empty_scrape_not_a_failure():
    with pytest.raises(EmptyScrape):
        hi_run(start="2027-06-01T00:00:00")


def test_an_unreadable_listing_stops_the_run():
    with pytest.raises(ValueError, match="no measure files"):
        hi_run(start="2026-11-29T15:00:00", page="<html>maintenance</html>")


def test_a_start_that_is_not_a_date_is_a_full_walk_with_a_warning():
    s = hi_scraper()
    assert s.start_day("not-a-date") is None
    assert any("invalid start" in w for w in s.warnings)


# ── New York ───────────────────────────────────────────────────────────────────────────────────────────────────────


def ny_scraper(updated):
    s = NYBillScraper.__new__(NYBillScraper)
    s.logger = logging.getLogger("test")
    s.info = lambda *a, **k: None
    s.warnings = []
    s.warning = lambda m, *a: s.warnings.append(m % a if a else m)
    s.windows = []

    class Api:
        def __init__(self, scraper):
            pass

        def get(self, what, **kw):
            if what == "updated_bills":
                s.windows.append(kw["from_datetime"])
                items = [{"item": {"session": 2025, "printNo": p}} for p in updated]
                if kw["offset"] > 1:  # the one page is all there is
                    items = []
                return {
                    "responseType": "list" if items else "empty list",
                    "total": len(items),
                    "offsetStart": 1,
                    "offsetEnd": len(items),
                    "result": {"items": items},
                }
            if what == "bill":
                return {"result": {"basePrintNo": kw["bill_id"]}}
            raise AssertionError(what)

    import ny.bills as nb

    nb.OpenLegislationAPIClient = Api
    s._scrape_bill = lambda session, bill: iter([bill["basePrintNo"]])
    return s


def test_ny_start_becomes_a_window_reaching_back_to_it_plus_the_margin():
    s = ny_scraper(["S1"])
    start = (datetime.datetime.utcnow() - datetime.timedelta(hours=2)).strftime(
        "%Y-%m-%dT%H:%M:%S"
    )

    got = list(s.scrape(session="2025-2026", start=start))

    assert got == ["S1"]
    asked = datetime.datetime.fromisoformat(s.windows[0])
    reach = datetime.datetime.now() - asked
    # 2 h since start plus the 6 h margin (a few seconds of test run time either way)
    assert (
        datetime.timedelta(hours=7, minutes=59)
        < reach
        < datetime.timedelta(hours=8, minutes=1)
    )


def test_ny_a_window_with_no_updated_bill_is_an_empty_scrape():
    s = ny_scraper([])
    with pytest.raises(EmptyScrape):
        list(s.scrape(session="2025-2026", start="2026-11-30T00:00:00"))


def test_ny_an_explicit_window_still_wins_over_start():
    s = ny_scraper(["S1"])
    list(s.scrape(session="2025-2026", window="1d", start="2020-01-01T00:00:00"))
    asked = datetime.datetime.fromisoformat(s.windows[0])
    assert datetime.datetime.now() - asked < datetime.timedelta(days=1, minutes=1)


def test_ny_a_start_that_is_not_a_date_is_a_full_walk_with_a_warning():
    s = ny_scraper([])
    assert s.window_from_start("nonsense") is None
    assert any("invalid start" in w for w in s.warnings)
