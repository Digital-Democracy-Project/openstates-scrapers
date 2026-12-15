"""OPEN-1028: Minnesota's number windows (bill=1-501, 501-1001, ...) share their end points, so a bill on a boundary
(HF 5001 in the first load, 2026-12-03) was listed by two windows and walked twice; the strict import refused the second
copy and the whole 3.5 h run loaded nothing. Each bill must be walked once."""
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


# (the first window asks from 0, OPEN-1732)
# window "<start>-<end>" -> rows; the search includes both end points, as the revisor's does
WINDOWS = {
    "bill=0-501": ["HF1", "HF500", "HF501"],
    "bill=501-1001": ["HF501", "HF502", "HF1001"],
    "bill=1001-1501": ["HF1001", "HF1002"],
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
    scraper.get = lambda url: mock.Mock(text=page if "bill=0-" in url else _page([]))
    list(scraper.scrape(session="2025-2026", chamber="lower", bill_type="bill"))
    assert scraper.seen == ["SAME", "SAME"]


# OPEN-1732: a site whose range leaves out the lower bound: "a-b" lists a+1..b (HF 1 is only reachable from 0)
def _exclusive_scraper(numbers, prefix="HF"):
    import re

    scraper = _scraper()
    requested = []

    def get(url):
        m = re.search(r"bill=(\d+)-(\d+)&", url)
        low, high = int(m.group(1)), int(m.group(2))
        requested.append((low, high))
        return mock.Mock(
            text=_page([f"{prefix}{n}" for n in numbers if low < n <= high])
        )

    scraper.get = get
    scraper.requested = requested
    return scraper


NUMBERS = [1, 2, 500, 501, 502, 1000, 1001, 1002]


def test_number_one_is_listed_when_the_site_leaves_out_the_lower_bound():
    scraper = _exclusive_scraper(NUMBERS)
    list(scraper.scrape(session="2025-2026", chamber="lower", bill_type="bill"))
    assert sorted(scraper.seen) == sorted(f"HF{n}" for n in NUMBERS)


def test_only_the_first_window_changes_and_each_bill_is_listed_once():
    scraper = _exclusive_scraper(NUMBERS)
    list(scraper.scrape(session="2025-2026", chamber="lower", bill_type="bill"))
    assert scraper.requested[:3] == [(0, 501), (501, 1001), (1001, 1501)]
    assert len(scraper.seen) == len(set(scraper.seen))
    assert not any("dropped" in str(c) for c in scraper.logger.info.call_args_list)


def test_a_range_that_does_not_start_at_one_is_not_moved():
    scraper = _exclusive_scraper(NUMBERS)
    list(
        scraper.scrape(
            session="2025-2026",
            chamber="lower",
            bill_type="bill",
            bill_num_start=501,
            bill_num_end=1501,
        )
    )
    assert scraper.requested[0][0] == 501
    assert "HF1" not in scraper.seen


def test_every_type_and_chamber_asks_from_zero_for_the_first_window_only():
    scraper = _exclusive_scraper(NUMBERS, prefix="SC")
    list(scraper.scrape(session="2025-2026", chamber="upper"))
    firsts = [r for r in scraper.requested if r[1] == 501]
    assert firsts == [(0, 501)] * 3
    assert all(low != 0 for low, high in scraper.requested if high != 501)


def test_an_inclusive_site_still_walks_each_bill_once():
    # the original fixture (both end points listed): asking from 0 adds nothing and duplicates nothing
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
