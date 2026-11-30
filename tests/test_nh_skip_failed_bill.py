"""OPEN-1040: New Hampshire skips one bill whose page answers 403 or drops the connection.

Prod probe 11-30 (report f65bd8d): 63 GETs answered 200, then the docket page of ONE bill
(lsr=1166) answered 403 and the connection was dropped; the unguarded fetch ended the whole run.
Now that bill is logged with its id, counted and skipped, the run carries on, and it fails loudly
when more than MAX_SKIPPED_BILL_SHARE of the bills were skipped.

No real request is made: scraper.get is a fake that serves tiny hand-made copies of NH's bulk-data
files (the real files were not saved; the field positions are the ones scrape_chamber reads).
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
from nh.bills import MAX_SKIPPED_BILL_SHARE, NHBillScraper  # noqa: E402

SESSION = "2026"
# lsr -> (bill id, numeric version id or None). None = not in LsrsOnly.txt, so the docket page is used.
BILLS = {
    "1147": ("HB101", None),
    "1158": ("HB102", "9001"),
    "1166": ("HB103", None),
    "1170": ("HB104", "9004"),
}
BILL_PAGE = b"<html><body><div id='dvSponosrs'></div></body></html>"
DOCKET_PAGE = b"<html><head><title>x</title></head><body><table id='Table1'></table></body></html>"


def lsr_line(lsr, bill_id):
    fields = [""] * 36
    fields[0], fields[1], fields[2], fields[3] = SESSION, lsr, "title " + bill_id, "H"
    fields[9] = bill_id.replace("HB", "HB ")
    fields[10] = bill_id
    return "|".join(fields)


def lsrs_txt(lsrs):
    lines = [lsr_line(lsr, BILLS[lsr][0]) for lsr in lsrs]
    # a healthy file is hundreds of KB; the scraper refuses one under 1 KB. Short junk lines only
    # produce "bad line" warnings.
    lines += ["padding|" + "x" * 80] * 20
    return "\n".join(lines).encode()


def make_get(bad):
    """bad: {docket or bill-page lsr/id fragment: exception factory}. Returns fake get + request log."""
    requested = []

    def get(url, **kwargs):
        requested.append(url)
        for fragment, make_error in bad.items():
            if fragment in url:
                raise make_error(url)
        resp = mock.Mock()
        if "LSRs.txt" in url:
            resp.content = lsrs_txt(list(BILLS))
        elif "LsrsOnly.txt" in url:
            resp.content = "\n".join(
                f"26-{lsr}|x|{vid}" for lsr, (_, vid) in BILLS.items() if vid
            ).encode()
        elif "bill_docket.aspx" in url:
            resp.content = DOCKET_PAGE
        elif "billinfo.aspx" in url:
            resp.content = BILL_PAGE
        elif "byAnyMember" in url:
            resp.content = b"<html><body></body></html>"
        else:  # Docket.txt, legislators.txt, LsrSponsors.txt, RollCallSummary.txt, ...
            resp.content = b""
        return resp

    return get, requested


def forbidden(url):
    return scrapelib.HTTPError(mock.Mock(status_code=403, url=url))


def disconnected(url):
    # the exact shape of the prod error: requests wraps http.client's RemoteDisconnected
    return requests.exceptions.ConnectionError(
        "Connection aborted.",
        http.client.RemoteDisconnected("Remote end closed connection without response"),
    )


def run(bad):
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    get, requested = make_get(bad)
    scraper.get = get
    out = []
    error = None
    try:
        for obj in scraper.scrape(chamber="lower", session=SESSION):
            out.append(obj)
    except RuntimeError as e:
        error = e
    return scraper, [o.identifier for o in out], requested, error


def test_clean_run_keeps_every_bill():
    scraper, ids, _, error = run({})
    assert error is None
    assert sorted(ids) == ["HB101", "HB102", "HB103", "HB104"]
    assert scraper.skipped_bills == []


@pytest.mark.parametrize("make_error", [forbidden, disconnected])
def test_one_bill_failing_is_skipped_counted_and_the_run_goes_on(make_error):
    # docket page of lsr 1166 (the bill from the prod probe) fails; with 1 of 4 the share is 25%,
    # so lift the limit for this test: it checks the skip, the other test checks the limit
    with mock.patch("nh.bills.MAX_SKIPPED_BILL_SHARE", 0.5):
        scraper, ids, requested, error = run({"lsr=1166": make_error})
    assert error is None
    assert sorted(ids) == ["HB101", "HB102", "HB104"]  # the failed bill is not written
    assert scraper.skipped_bills == ["HB103"]  # counted, by bill id
    assert scraper.bill_fetch_attempts == 4
    # the bills after it were still fetched, and the failed page was asked for once only
    assert any("id=9004" in u for u in requested)
    assert sum("lsr=1166" in u for u in requested) == 1


def test_a_bill_page_failure_is_skipped_too():
    with mock.patch("nh.bills.MAX_SKIPPED_BILL_SHARE", 0.5):
        scraper, ids, _, error = run({"billinfo.aspx?id=9002": forbidden})
    # 9002 is not any bill's version id: nothing fails, control for the next line
    assert error is None and len(ids) == 4
    with mock.patch("nh.bills.MAX_SKIPPED_BILL_SHARE", 0.5):
        scraper, ids, _, error = run({"billinfo.aspx?id=9001": forbidden})
    assert error is None
    assert sorted(ids) == ["HB101", "HB103", "HB104"]
    assert scraper.skipped_bills == ["HB102"]


def test_skipped_bill_gets_no_votes_or_actions_and_nothing_crashes():
    # the vote, sponsor and action loops look bills up by lsr and bill id; a skipped bill must be
    # gone from both tables, or they would raise KeyError on its lines
    with mock.patch("nh.bills.MAX_SKIPPED_BILL_SHARE", 0.5):
        scraper, _, _, error = run({"lsr=1166": forbidden})
    assert error is None
    assert "1166" not in scraper.bills
    assert "HB103" not in scraper.bills_by_id


def test_the_bill_id_and_the_end_of_run_count_are_logged(caplog):
    with mock.patch("nh.bills.MAX_SKIPPED_BILL_SHARE", 0.5):
        run({"lsr=1166": disconnected})
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any(m.startswith("Skipping bill HB103") for m in warnings)
    assert any("NH skipped 1 of 4 bills (25%)" in m and "HB103" in m for m in warnings)


def test_run_fails_loudly_over_the_limit_and_still_writes_what_it_read():
    # 2 of 4 bills fail = 50% > 10%
    scraper, ids, _, error = run({"lsr=1147": forbidden, "lsr=1166": disconnected})
    assert error is not None
    assert "2 of 4" in str(error)
    assert sorted(scraper.skipped_bills) == ["HB101", "HB103"]
    assert sorted(ids) == ["HB102", "HB104"]  # written before the error


def test_exactly_ten_percent_passes_and_more_fails():
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    scraper.bill_fetch_attempts = 10
    scraper.skipped_bills = ["HB1"]
    scraper.check_skipped_bills()  # 1 of 10 = 10%: not over the limit, no error
    scraper.skipped_bills = ["HB1", "HB2"]
    with pytest.raises(RuntimeError, match="2 of 10"):
        scraper.check_skipped_bills()


def test_the_limit_is_ten_percent():
    assert MAX_SKIPPED_BILL_SHARE == 0.10
    # 1 of 4 = 25% fails with the real limit
    _, _, _, error = run({"lsr=1166": forbidden})
    assert error is not None and "1 of 4" in str(error)
