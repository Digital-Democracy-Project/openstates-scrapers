"""OPEN-1368: the 2025-2026 Senate bill index is a frozen Wayback snapshot (20260814162254) that ends at
2026-08-11, so S 1230-1237 (intro days 2026-08-25 and 2026-09-23) were never visited and the 12-06 scrape
held 4,037 of govbot's 4,046 bills. The two day pages are read live; their bytes (read 2026-12-08) are the
fixtures. No live requests here."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from sc.bills import SCBillScraper, get_extra_intro_day_urls  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "sc_open1368")
BASE = "https://www.scstatehouse.gov/sess126_2025-2026/sintro26/"
DAY_0825, DAY_0923 = BASE + "20260825.htm", BASE + "20260923.htm"
LISTED_DAY = BASE + "20260811.htm"
INDEX = f'<html><body><div><b><a href="/web/20260814162254/{LISTED_DAY}">Tuesday, August 11, 2026</a></b></div></body></html>'
EMPTY = "<html><body></body></html>"


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def test_upper_session_gets_both_missing_days():
    assert get_extra_intro_day_urls("2025-2026", "upper", []) == [DAY_0825, DAY_0923]


def test_lower_and_other_sessions_get_none():
    assert get_extra_intro_day_urls("2025-2026", "lower", []) == []
    assert get_extra_intro_day_urls("2023-2024", "upper", []) == []


def test_a_day_the_index_already_lists_is_not_added_again():
    listed = ["/web/20270101000000/" + DAY_0825]
    assert get_extra_intro_day_urls("2025-2026", "upper", listed) == [DAY_0923]


def run_scrape():
    s = SCBillScraper.__new__(SCBillScraper)
    s._subjects = {}
    s.requested, s.details = [], []
    pages = {
        DAY_0825: fixture("sintro_20260825.html"),
        DAY_0923: fixture("sintro_20260923.html"),
    }

    class Response:
        def __init__(self, text):
            self.text = text

    def get(url, *a, **k):
        s.requested.append(url)
        if "sintros.php" in url:
            return Response(INDEX)
        return Response(pages.get(url, EMPTY))

    s.get = get

    def scrape_details(url, session, chamber, bill_id):
        s.details.append(bill_id)
        return iter(())

    s.scrape_details = scrape_details
    list(s.scrape(chamber="upper", session="2025-2026"))
    return s


def test_scrape_reads_the_two_extra_days_and_finds_all_eight_bills():
    s = run_scrape()
    assert DAY_0825 in s.requested and DAY_0923 in s.requested
    assert s.details == [f"S {n}" for n in range(1230, 1238)]
