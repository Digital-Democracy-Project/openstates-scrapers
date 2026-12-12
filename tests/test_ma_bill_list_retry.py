"""OPEN-1650: the Massachusetts bill list (the run's first request) is retried on a transient failure.

scraper.get is a mock that raises or answers from a script; time.sleep in ma.bills is
patched, so nothing waits and no request is made. Only the bill list is retried: the per-bill fetch is
checked to still make exactly one try.
"""
import json
import os
import sys
from unittest import mock

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ma import Massachusetts  # noqa: E402
from ma import bills  # noqa: E402
from ma.bills import MABillScraper  # noqa: E402

URL = "https://malegislature.gov/api/GeneralCourts/194/Documents"
ROW = {
    "BillNumber": "H1",
    "DocketNumber": "HD1",
    "Title": "An Act",
    "PrimarySponsor": None,
    "Cosponsors": [],
    "JointSponsor": None,
    "GeneralCourtNumber": 194,
    "Details": "/Bills/194/H1",
    "IsDocketBookOnly": False,
}


def reply(status=200):
    r = mock.Mock()
    r.status_code = status
    r.content = json.dumps([ROW]).encode()
    return r


@pytest.fixture
def sleep(monkeypatch):
    s = mock.Mock()
    monkeypatch.setattr(bills.time, "sleep", s)
    return s


def make(script):
    s = MABillScraper(Massachusetts(), "/tmp/")
    s.house_pdf_cache = {}
    s.bill_list = []
    s.get = mock.Mock(side_effect=script)
    s.info = mock.Mock()
    s.warning = mock.Mock()
    s.error = mock.Mock()
    return s


def waits(sleep):
    return [c.args[0] for c in sleep.call_args_list]


def test_first_try_works_no_wait(sleep):
    s = make([reply()])
    s.scrape_bill_list("194th")
    assert s.get.call_count == 1 and s.bill_list[0]["BillNumber"] == "H1"
    sleep.assert_not_called()


def test_timeouts_then_success_waits_and_queues_the_bills(sleep):
    s = make(
        [
            requests.exceptions.ConnectTimeout("t"),
            requests.exceptions.ConnectTimeout("t"),
            reply(),
        ]
    )
    s.scrape_bill_list("194th")
    assert s.get.call_count == 3
    assert waits(sleep) == [90, 180]
    assert [b["BillNumber"] for b in s.bill_list] == ["H1"]
    s.error.assert_not_called()


def test_server_error_is_a_failed_try(sleep):
    s = make([reply(503), reply(502), reply()])
    s.scrape_bill_list("194th")
    assert s.get.call_count == 3 and waits(sleep) == [90, 180]


def test_gives_up_after_four_tries_about_ten_minutes_one_error_line(sleep):
    original = requests.exceptions.ConnectTimeout("connect timed out")
    s = make([original] * 10)
    with pytest.raises(requests.exceptions.ConnectTimeout) as info:
        s.scrape_bill_list("194th")
    assert info.value is original
    assert s.get.call_count == bills.BILL_LIST_ATTEMPTS == 4
    assert waits(sleep) == [90, 180, 330]
    assert sum(waits(sleep)) == 600  # about ten minutes, and that is the cap
    assert s.error.call_count == 1
    line = s.error.call_args.args[0]
    assert URL in line and "4 tries" in line and "connect timed out" in line
    assert s.bill_list == []


def test_a_404_fails_at_once(sleep):
    s = make([reply(404)] * 5)
    with pytest.raises(ValueError):
        s.scrape_bill_list("194th")
    assert s.get.call_count == 1
    sleep.assert_not_called()


def test_constructor_still_forces_no_retries_for_every_other_request(sleep):
    s = MABillScraper(Massachusetts(), "/tmp/")
    assert s.retry_attempts == 0 and s.raise_errors is False


def test_per_bill_page_is_still_one_try(sleep):
    s = make([requests.exceptions.ConnectTimeout("t")] * 5)
    assert s.fetch_bill_page("https://malegislature.gov/Bills/194/H1") is None
    assert s.get.call_count == 1
    sleep.assert_not_called()
