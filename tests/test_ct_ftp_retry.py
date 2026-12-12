"""OPEN-1616: the Connecticut vote scraper retries a transient FTP error with a new connection.

A fake FTP class stands in for ftplib.FTP: it raises the errors it is given on its first calls, then
answers like the server. No real connection is made and time.sleep is patched.
"""
import ftplib
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ct import votes  # noqa: E402
from ct.votes import CTVoteScraper  # noqa: E402


class FakeFTP:
    """errors: one entry per FTP() call; each is None or the exception the login raises.
    A class-level list, so each new connection takes the next entry."""

    errors = []
    opened = 0
    closed = 0
    connect_error = None

    def __init__(self, host):
        type(self).opened += 1
        if type(self).connect_error is not None:
            err = type(self).connect_error.pop(0) if type(self).connect_error else None
            if err is not None:
                raise err
        self.dir = None

    def login(self):
        if type(self).errors:
            err = type(self).errors.pop(0)
            if err is not None:
                raise err

    def cwd(self, path):
        self.dir = path

    def nlst(self):
        return ["a.PDF"]

    def close(self):
        type(self).closed += 1


@pytest.fixture
def fake(monkeypatch):
    FakeFTP.errors = []
    FakeFTP.connect_error = None
    FakeFTP.opened = FakeFTP.closed = 0
    monkeypatch.setattr(votes, "FTP", FakeFTP)
    sleep = mock.Mock()
    monkeypatch.setattr(votes.time, "sleep", sleep)
    return sleep


def scraper():
    return CTVoteScraper(None, None)


def listing():
    return scraper().retry_ftp(
        lambda: scraper().list_vote_pdfs("2026", ["lower", "upper"])
    )


def test_first_try_no_sleep(fake):
    out = listing()
    assert out == [
        ("https://www.cga.ct.gov/2026/vote/h/pdf/a.PDF", "2026", "lower"),
        ("https://www.cga.ct.gov/2026/vote/s/pdf/a.PDF", "2026", "upper"),
    ]
    assert len(out) == 2 and out[0][2] == "lower" and out[1][2] == "upper"
    assert FakeFTP.opened == 1 and FakeFTP.closed == 1
    fake.assert_not_called()


def test_two_resets_then_success_backs_off_and_reconnects(fake):
    FakeFTP.errors = [
        ConnectionResetError(104, "reset"),
        ConnectionResetError(104, "reset"),
    ]
    out = listing()
    assert len(out) == 2
    assert [c.args[0] for c in fake.call_args_list] == [2, 4]
    assert FakeFTP.opened == 3 and FakeFTP.closed == 3


def test_reset_at_connect_is_retried(fake):
    FakeFTP.connect_error = [ConnectionResetError(104, "reset")]
    assert len(listing()) == 2
    assert [c.args[0] for c in fake.call_args_list] == [2]


@pytest.mark.parametrize(
    "err",
    [EOFError(), TimeoutError("timed out"), ftplib.error_temp("421 busy")],
)
def test_other_transient_errors_retry(fake, err):
    FakeFTP.errors = [err]
    assert len(listing()) == 2


def test_gives_up_after_max_attempts_with_original_error(fake):
    original = ConnectionResetError(104, "reset")
    FakeFTP.errors = [original] * 10
    with pytest.raises(ConnectionResetError) as info:
        listing()
    assert info.value is original
    assert FakeFTP.opened == votes.FTP_ATTEMPTS == 4
    assert [c.args[0] for c in fake.call_args_list] == [2, 4, 8]


def test_permanent_error_not_retried(fake):
    FakeFTP.errors = [ftplib.error_perm("530 Login incorrect")]
    with pytest.raises(ftplib.error_perm):
        listing()
    assert FakeFTP.opened == 1
    fake.assert_not_called()


def test_scrape_votes_uses_the_retry_and_parses_every_listed_pdf(fake):
    FakeFTP.errors = [ConnectionResetError(104, "reset")]
    s = scraper()
    s.parse_vote = mock.Mock(return_value=iter(()))
    list(s.scrape_votes("2026", ["lower", "upper"]))
    assert [c.args[2] for c in s.parse_vote.call_args_list] == ["lower", "upper"]
    assert FakeFTP.opened == 2
