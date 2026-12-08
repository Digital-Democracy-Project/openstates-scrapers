"""OPEN-1416: NewYork.get_session_list() kept a year only on HTTP 200, so a refused key (401),
throttling (429) or a 5xx emptied the list, which then reached bills.py as session=None and died in
an AttributeError. It now raises an error naming the statuses seen, and scrape() names a missing
session. No request is made to nysenate.gov: requests.get is replaced in every test.
"""
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ny  # noqa: E402
from ny.bills import NYBillScraper  # noqa: E402

KEY = "sekrit-key-value-123"
ITEM = {"result": {"items": [{"x": 1}]}}
EMPTY = {"result": {"items": []}}


class FakeResponse:
    def __init__(self, status, body=None, bad_json=False):
        self.status_code = status
        self._body = body
        self._bad_json = bad_json

    def json(self):
        if self._bad_json:
            raise ValueError("Expecting value: line 1 column 1 (char 0)")
        return self._body


class FakeClock:
    @classmethod
    def now(cls):
        import datetime

        return datetime.datetime(2026, 12, 8)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("NEW_YORK_API_KEY", KEY)
    monkeypatch.setattr(ny, "datetime", FakeClock)


def _fake_get(monkeypatch, answer):
    calls = []

    def fake(url, *a, **kw):
        year = int(url.split("/bills/")[1].split("?")[0])
        calls.append(year)
        return answer(year)

    monkeypatch.setattr(ny.requests, "get", fake)
    return calls


def _years():
    return [str(y) for y in range(2007, 2028, 2)]


def test_all_401_raises_naming_401(monkeypatch):
    calls = _fake_get(monkeypatch, lambda y: FakeResponse(401))
    with pytest.raises(RuntimeError) as e:
        ny.NewYork().get_session_list()
    assert "401" in str(e.value)
    assert len(calls) == 11


def test_all_200_with_items_returns_odd_years(monkeypatch):
    _fake_get(monkeypatch, lambda y: FakeResponse(200, ITEM))
    assert ny.NewYork().get_session_list() == _years()


def test_mixed_404_and_200_returns_the_200_years(monkeypatch):
    _fake_get(
        monkeypatch,
        lambda y: FakeResponse(200, ITEM) if y >= 2009 else FakeResponse(404),
    )
    assert ny.NewYork().get_session_list() == _years()[1:]


def test_200_with_empty_list_is_skipped_not_an_error(monkeypatch):
    _fake_get(
        monkeypatch,
        lambda y: FakeResponse(200, ITEM if y == 2025 else EMPTY),
    )
    assert ny.NewYork().get_session_list() == ["2025"]


def test_some_401_with_some_200_still_returns_the_200_years(monkeypatch):
    _fake_get(
        monkeypatch,
        lambda y: FakeResponse(200, ITEM) if y == 2025 else FakeResponse(401),
    )
    assert ny.NewYork().get_session_list() == ["2025"]


def test_all_404_raises_naming_404(monkeypatch):
    _fake_get(monkeypatch, lambda y: FakeResponse(404))
    with pytest.raises(RuntimeError, match="404"):
        ny.NewYork().get_session_list()


@pytest.mark.parametrize(
    "body",
    [
        {"unexpected": 1},
        {"result": {}},
        {"result": None},
        ["x"],
        None,
        {"result": {"items": "unexpected"}},
        {"result": {"items": {"a": 1}}},
        {"result": {"items": None}},
        {"result": {"items": 5}},
    ],
)
def test_200_with_unexpected_shape_raises(monkeypatch, body):
    _fake_get(monkeypatch, lambda y: FakeResponse(200, body))
    with pytest.raises(RuntimeError, match="200"):
        ny.NewYork().get_session_list()


def test_200_with_non_json_body_raises(monkeypatch):
    _fake_get(monkeypatch, lambda y: FakeResponse(200, bad_json=True))
    with pytest.raises(RuntimeError, match="200"):
        ny.NewYork().get_session_list()


def test_key_never_in_error_or_logs(monkeypatch, caplog):
    for answer in (
        lambda y: FakeResponse(401),
        lambda y: FakeResponse(200, {"bad": 1}),
    ):
        _fake_get(monkeypatch, answer)
        with pytest.raises(RuntimeError) as e:
            ny.NewYork().get_session_list()
        text = str(e.value) + repr(e.value.__cause__) + repr(e.value.__context__)
        assert KEY not in text and "nysenate.gov" not in text
    assert KEY not in caplog.text


def test_connection_error_carrying_the_url_does_not_leak_the_key(monkeypatch, caplog):
    def boom(y):
        raise requests.ConnectionError(f"Max retries exceeded with url: /bills/{y}?key={KEY}")

    _fake_get(monkeypatch, boom)
    with pytest.raises(RuntimeError) as e:
        ny.NewYork().get_session_list()
    text = str(e.value) + repr(e.value.__cause__) + repr(e.value.__context__)
    assert "ConnectionError" in text
    assert KEY not in text and KEY not in caplog.text


def test_scrape_without_a_session_says_so():
    scraper = NYBillScraper.__new__(NYBillScraper)
    with pytest.raises(ValueError, match="no session"):
        next(scraper.scrape(session=None))
