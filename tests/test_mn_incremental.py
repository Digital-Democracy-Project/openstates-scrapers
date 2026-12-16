"""OPEN-1181: Minnesota's scrape() accepts the collector's start= and narrows the walk to changed bills.

The list page's fourth column is the last-action date. start= (a UTC watermark) maps to bill_has_action_since, its date less
one day; the bill pages (and the topic walk) are only fetched for the rows that remain. Without start= every row is walked.
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mn.bills import MNBillScraper  # noqa: E402

ROWS = [("SF1", "11/20/2026"), ("SF2", "11/30/2026"), ("SF3", "12/01/2026")]


def _page(rows):
    body = "".join(
        f'<tr><td>x</td><td><a href="/bills/bill.php?f={n}">{n}</a></td><td>t</td>'
        f"<td><a>{d}</a></td></tr>"
        for n, d in rows
    )
    return (
        f'<html><body><table class="table"><tbody>{body}</tbody></table></body></html>'
    )


def _scraper(rows=ROWS):
    scraper = MNBillScraper.__new__(MNBillScraper)
    scraper.testing = False
    scraper.logger = mock.Mock()
    scraper.debug = mock.Mock()
    scraper.requested_lists = 0
    seen = []

    def get(url):
        scraper.requested_lists += 1
        # the first page of each bill type has the rows; later pages are empty (the loop stops on an empty page)
        return mock.Mock(text=_page(rows if "bill=1-" in url else []))

    def bill_info(chamber, session, bill_url, version_url):
        seen.append(bill_url.rsplit("=", 1)[-1])
        return iter(())

    scraper.get = get
    scraper.get_bill_topics = mock.Mock()
    scraper.get_bill_info = bill_info
    scraper.seen = seen
    return scraper


def _run(scraper, **kw):
    list(scraper.scrape(session="2025-2026", chamber="upper", bill_type="bill", **kw))
    return scraper.seen


def test_no_start_walks_every_bill():
    assert _run(_scraper()) == ["SF1", "SF2", "SF3"]


def test_start_fetches_only_changed_bills():
    # start 12-01 -> since 11-30: SF1 (11-20) skipped, SF2 (11-30, the day before) and SF3 kept
    assert _run(_scraper(), start="2026-12-01T04:00:00") == ["SF2", "SF3"]


def test_start_with_nothing_changed_requests_list_pages_only():
    scraper = _scraper()
    assert _run(scraper, start="2026-12-20T04:00:00") == []
    scraper.get_bill_topics.assert_not_called()
    assert scraper.requested_lists > 0


def test_explicit_bill_has_action_since_wins_over_start():
    out = _run(
        _scraper(), start="2026-12-01T04:00:00", bill_has_action_since="2026-12-01"
    )
    assert out == ["SF3"]


def test_bad_start_walks_everything():
    assert _run(_scraper(), start="garbage") == ["SF1", "SF2", "SF3"]
