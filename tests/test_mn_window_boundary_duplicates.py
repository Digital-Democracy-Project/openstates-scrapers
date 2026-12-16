"""OPEN-1028: a bill on a number-window boundary (HF 5001 in the first load, 2026-12-03) was listed by two windows and
walked twice; the strict import refused the second copy and the whole 3.5 h run loaded nothing. Each bill must be walked
once (the guard stays, even though the windows no longer overlap).

OPEN-1732: the revisor's search includes BOTH end points, lists newest first and shows at most 500 rows. A window of 501
numbers cuts its LOWEST one, so HF 1 and SF 1 were never listed. The windows now hold 500 numbers each."""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mn.bills import MNBillScraper  # noqa: E402


def _page(names):
    body = "".join(
        f'<tr><td>x</td><td><a href="/bills/bill.php?f={n}">{n}</a></td><td>t</td><td><a>11/30/2026</a></td></tr>'
        for n in names
    )
    return (
        f'<html><body><table class="table"><tbody>{body}</tbody></table></body></html>'
    )


# window "<start>-<end>" -> rows; a synthetic site that lists a boundary bill twice (the OPEN-1028 guard)
WINDOWS = {
    "bill=1-500": ["HF1", "HF500", "HF501"],
    "bill=501-1000": ["HF501", "HF502", "HF1001"],
    "bill=1001-1500": ["HF1001", "HF1002"],
}


def _scraper():
    scraper = MNBillScraper.__new__(MNBillScraper)
    scraper.testing = False
    scraper.logger = mock.Mock()
    scraper.debug = mock.Mock()
    seen = []

    def get(url):
        for window, names in WINDOWS.items():
            if window + "&" in url:
                return mock.Mock(text=_page(names))
        return mock.Mock(text=_page([]))

    def bill_info(chamber, session, bill_url, version_url):
        seen.append(bill_url.rsplit("=", 1)[-1])
        return iter(())

    scraper.get = get
    scraper.get_bill_topics = mock.Mock()
    scraper.get_bill_info = bill_info
    scraper.seen = seen
    return scraper


def test_a_bill_on_a_window_boundary_is_walked_once():
    scraper = _scraper()
    list(scraper.scrape(session="2025-2026", chamber="lower", bill_type="bill"))
    assert sorted(scraper.seen) == [
        "HF1",
        "HF1001",
        "HF1002",
        "HF500",
        "HF501",
        "HF502",
    ]
    assert len(scraper.seen) == len(set(scraper.seen))


def test_the_drop_is_logged_with_its_count():
    scraper = _scraper()
    list(scraper.scrape(session="2025-2026", chamber="lower", bill_type="bill"))
    assert any(
        "dropped 2 bill(s)" in str(c) for c in scraper.logger.info.call_args_list
    )


def test_two_different_bills_that_share_a_url_are_both_kept():
    # not seen on the site; pins that only the same page AND the same bill number count as a repeat
    row = '<tr><td>x</td><td><a href="/bills/bill.php?f=SAME">{}</a></td><td>t</td><td><a>11/30/2026</a></td></tr>'
    page = (
        '<html><body><table class="table"><tbody>'
        + row.format("HF7")
        + row.format("HF8")
        + "</tbody></table></body></html>"
    )
    scraper = _scraper()
    scraper.get = lambda url: mock.Mock(text=page if "bill=1-" in url else _page([]))
    list(scraper.scrape(session="2025-2026", chamber="lower", bill_type="bill"))
    assert scraper.seen == ["SAME", "SAME"]


# OPEN-1732: a faithful model of the revisor's search: both end points included, newest first, at most 500 rows
# (read 2026-12-16: bill=0-501 -> "1 to 500 of 501", HF 1 cut; bill=0-500 -> HF 500 down to HF 1)
def _capped_scraper(numbers, prefix="HF", cap=500):
    import re

    scraper = _scraper()
    requested = []

    def get(url):
        m = re.search(r"bill=(\d+)-(\d+)&", url)
        low, high = int(m.group(1)), int(m.group(2))
        requested.append((low, high))
        rows = sorted((n for n in numbers if low <= n <= high), reverse=True)[:cap]
        return mock.Mock(text=_page([f"{prefix}{n}" for n in rows]))

    scraper.get = get
    scraper.requested = requested
    return scraper


ALL_NUMBERS = list(range(1, 1203))  # HF 1 .. HF 1202, none missing


def test_every_number_from_one_is_listed_exactly_once_on_a_capped_site():
    scraper = _capped_scraper(ALL_NUMBERS)
    list(scraper.scrape(session="2025-2026", chamber="lower", bill_type="bill"))
    assert sorted(scraper.seen) == sorted(f"HF{n}" for n in ALL_NUMBERS)
    assert len(scraper.seen) == len(set(scraper.seen))
    assert not any("dropped" in str(c) for c in scraper.logger.info.call_args_list)


def test_no_window_asks_for_more_than_the_sites_500_rows():
    scraper = _capped_scraper(ALL_NUMBERS)
    list(scraper.scrape(session="2025-2026", chamber="lower", bill_type="bill"))
    assert scraper.requested[:3] == [(1, 500), (501, 1000), (1001, 1500)]
    assert all(high - low + 1 <= 500 for low, high in scraper.requested)


def test_a_range_that_does_not_start_at_one_keeps_its_first_number():
    # the old window (501-1001) held 501 numbers and cut 501 itself
    scraper = _capped_scraper(ALL_NUMBERS)
    list(
        scraper.scrape(
            session="2025-2026",
            chamber="lower",
            bill_type="bill",
            bill_num_start=501,
            bill_num_end=1501,
        )
    )
    assert scraper.requested[0] == (501, 1000)
    assert "HF501" in scraper.seen and "HF500" not in scraper.seen


def test_senate_and_every_type_start_at_one_with_a_full_window():
    scraper = _capped_scraper(range(1, 12), prefix="SC")
    list(scraper.scrape(session="2025-2026", chamber="upper"))
    # one first window per bill type (bill, concurrent, resolution), each of 500 numbers
    assert [r for r in scraper.requested if r[0] == 1] == [(1, 500)] * 3
    assert "SC1" in scraper.seen


def test_an_explicit_end_stays_exclusive():
    # bill_num_end is documented as exclusive: 1..250 asked for, the window is (1, 250) and 251 is not listed
    scraper = _capped_scraper(ALL_NUMBERS)
    list(
        scraper.scrape(
            session="2025-2026",
            chamber="lower",
            bill_type="bill",
            bill_num_start=1,
            bill_num_end=251,
        )
    )
    assert scraper.requested == [(1, 250)]
    assert "HF250" in scraper.seen and "HF251" not in scraper.seen
