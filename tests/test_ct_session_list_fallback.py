"""OPEN-1655 (upstream PR #6146): Connecticut's session list falls back to the known sessions when the
legacy search host is down (HTTP 5xx or cannot connect), with one log line, and only then.

The HTTP session is faked (utils.checked_requests.Session): no real request is made.
"""
import logging
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ct  # noqa: E402
from utils import checked_requests  # noqa: E402

PAGE = (
    "<html><select name='which_year'><option> 2026 </option>"
    "<option>2025</option></select></html>"
)


class FakeResponse:
    def __init__(self, status, text=PAGE):
        self.status_code = status
        self.text = text
        self.content = text.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(
                f"{self.status_code} error", response=self
            )


def fake_session(outcome):
    class FakeSession:
        def __init__(self, *a, **k):
            pass

        def mount(self, *a, **k):
            pass

        def get(self, url, headers=None):
            if isinstance(outcome, Exception):
                raise outcome
            return FakeResponse(outcome)

    return FakeSession


def run(monkeypatch, outcome):
    monkeypatch.setattr(checked_requests, "Session", fake_session(outcome))
    return ct.Connecticut().get_session_list()


def fallback_lines(caplog):
    return [r for r in caplog.records if "using the known session names" in r.message]


@pytest.fixture
def known():
    return ct.Connecticut().known_session_names()


def test_200_unchanged(monkeypatch, caplog, known):
    with caplog.at_level(logging.WARNING):
        assert run(monkeypatch, 200) == {"2026", "2025"}
    assert not fallback_lines(caplog)


@pytest.mark.parametrize("status", [500, 503])
def test_5xx_falls_back_with_one_line(monkeypatch, caplog, known, status):
    with caplog.at_level(logging.WARNING):
        assert run(monkeypatch, status) == known
    lines = fallback_lines(caplog)
    assert len(lines) == 1
    assert f"HTTP {status}" in lines[0].message
    assert "search.cga.state.ct.us" in lines[0].message
    assert "2027" in known and "2026" in known


@pytest.mark.parametrize(
    "exc",
    [
        requests.exceptions.ConnectionError("refused"),
        requests.exceptions.ConnectTimeout("slow"),
    ],
)
def test_connect_error_falls_back(monkeypatch, caplog, known, exc):
    with caplog.at_level(logging.WARNING):
        assert run(monkeypatch, exc) == known
    assert len(fallback_lines(caplog)) == 1


@pytest.mark.parametrize(
    "outcome",
    [
        404,
        403,
        400,
        requests.exceptions.SSLError("bad certificate"),
        requests.exceptions.ReadTimeout("connected, then no answer"),
        ValueError("x"),
    ],
)
def test_other_errors_do_not_fall_back(monkeypatch, caplog, outcome):
    with caplog.at_level(logging.WARNING):
        with pytest.raises(Exception):
            run(monkeypatch, outcome)
    assert not fallback_lines(caplog)
