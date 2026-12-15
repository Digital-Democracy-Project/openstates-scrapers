"""OPEN-1723: url_xpath() must ride out a connection drop of a minute or two.

Arkansas' weekly run died on `GET https://www.arkleg.state.ar.us/Bills/Search` when
the site closed the TLS connection four times within 13 s (the old
Retry(total=3, backoff_factor=2)). These tests fail the connection at the urllib3 layer
(no network) and check what url_xpath does: retries, the waits, and the final error.
"""
import http.client
import io
import os
import sys

import pytest
import requests
import urllib3
from urllib3.exceptions import ProtocolError
from urllib3.exceptions import SSLError as Urllib3SSLError
from urllib3.util import retry as retry_module

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from utils import lxmlize  # noqa: E402

PAGE = b"<html><body><a class='s'>2026 Regular Session</a></body></html>"

# what a dropped TLS connection and a reset connection look like to urllib3
ERRORS = [
    lambda: Urllib3SSLError("EOF occurred in violation of protocol (UNEXPECTED_EOF)"),
    lambda: ProtocolError("Connection aborted.", ConnectionResetError(54, "reset")),
]


class _Sock:
    def __init__(self, raw):
        self._raw = io.BytesIO(raw)

    def makefile(self, *args, **kwargs):
        return self._raw


def _ok_response(url):
    # urllib3 1.x's _make_request returns a stdlib http.client response, 2.x its own
    # (the image pins 2.x, the dev venv has 1.x; the tests run on both)
    if int(urllib3.__version__.split(".")[0]) >= 2:
        return urllib3.HTTPResponse(
            body=io.BytesIO(PAGE),
            status=200,
            headers={"content-type": "text/html"},
            preload_content=False,
            request_url=url,
        )
    raw = (
        b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n"
        % len(PAGE)
        + PAGE
    )
    resp = http.client.HTTPResponse(_Sock(raw))
    resp.begin()
    return resp


@pytest.fixture
def server(monkeypatch):
    """Fake the connection layer; `server.failures` calls fail, then the page is served."""
    state = type("S", (), {"calls": 0, "failures": 0, "sleeps": []})()
    state.make_error = ERRORS[0]

    def fake_make_request(self, conn, method, url, *args, **kwargs):
        state.calls += 1
        if state.calls <= state.failures:
            raise state.make_error()
        return _ok_response(url)

    monkeypatch.setattr(
        urllib3.connectionpool.HTTPSConnectionPool, "_make_request", fake_make_request
    )
    # no real waiting: record what urllib3 would have slept
    monkeypatch.setattr(retry_module.time, "sleep", state.sleeps.append)
    return state


@pytest.mark.parametrize("make_error", ERRORS)
def test_two_connection_failures_then_success(server, make_error):
    server.failures = 2
    server.make_error = make_error
    nodes = lxmlize.url_xpath(
        "https://example.test/Bills/Search", "//a[@class='s']/text()"
    )
    assert nodes == ["2026 Regular Session"]
    assert server.calls == 3


def test_four_failures_then_success_uses_the_last_attempt(server):
    server.failures = 4
    nodes = lxmlize.url_xpath("https://example.test/x", "//a/text()")
    assert nodes == ["2026 Regular Session"]
    assert server.calls == 5
    # no wait before the first retry, then 30, 60 and 120 s
    assert server.sleeps == [30, 60, 120]


def test_five_failures_still_raise_after_five_attempts(server):
    server.failures = 5
    with pytest.raises(requests.exceptions.SSLError):
        lxmlize.url_xpath("https://example.test/x", "//a/text()")
    assert server.calls == 5
    assert server.sleeps == [30, 60, 120]
    assert sum(server.sleeps) <= 210  # the bound stated in the PR


def test_a_reset_connection_that_never_recovers_raises(server):
    server.failures = 99
    server.make_error = ERRORS[1]
    with pytest.raises(requests.exceptions.ConnectionError):
        lxmlize.url_xpath("https://example.test/x", "//a/text()")
    assert server.calls == 5
