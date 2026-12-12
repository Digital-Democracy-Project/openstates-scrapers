"""OPEN-1619: Connecticut reads the FTP vote lists at the START of the run (before the bills step).

A fake FTP class stands in for ftplib.FTP and time.sleep is patched: no real connection, no real wait.
"""
import ftplib
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ct import votes  # noqa: E402
from ct.bills import CTBillScraper  # noqa: E402
from ct.votes import CTVoteScraper  # noqa: E402


class FakeFTP:
    """errors: one entry per FTP() call (None or the exception raised at connect), then the server answers."""

    errors = []
    opened = 0

    def __init__(self, host):
        type(self).opened += 1
        if type(self).errors:
            err = type(self).errors.pop(0)
            if err is not None:
                raise err

    def login(self):
        pass

    def cwd(self, path):
        self.dir = path

    def nlst(self):
        return ["a.PDF", "b.PDF"] if "/h/" in self.dir else ["c.PDF"]

    def close(self):
        pass


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeFTP.errors = []
    FakeFTP.opened = 0
    votes._VOTE_PDF_LISTINGS.clear()
    monkeypatch.setattr(votes, "FTP", FakeFTP)
    sleep = mock.Mock()
    monkeypatch.setattr(votes.time, "sleep", sleep)
    yield sleep
    votes._VOTE_PDF_LISTINGS.clear()


def bills_scraper(events):
    s = CTBillScraper(None, None)
    for name in ("scrape_committee_names", "scrape_subjects", "scrape_bill_history"):
        setattr(s, name, lambda name=name: events.append(name))

    def bill_info(session, chambers):
        events.append("bills_step")
        return iter(())

    s.scrape_bill_info = bill_info
    return s


def test_preflight_runs_before_the_bills_step(fake):
    events = []
    real = votes.list_vote_pdfs_on_ftp

    def spy(session, chambers):
        events.append("ftp_listing")
        return real(session, chambers)

    with mock.patch.object(votes, "list_vote_pdfs_on_ftp", spy):
        list(bills_scraper(events).scrape(session="2026"))
    assert events == [
        "ftp_listing",
        "scrape_committee_names",
        "scrape_subjects",
        "scrape_bill_history",
        "bills_step",
    ]


def test_host_that_keeps_resetting_fails_fast_and_never_starts_bills(fake):
    FakeFTP.errors = [ConnectionResetError(54, "reset")] * 50
    events = []
    with pytest.raises(ConnectionResetError):
        list(bills_scraper(events).scrape(session="2026"))
    assert events == []  # no committee/subject/history/bills work at all
    assert FakeFTP.opened == votes.FTP_PREFLIGHT_ATTEMPTS == 6
    assert [c.args[0] for c in fake.call_args_list] == [5, 15, 30, 60, 120]
    assert (
        sum(votes.FTP_PREFLIGHT_BACKOFF_SECONDS) <= 300
    )  # bounded: minutes, not hours


def test_recovery_after_resets_then_votes_step_uses_the_cached_lists(fake):
    FakeFTP.errors = [ConnectionResetError(54, "reset")] * 3
    events = []
    list(bills_scraper(events).scrape(session="2026"))
    assert FakeFTP.opened == 4 and events[-1] == "bills_step"
    assert [c.args[0] for c in fake.call_args_list] == [5, 15, 30]

    opened = FakeFTP.opened
    v = CTVoteScraper(None, None)
    v.parse_vote = mock.Mock(return_value=iter(()))
    list(v.scrape_votes("2026", ["upper", "lower"]))
    assert FakeFTP.opened == opened  # no second FTP connection
    assert [c.args for c in v.parse_vote.call_args_list] == [
        ("https://www.cga.ct.gov/2026/vote/s/pdf/c.PDF", "2026", "upper"),
        ("https://www.cga.ct.gov/2026/vote/h/pdf/a.PDF", "2026", "lower"),
        ("https://www.cga.ct.gov/2026/vote/h/pdf/b.PDF", "2026", "lower"),
    ]


def test_cached_list_equals_a_live_listing(fake):
    live = CTVoteScraper(None, None).list_vote_pdfs("2026", ["upper", "lower"])
    votes.preflight_vote_listing(CTBillScraper(None, None), "2026")
    opened = FakeFTP.opened
    cached = CTVoteScraper(None, None).list_vote_pdfs("2026", ["upper", "lower"])
    assert cached == live and FakeFTP.opened == opened


def test_a_session_the_preflight_did_not_read_is_listed_live(fake):
    votes.preflight_vote_listing(CTBillScraper(None, None), "2026")
    opened = FakeFTP.opened
    CTVoteScraper(None, None).list_vote_pdfs("2025", ["lower"])
    assert FakeFTP.opened == opened + 1


def test_permanent_error_fails_at_once(fake):
    FakeFTP.errors = [ftplib.error_perm("530 Login incorrect")]
    with pytest.raises(ftplib.error_perm):
        votes.preflight_vote_listing(CTBillScraper(None, None), "2026")
    assert FakeFTP.opened == 1
    fake.assert_not_called()
