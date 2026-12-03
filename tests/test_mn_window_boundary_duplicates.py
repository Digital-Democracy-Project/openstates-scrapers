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
    return f'<html><body><table class="table"><tbody>{body}</tbody></table></body></html>'


# window "<start>-<end>" -> rows; the search includes both end points, as the revisor's does
WINDOWS = {
    "bill=1-501": ["HF1", "HF500", "HF501"],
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
    assert sorted(scraper.seen) == ["HF1", "HF1001", "HF1002", "HF500", "HF501", "HF502"]
    assert len(scraper.seen) == len(set(scraper.seen))


def test_the_drop_is_logged_with_its_count():
    scraper = _scraper()
    list(scraper.scrape(session="2025-2026", chamber="lower", bill_type="bill"))
    assert any("dropped 2 bill(s)" in str(c) for c in scraper.logger.info.call_args_list)
