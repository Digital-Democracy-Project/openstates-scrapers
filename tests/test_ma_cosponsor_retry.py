"""OPEN-1601: the Massachusetts /CoSponsor page is tried again on a failed fetch or an empty body, a skipped page
is counted (a failed fetch too) in the end-of-run line, and a bare/partial run queues its skipped bills.

get_as_ajax is a mock that answers from a script and ma.bills.time.sleep is patched: nothing is requested, nothing
waits. Constructed pages only.
"""
import datetime
import logging
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ma import Massachusetts  # noqa: E402
from ma import bills  # noqa: E402
from ma import catchup  # noqa: E402
from ma.bills import MABillScraper  # noqa: E402

URL = "https://malegislature.gov/Bills/194/H1"
PAGE = (
    "<table><tbody><tr><td>Cosponsor One</td><td>1st</td></tr>"
    "<tr><td>Cosponsor Two</td><td>2nd</td></tr></tbody></table>"
)
EMPTY = ""


def ok(text=PAGE):
    return mock.Mock(text=text, status_code=200)


def status(code):
    return mock.Mock(text="<html><body>error</body></html>", status_code=code)


@pytest.fixture
def sleep(monkeypatch):
    s = mock.Mock()
    monkeypatch.setattr(bills.time, "sleep", s)
    return s


def run(script, sleep_mock=None):
    scraper = MABillScraper(Massachusetts(), "/tmp/")
    scraper.get_as_ajax = mock.Mock(side_effect=script)
    bill = mock.Mock(sponsorships=[])
    scraper.scrape_cosponsors(bill, URL)
    return scraper, bill


def names(bill):
    return [c.args[0] for c in bill.add_sponsorship.call_args_list]


def test_a_page_that_loads_first_time_waits_for_nothing(sleep):
    scraper, bill = run([ok()])
    assert names(bill) == ["Cosponsor One", "Cosponsor Two"]
    assert scraper.get_as_ajax.call_count == 1
    sleep.assert_not_called()


def test_a_failed_fetch_then_success_adds_the_cosponsors_and_no_skip(sleep, caplog):
    scraper, bill = run([None, ok()])
    assert names(bill) == ["Cosponsor One", "Cosponsor Two"]
    assert sleep.call_args_list == [mock.call(2)]
    assert URL not in scraper.failed_histories
    assert scraper.fetch_failed_pages == [] and scraper.skipped_pages == []
    assert scraper.cosponsor_skipped == set()
    assert "Skipping cosponsors" not in caplog.text


def test_a_5xx_and_a_429_are_tried_again(sleep):
    scraper, bill = run([status(503), status(429), ok()])
    assert names(bill) == ["Cosponsor One", "Cosponsor Two"]
    assert sleep.call_args_list == [mock.call(2), mock.call(5)]


def test_a_failed_fetch_every_try_saves_the_bill_and_counts_a_fetch_failure(
    sleep, caplog
):
    scraper, bill = run([None, None, None])
    bill.add_sponsorship.assert_not_called()
    assert scraper.get_as_ajax.call_count == 3
    assert sleep.call_args_list == [mock.call(2), mock.call(5)]
    assert "Skipping cosponsors for {} -- fetch failed".format(URL) in caplog.text
    assert scraper.fetch_failed_pages == [("cosponsor", URL + "/CoSponsor")]
    assert scraper.skipped_pages == []
    assert URL in scraper.failed_histories
    assert URL in scraper.cosponsor_skipped


def test_a_5xx_every_try_is_a_fetch_failure(sleep):
    scraper, bill = run([status(500), status(502), status(504)])
    assert scraper.fetch_failed_pages == [("cosponsor", URL + "/CoSponsor")]
    assert scraper.skipped_pages == []


def test_a_404_fails_at_once_and_is_not_tried_again(sleep):
    scraper, bill = run([status(404), ok()])
    assert scraper.get_as_ajax.call_count == 1
    sleep.assert_not_called()
    assert scraper.fetch_failed_pages == [("cosponsor", URL + "/CoSponsor")]
    bill.add_sponsorship.assert_not_called()


def test_an_empty_body_then_a_good_page_adds_the_cosponsors(sleep, caplog):
    scraper, bill = run([ok(EMPTY), ok()])
    assert names(bill) == ["Cosponsor One", "Cosponsor Two"]
    assert sleep.call_args_list == [mock.call(2)]
    assert scraper.skipped_pages == [] and scraper.fetch_failed_pages == []
    assert URL not in scraper.failed_histories
    assert "Empty or unreadable" not in caplog.text


def test_an_empty_body_every_try_is_counted_as_empty_once(sleep, caplog):
    scraper, bill = run([ok(EMPTY), ok(" \n"), ok(EMPTY)])
    bill.add_sponsorship.assert_not_called()
    assert scraper.get_as_ajax.call_count == 3
    assert scraper.skipped_pages == [("cosponsor", URL + "/CoSponsor")]
    assert scraper.fetch_failed_pages == []
    assert "Skipping cosponsors for {} -- empty page".format(URL) in caplog.text
    assert URL in scraper.failed_histories


def test_an_unreadable_body_every_try_is_counted_as_empty(sleep):
    scraper, bill = run([ok("<!-- -->")] * 3)
    assert scraper.skipped_pages == [("cosponsor", URL + "/CoSponsor")]
    assert scraper.fetch_failed_pages == []


def test_a_fetch_failure_then_an_empty_body_counts_as_empty(sleep):
    scraper, bill = run([None, ok(EMPTY), ok(EMPTY)])
    assert scraper.skipped_pages == [("cosponsor", URL + "/CoSponsor")]
    assert scraper.fetch_failed_pages == []


def test_a_page_with_no_rows_is_not_retried_or_skipped(sleep):
    scraper, bill = run([ok("<table><tbody></tbody></table>")])
    assert scraper.get_as_ajax.call_count == 1
    assert scraper.skipped_pages == [] and URL not in scraper.failed_histories


# the end-of-run line, and a bare run's queue ----------------------------------------------------------------------


def make_run(monkeypatch, tmp_path, skip=True, **kw):
    monkeypatch.setattr(catchup.settings, "CACHE_DIR", str(tmp_path))
    scraper = MABillScraper(Massachusetts(), "/tmp/")
    scraper.scrape_bill_list = mock.Mock()
    scraper.scrape_amendment_papers = mock.Mock()
    meta = {"BillNumber": "H1", "DocketNumber": "HD1"}
    scraper.bill_list = [meta]
    scraper.chamber_bill_list = mock.Mock(return_value=[meta])
    scraper.catch_up = mock.Mock(return_value=({"H 1"}, {"e1"}))

    def scrape_bill(session, bill_meta, chamber):
        if skip:
            scraper.cosponsor_skipped.add(scraper.bill_url(session, bill_meta))
            scraper.failed_histories.add(scraper.bill_url(session, bill_meta))
        yield mock.Mock(spec=bills.Bill)

    scraper.scrape_bill = scrape_bill
    return scraper


def test_the_end_line_counts_both_kinds_and_keeps_its_prefix(
    monkeypatch, tmp_path, caplog
):
    caplog.set_level(logging.INFO)
    scraper = make_run(monkeypatch, tmp_path, skip=False)
    scraper.skipped_pages = [("cosponsor", "u1/CoSponsor")]
    scraper.fetch_failed_pages = [
        ("cosponsor", "u2/CoSponsor"),
        ("cosponsor", "u3/CoSponsor"),
    ]
    list(scraper.scrape(session="194th"))
    assert (
        "OPEN-1601: 3 pages skipped (empty or unreadable: 1; fetch failed: 2): "
        "cosponsor u1/CoSponsor, cosponsor u2/CoSponsor (fetch failed), "
        "cosponsor u3/CoSponsor (fetch failed)" in caplog.text
    )


def seed_state(tmp_path, retry=("H 9",)):
    path = catchup.state_path("194th")
    catchup.save_state(
        path, {"H 1", "H 9"}, {"e1"}, datetime.date(2026, 12, 1), set(retry)
    )
    return path


def test_a_bare_run_adds_its_skipped_bills_to_the_retry_list_only(
    monkeypatch, tmp_path
):
    scraper = make_run(monkeypatch, tmp_path)
    path = seed_state(tmp_path)
    before = catchup.load_state(path)
    list(scraper.scrape(session="194th"))  # no start=: not a whole run
    after = catchup.load_state(path)
    assert after["retry"] == {"H 9", "H 1"}
    assert after["bills"] == before["bills"]
    assert after["hearings"] == before["hearings"]
    assert after["full_walk_on"] == before["full_walk_on"]
    scraper.catch_up.assert_not_called()


def test_a_partial_run_also_queues_its_skipped_bills(monkeypatch, tmp_path):
    scraper = make_run(monkeypatch, tmp_path)
    path = seed_state(tmp_path)
    list(scraper.scrape(session="194th", start="2026-12-14T00:00:00", chamber="lower"))
    assert catchup.load_state(path)["retry"] == {"H 9", "H 1"}


def test_a_bare_run_with_no_record_writes_nothing(monkeypatch, tmp_path):
    scraper = make_run(monkeypatch, tmp_path)
    list(scraper.scrape(session="194th"))
    assert not os.path.exists(catchup.state_path("194th"))


def test_a_bare_run_with_nothing_skipped_leaves_the_record_alone(monkeypatch, tmp_path):
    scraper = make_run(monkeypatch, tmp_path, skip=False)
    path = seed_state(tmp_path)
    mtime = os.stat(path).st_mtime_ns
    list(scraper.scrape(session="194th"))
    assert os.stat(path).st_mtime_ns == mtime


def test_a_bare_run_that_cannot_write_the_record_only_warns(
    monkeypatch, tmp_path, caplog
):
    scraper = make_run(monkeypatch, tmp_path)
    seed_state(tmp_path)
    monkeypatch.setattr(
        catchup, "save_state", mock.Mock(side_effect=OSError("disk full"))
    )
    list(scraper.scrape(session="194th"))
    assert "could not queue the skipped bills" in caplog.text


def test_a_whole_run_still_saves_its_record_as_before(monkeypatch, tmp_path):
    scraper = make_run(monkeypatch, tmp_path)
    state = {
        "bills": {"H1"},
        "hearings": {"e1"},
        "full_walk_on": datetime.date(2026, 12, 1),
        "retry": set(),
    }
    monkeypatch.setattr(catchup, "load_state", mock.Mock(return_value=state))
    saved = mock.Mock()
    scraper.save_catch_up = saved
    scraper.remember_skipped_cosponsors = mock.Mock()
    list(scraper.scrape(session="194th", start="2026-12-14T00:00:00"))
    saved.assert_called_once_with("194th", {"e1"}, datetime.date(2026, 12, 1), {"H 1"})
    scraper.remember_skipped_cosponsors.assert_not_called()
