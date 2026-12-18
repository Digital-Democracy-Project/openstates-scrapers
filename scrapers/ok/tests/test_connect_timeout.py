"""OPEN-666: Oklahoma's session-list fetch (the run's first request) gives up on a connect after
15 s and tries 12 times with capped waits, so an unreachable host costs at most 272 s (it cost
~870 s: 5 attempts x ~130 s of operating-system connect wait + 210 s of waits)."""
import logging
import sys
from unittest import mock

import pytest
import requests
import urllib3

from .. import Oklahoma
from .. import bills as ok_bills
from utils import url_xpath

HTML = "<select name='cbxSessionId'><option>2026 Regular Session</option></select>"

# what it cost before, from the logs of 2026-12-16 and 12-18 (868-871 s)
OLD_WORST_CASE = 5 * 132 + (0 + 30 + 60 + 120)
NEW_ATTEMPTS = 12
NEW_MAX_WAIT = 0 + 4 + 8 + 8 * 10  # waits before retries 1..11: 0, 4, 8, then 10 s each
NEW_WORST_CASE = NEW_ATTEMPTS * 15 + NEW_MAX_WAIT


class FakeHost:
    """Stands in for the network: ConnectTimeout `fail_times` times, then a page."""

    def __init__(self, fail_times):
        self.fail_times = fail_times
        self.calls = 0
        self.timeouts = []
        self.slept = []

    def make_request(self, pool, conn, method, url, timeout=None, **kw):
        self.calls += 1
        self.timeouts.append(timeout)
        if self.calls <= self.fail_times:
            raise urllib3.exceptions.ConnectTimeoutError(conn, "timed out")
        resp = mock.MagicMock()
        resp.status = 200
        resp.headers = {}
        resp.version = 11
        resp.reason = "OK"
        resp.length_remaining = None
        resp.drain_conn = lambda: None
        resp.release_conn = lambda: None
        resp.stream = lambda *a, **k: iter([HTML.encode()])
        resp.read = lambda *a, **k: HTML.encode()
        resp.get_redirect_location = lambda: False
        return resp


@pytest.fixture
def host(request):
    h = FakeHost(getattr(request, "param", 0))
    with mock.patch.object(
        urllib3.connectionpool.HTTPConnectionPool,
        "_make_request",
        lambda pool, conn, method, url, **kw: h.make_request(
            pool, conn, method, url, **kw
        ),
    ), mock.patch("time.sleep", side_effect=h.slept.append):
        yield h


def session_list():
    with mock.patch.object(sys.modules[Oklahoma.__module__], "log_egress_address"):
        return Oklahoma().get_session_list()


def test_urllib3_takes_a_wait_cap():
    """Retry(backoff_max=) is urllib3 2.x; the image installs from poetry.lock (2.8.0)."""
    assert int(urllib3.__version__.split(".")[0]) >= 2
    assert urllib3.util.Retry(backoff_max=10).backoff_max == 10


def test_configured_numbers():
    assert ok_bills.SESSION_LIST_TIMEOUT == (15, None)  # connect 15 s, read unlimited
    assert ok_bills.SESSION_LIST_ATTEMPTS == 12
    assert ok_bills.SESSION_LIST_ATTEMPTS >= 2 * 5  # at least twice the old 5


@pytest.mark.parametrize("host", [0], indirect=True)
def test_success_is_not_slowed_and_gets_the_connect_limit(host):
    assert session_list() == ["2026 Regular Session"]
    assert host.slept == []
    t = host.timeouts[0]
    assert t.connect_timeout == 15 and t.read_timeout is None


@pytest.mark.parametrize("host", [11], indirect=True)
def test_succeeds_on_the_last_attempt(host):
    assert session_list() == ["2026 Regular Session"]
    assert host.calls == NEW_ATTEMPTS
    assert host.slept == [4, 8] + [10] * 8  # none before the first retry
    assert sum(host.slept) <= NEW_MAX_WAIT


@pytest.mark.parametrize("host", [10**6], indirect=True)
def test_all_attempts_fail_logs_and_stays_under_the_old_worst_case(host, caplog):
    with caplog.at_level(logging.WARNING):
        with pytest.raises(requests.exceptions.ConnectTimeout):
            session_list()
    assert any(
        "OK connection error: ConnectTimeout after" in r.getMessage()
        for r in caplog.records
    )
    assert host.calls == NEW_ATTEMPTS
    assert all(w <= 10 for w in host.slept)  # every wait capped
    assert sum(host.slept) <= NEW_MAX_WAIT
    simulated = host.calls * 15 + sum(host.slept)  # each try ends at the 15 s limit
    assert simulated <= NEW_WORST_CASE == 272
    assert simulated < 600
    assert simulated < OLD_WORST_CASE


@pytest.mark.parametrize("host", [10**6], indirect=True)
def test_other_states_keep_the_default_schedule(host):
    """url_xpath called as every other state calls it: 5 attempts, waits 0, 30, 60, 120."""
    with pytest.raises(requests.exceptions.ConnectTimeout):
        url_xpath("https://example.com/", "//a")
    assert host.calls == 5
    assert host.slept == [30, 60, 120]  # none before the first retry
    assert host.timeouts[0].connect_timeout is None


def test_egress_lookup_keeps_its_own_ten_second_timeout():
    with mock.patch.object(ok_bills.checked_requests, "get") as get:
        get.return_value.text = "203.0.113.5"
        ok_bills.log_egress_address()
    assert get.call_args.kwargs == {"timeout": 10}
