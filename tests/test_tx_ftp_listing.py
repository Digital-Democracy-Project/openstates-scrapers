"""OPEN-1513: Texas's FTP folder listing reconnects after a dropped or stalled connection.

The 2026-12-10 scrape of session 892 died with a ConnectionResetError while listing one folder, after
601 of 692 bills. _get_ftp_files opened one connection per folder and retried only the constructor.
These tests use a fake ftplib.FTP (no network) and a patched sleep.
"""
import logging
import os
import socket
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ftplib  # noqa: E402

from openstates.scrape.base import ScrapeError  # noqa: E402
from tx import bills  # noqa: E402
from tx.bills import TXBillScraper  # noqa: E402

LISTING = [
    "12-01-26  10:00AM       <DIR>          sub",
    "12-01-26  10:00AM                 1234 HB00001.xml",
]
SUB_LISTING = ["12-01-26  10:00AM                  99 HB00002.xml"]


class FakeFTP:
    """Each constructed instance takes its next scripted outcome: an exception class/instance or None."""

    script = []
    created = []

    def __init__(self, host, timeout=None):
        self.timeout = timeout
        self.closed = False
        self.folder = None
        FakeFTP.created.append(self)
        self._outcome = FakeFTP.script.pop(0) if FakeFTP.script else None
        self._fail_at = None
        if self._outcome is not None and isinstance(self._outcome, tuple):
            self._fail_at, self._outcome = self._outcome
        elif self._outcome is not None:
            self._fail_at = "connect"
        if self._fail_at == "connect":
            raise self._outcome

    def _maybe_fail(self, step):
        if self._fail_at == step:
            raise self._outcome

    def login(self):
        self._maybe_fail("login")

    def cwd(self, path):
        self._maybe_fail("cwd")
        self.folder = path

    def retrlines(self, cmd, callback):
        self._maybe_fail("list")
        for line in SUB_LISTING if self.folder.endswith("/sub") else LISTING:
            callback(line)

    def close(self):
        self.closed = True


@pytest.fixture
def env():
    FakeFTP.script = []
    FakeFTP.created = []
    scraper = TXBillScraper.__new__(TXBillScraper)
    scraper.logger = logging.getLogger("tx-ftp-test")
    scraper.info = scraper.logger.info
    scraper.warning = scraper.logger.warning
    with mock.patch.object(bills.ftplib, "FTP", FakeFTP), mock.patch.object(
        bills.time, "sleep"
    ) as sleep:
        yield scraper, sleep


def test_resets_twice_then_succeeds_returns_the_lines(env):
    scraper, sleep = env
    FakeFTP.script = [
        ConnectionResetError("reset"),
        ("list", ConnectionResetError("reset")),
    ]
    assert scraper._read_ftp_folder("bills/892/x") == LISTING
    assert len(FakeFTP.created) == 3
    assert sleep.call_count == 2


def test_backoff_is_2_4_8_seconds_plus_under_one_second_of_jitter(env):
    scraper, sleep = env
    FakeFTP.script = [ConnectionResetError()] * 4
    with pytest.raises(ScrapeError):
        scraper._read_ftp_folder("bills/892/x")
    waits = [c.args[0] for c in sleep.call_args_list]
    assert len(waits) == 3
    for base, wait in zip((2, 4, 8), waits):
        assert base <= wait < base + 1


def test_jitter_is_added_to_each_wait(env):
    scraper, sleep = env
    FakeFTP.script = [ConnectionResetError()] * 2
    with mock.patch.object(bills.random, "uniform", return_value=0.5) as uniform:
        scraper._read_ftp_folder("bills/892/x")
    uniform.assert_called_with(0, 1)
    assert [c.args[0] for c in sleep.call_args_list] == [2.5, 4.5]


def test_always_resets_names_the_folder_after_exactly_four_attempts(env):
    scraper, sleep = env
    FakeFTP.script = [ConnectionResetError("boom")] * 10
    with pytest.raises(ScrapeError) as exc:
        scraper._read_ftp_folder("bills/892/billhistory/scr")
    assert "bills/892/billhistory/scr" in str(exc.value)
    assert "4 attempts" in str(exc.value)
    assert len(FakeFTP.created) == 4
    assert isinstance(exc.value.__cause__, ConnectionResetError)


def test_error_perm_is_not_retried(env):
    scraper, sleep = env
    FakeFTP.script = [("cwd", ftplib.error_perm("550 no such folder"))]
    with pytest.raises(ftplib.error_perm):
        scraper._read_ftp_folder("bills/892/missing")
    assert len(FakeFTP.created) == 1
    sleep.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        ConnectionResetError(),
        TimeoutError(),
        socket.timeout(),
        EOFError(),
        ftplib.error_temp("421 busy"),
        ftplib.error_proto("bad reply"),
    ],
)
@pytest.mark.parametrize("step", ["connect", "login", "cwd", "list"])
def test_every_listed_error_at_every_step_is_retried(env, error, step):
    scraper, sleep = env
    FakeFTP.script = [(step, error)]
    assert scraper._read_ftp_folder("bills/892/x") == LISTING
    assert len(FakeFTP.created) == 2


def test_connection_closed_on_success_and_on_every_failed_attempt(env):
    scraper, sleep = env
    FakeFTP.script = [("list", ConnectionResetError()), ("cwd", EOFError())]
    scraper._read_ftp_folder("bills/892/x")
    assert [f.closed for f in FakeFTP.created] == [True, True, True]


def test_connection_closed_when_error_perm_escapes(env):
    scraper, sleep = env
    FakeFTP.script = [("login", ftplib.error_perm("530"))]
    with pytest.raises(ftplib.error_perm):
        scraper._read_ftp_folder("bills/892/x")
    assert FakeFTP.created[0].closed


def test_connection_is_closed_before_the_wait(env):
    scraper, sleep = env
    FakeFTP.script = [("list", ConnectionResetError())]
    seen = []
    sleep.side_effect = lambda s: seen.append(FakeFTP.created[0].closed)
    scraper._read_ftp_folder("bills/892/x")
    assert seen == [True]


def test_connections_use_a_60_second_timeout(env):
    scraper, sleep = env
    scraper._read_ftp_folder("bills/892/x")
    assert FakeFTP.created[0].timeout == 60


def test_get_ftp_files_recurses_and_survives_a_reset_in_a_subfolder(env):
    scraper, sleep = env
    # top folder fine; its subfolder resets once, then lists
    FakeFTP.script = [None, ("list", ConnectionResetError())]
    files = list(scraper._get_ftp_files("bills/892/h"))
    host = "ftp://" + TXBillScraper._FTP_ROOT
    assert files == [
        host + "/bills/892/h/sub/HB00002.xml",
        host + "/bills/892/h/HB00001.xml",
    ]
