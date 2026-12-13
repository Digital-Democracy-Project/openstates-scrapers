"""OPEN-1656: the Wyoming bill list (the run's first request) is retried on a transient failure.

scraper.get is a mock that raises or answers from a script; time.sleep in wy.bills is patched, so nothing waits and no
request is made. Only the bill list is retried: the per-bill fetch is checked to still make exactly one try.
"""
import json
import os
import sys
import types
from unittest import mock

import pytest
import requests
import scrapelib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from wy import Wyoming  # noqa: E402
from wy import bills  # noqa: E402
from wy.bills import WYBillScraper  # noqa: E402

URL = "https://lsoservice.wyoleg.gov/api/BillInformation?$filter=Year%20eq%202026&$orderby=BillNum"
ROW = {"billNum": "HB0001", "billType": "HB", "lastActionDate": "2026-03-02"}


def ok():
    return types.SimpleNamespace(content=json.dumps([ROW]).encode())


def fail(status):
    r = requests.Response()
    r.status_code = status
    r.url = URL
    r._content = b"x"
    return scrapelib.HTTPError(r)


@pytest.fixture
def sleep(monkeypatch):
    s = mock.Mock()
    monkeypatch.setattr(bills.time, "sleep", s)
    return s


def make(script):
    s = WYBillScraper(Wyoming(), "/tmp/")
    s.get = mock.Mock(side_effect=script)
    s.info = mock.Mock()
    s.warning = mock.Mock()
    s.error = mock.Mock()
    s.read = []
    s.scrape_bill = lambda num, session: iter(s.read.append(num) or [num])
    return s


def waits(sleep):
    return [c.args[0] for c in sleep.call_args_list]


def test_first_try_works_no_wait(sleep):
    s = make([ok()])
    list(s.scrape(chamber="lower", session="2026"))
    assert s.get.call_count == 1 and s.read == ["HB0001"]
    sleep.assert_not_called()


def test_500_then_200_waits_and_reads_the_bills(sleep):
    s = make([fail(500), fail(503), ok()])
    list(s.scrape(chamber="lower", session="2026"))
    assert s.get.call_count == 3
    assert waits(sleep) == [90, 180]
    assert s.read == ["HB0001"]
    s.error.assert_not_called()


def test_a_connection_error_is_a_failed_try_and_429_too(sleep):
    s = make([requests.exceptions.ConnectTimeout("t"), fail(429), ok()])
    assert s.fetch_bill_list(URL) is not None
    assert s.get.call_count == 3 and waits(sleep) == [90, 180]


def test_gives_up_after_four_tries_about_ten_minutes_one_error_line(sleep):
    original = fail(500)
    s = make([original] * 10)
    with pytest.raises(scrapelib.HTTPError) as info:
        s.fetch_bill_list(URL)
    assert info.value is original
    assert s.get.call_count == bills.BILL_LIST_ATTEMPTS == 4
    assert waits(sleep) == [90, 180, 330]
    assert sum(waits(sleep)) == 600  # about ten minutes, and that is the cap
    assert s.error.call_count == 1
    line = s.error.call_args.args[0]
    assert URL in line and "4 tries" in line and "500" in line


@pytest.mark.parametrize("status", [404, 403])
def test_a_404_or_403_fails_at_once(sleep, status):
    s = make([fail(status)] * 5)
    with pytest.raises(scrapelib.HTTPError):
        s.fetch_bill_list(URL)
    assert s.get.call_count == 1
    sleep.assert_not_called()
    s.error.assert_not_called()


def test_per_bill_request_is_still_one_try(sleep):
    s = WYBillScraper(Wyoming(), "/tmp/")
    s.get = mock.Mock(side_effect=[fail(500)] * 5)
    assert list(s.scrape_bill("HB0001", "2026")) == []
    assert s.get.call_count == 1
    sleep.assert_not_called()
