"""OPEN-1116: New Hampshire stops at once after MAX_CONSECUTIVE_SKIPPED_BILLS skipped bills in a row.

Why: the shared client retries each failing request 3 times (10, 20, 40 s: about 70 s). If gc.nh.gov
refuses everything after its first 403, working through 1,000+ bills would take hours and the task
would time out before OPEN-1040's end-of-run share check is ever reached. So 5 skips in a row raise
at once, after the bills already read were yielded; a bill that succeeds resets the count.

No real request is made: scraper.get is a fake serving tiny hand-made copies of NH's bulk-data files.
The module is imported one way only (`nh.bills`, same as test_nh_skip_failed_bill.py): a second
import path (`scrapers.nh.bills`) makes a second copy of the module and patches miss.
"""
import http.client
import os
import sys
from unittest import mock

import pytest
import requests
import scrapelib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nh import NewHampshire  # noqa: E402
from nh.bills import MAX_CONSECUTIVE_SKIPPED_BILLS, NHBillScraper  # noqa: E402

SESSION = "2026"
N = 12
# 12 bills, none in LsrsOnly.txt, so each one costs one docket-page request (lsr=2001 ... lsr=2012).
BILLS = {str(2000 + i): f"HB{200 + i}" for i in range(1, N + 1)}
DOCKET_PAGE = b"<html><head><title>x</title></head><body><table id='Table1'></table></body></html>"


def lsr_line(lsr, bill_id):
    fields = [""] * 36
    fields[0], fields[1], fields[2], fields[3] = SESSION, lsr, "title " + bill_id, "H"
    fields[9] = bill_id.replace("HB", "HB ")
    fields[10] = bill_id
    return "|".join(fields)


def make_get(failing_lsrs, make_error):
    requested = []

    def get(url, **kwargs):
        requested.append(url)
        for lsr in failing_lsrs:
            if f"lsr={lsr}" in url:
                raise make_error(url)
        resp = mock.Mock()
        if "LSRs.txt" in url:
            lines = [lsr_line(lsr, bill_id) for lsr, bill_id in BILLS.items()]
            lines += ["padding|" + "x" * 80] * 20  # the scraper refuses a file under 1 KB
            resp.content = "\n".join(lines).encode()
        elif "bill_docket.aspx" in url:
            resp.content = DOCKET_PAGE
        elif "byAnyMember" in url:
            resp.content = b"<html><body></body></html>"
        else:  # LsrsOnly.txt, Docket.txt, legislators.txt, LsrSponsors.txt, RollCallSummary.txt, ...
            resp.content = b""
        return resp

    return get, requested


def forbidden(url):
    return scrapelib.HTTPError(mock.Mock(status_code=403, url=url))


def disconnected(url):
    return requests.exceptions.ConnectionError(
        "Connection aborted.",
        http.client.RemoteDisconnected("Remote end closed connection without response"),
    )


def run(failing_lsrs, make_error=forbidden):
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    get, requested = make_get(failing_lsrs, make_error)
    scraper.get = get
    out = []
    error = None
    try:
        for obj in scraper.scrape(chamber="lower", session=SESSION):
            out.append(obj)
    except RuntimeError as e:
        error = e
    return scraper, [o.identifier for o in out], requested, error


def asked_for(requested, lsr):
    return sum(f"lsr={lsr}" in u for u in requested)


@pytest.mark.parametrize("make_error", [forbidden, disconnected])
def test_five_in_a_row_abort_at_once_and_the_rest_are_not_requested(make_error):
    # bills 3..7 fail (5 in a row); 1 and 2 were read before
    scraper, ids, requested, error = run(
        ["2003", "2004", "2005", "2006", "2007"], make_error
    )
    assert error is not None
    msg = str(error)
    assert "5 bills in a row" in msg
    assert "HB203, HB204, HB205, HB206, HB207" in msg  # the last bill ids
    assert ("403" in msg) if make_error is forbidden else ("RemoteDisconnected" in msg)
    # the remaining bills (8..12) were never asked for; the failing ones once each
    for lsr in ("2008", "2009", "2010", "2011", "2012"):
        assert asked_for(requested, lsr) == 0
    assert all(asked_for(requested, 2000 + i) == 1 for i in range(1, 8))
    # the bills read before the abort were yielded, the failed ones were not
    assert sorted(ids) == ["HB201", "HB202"]
    assert scraper.skipped_bills == ["HB203", "HB204", "HB205", "HB206", "HB207"]


def test_four_failures_then_a_success_do_not_abort_and_reset_the_count():
    # 4 fail, 1 succeeds (bill 5), 4 fail again: never 5 in a row, so no abort. Lift the 10% limit
    # (8 of 12 would trip it): this test is about the consecutive rule only.
    failing = ["2001", "2002", "2003", "2004", "2006", "2007", "2008", "2009"]
    with mock.patch("nh.bills.MAX_SKIPPED_BILL_SHARE", 1.0):
        scraper, ids, requested, error = run(failing)
    assert error is None
    assert sorted(ids) == ["HB205", "HB210", "HB211", "HB212"]
    assert len(scraper.skipped_bills) == 8
    assert asked_for(requested, "2012") == 1  # it went on to the last bill
    assert scraper.consecutive_skips == 0


def test_a_run_of_four_at_the_end_does_not_abort():
    with mock.patch("nh.bills.MAX_SKIPPED_BILL_SHARE", 1.0):
        scraper, ids, _, error = run(["2009", "2010", "2011", "2012"])
    assert error is None
    assert len(ids) == 8 and scraper.consecutive_skips == 4


def test_the_end_of_run_share_check_still_raises_when_failures_are_not_consecutive():
    # 3 of 12 = 25% > 10%, never two in a row: the OPEN-1040 check raises, not the early abort
    scraper, ids, _, error = run(["2002", "2005", "2008"])
    assert error is not None
    assert "3 of 12" in str(error) and "in a row" not in str(error)
    assert len(ids) == 9


def test_the_bulk_file_steps_after_the_abort_still_run_before_the_raise():
    # the abort stops the per-bill requests only: the vote, action and sponsor bulk files are still
    # read so the yielded bills are complete
    _, ids, requested, error = run(["2003", "2004", "2005", "2006", "2007"])
    assert error is not None and sorted(ids) == ["HB201", "HB202"]
    for name in ("legislators.txt", "Docket.txt", "LsrSponsors.txt", "RollCallSummary.txt"):
        assert any(name in u for u in requested), name


def test_a_bulk_file_failing_after_the_abort_does_not_hide_the_abort_error():
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    get, _ = make_get(["2003", "2004", "2005", "2006", "2007"], forbidden)

    def get_then_refuse(url, **kwargs):
        if "legislators.txt" in url:  # first bulk file after the loop
            raise forbidden(url)
        return get(url, **kwargs)

    scraper.get = get_then_refuse
    with pytest.raises(RuntimeError, match="5 bills in a row") as info:
        list(scraper.scrape(chamber="lower", session=SESSION))
    assert isinstance(info.value.__cause__, scrapelib.HTTPError)


def test_the_second_chamber_is_not_started_after_an_abort():
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    started = []

    def fake_chamber(chamber, session, scrape_from_web):
        started.append(chamber)
        scraper.abort_error = RuntimeError("stopped")
        yield "bill-read-before-the-abort"

    scraper.scrape_chamber = fake_chamber
    seen = []
    with pytest.raises(RuntimeError, match="stopped"):
        for obj in scraper.scrape(session=SESSION):  # no chamber: upper, then lower
            seen.append(obj)
    assert started == ["upper"]
    assert seen == ["bill-read-before-the-abort"]  # yielded before the raise


def test_the_limit_is_five_and_the_abort_fires_at_exactly_five():
    assert MAX_CONSECUTIVE_SKIPPED_BILLS == 5
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    scraper.skipped_bills, scraper.bill_fetch_attempts = [], 0
    scraper.consecutive_skips, scraper.last_skip_error, scraper.abort_error = 0, None, None
    for i in range(4):
        scraper.skip_bill(f"HB{i}", RuntimeError("x"))
    assert scraper.abort_error is None
    scraper.bill_fetch_ok()
    for i in range(4):
        scraper.skip_bill(f"HB{i}", RuntimeError("x"))
    assert scraper.abort_error is None
    scraper.skip_bill("HB9", RuntimeError("x"))
    assert scraper.abort_error is not None


def rss_run(failing_lsrs):
    # scrape_from_web (used when the bulk files hold no bills) has its own docket fetch per bill
    items = "".join(
        f"<item><title>{b}</title><billnumber>{b}</billnumber><lsrnumber>{l}</lsrnumber>"
        f"<lsrtitle>t {b}</lsrtitle></item>"
        for l, b in BILLS.items()
    )
    feed = f"<rss version='2.0'><channel><title>x</title>{items}</channel></rss>".encode()
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    scraper.versions_by_lsr, scraper.bills_by_id = {}, {}
    scraper.bill_fetch_attempts, scraper.skipped_bills = 0, []
    scraper.consecutive_skips, scraper.last_skip_error, scraper.abort_error = 0, None, None
    get, requested = make_get(failing_lsrs, forbidden)

    def feed_get(url, **kwargs):
        if "rssQueryResults" in url:
            return mock.Mock(content=feed)
        return get(url, **kwargs)

    scraper.get = feed_get
    return scraper, scraper.scrape_from_web(SESSION), requested


def test_the_rss_fallback_path_aborts_too():
    scraper, bills, requested = rss_run(["2003", "2004", "2005", "2006", "2007"])
    assert scraper.abort_error is not None
    assert "HB203, HB204, HB205, HB206, HB207" in str(scraper.abort_error)
    assert sorted(bills) == ["2001", "2002"]  # the bills read before the abort are returned
    assert asked_for(requested, "2008") == 0


def test_the_rss_fallback_path_resets_on_a_success():
    scraper, bills, requested = rss_run(
        ["2001", "2002", "2003", "2004", "2006", "2007", "2008", "2009"]
    )
    assert scraper.abort_error is None
    assert sorted(bills) == ["2005", "2010", "2011", "2012"]
    assert asked_for(requested, "2012") == 1
