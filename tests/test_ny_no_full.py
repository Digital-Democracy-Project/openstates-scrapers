"""OPEN-1458: since 2026-12-01 the NY Senate API answers HTTP 400 to full=true on a listing, so
get_session_list() saw "no sessions" and a full walk got nothing. Both now list without full and a
full walk fetches each bill singly. A FAKE Senate API stands in for it: no request is made to
nysenate.gov and NEW_YORK_API_KEY is a dummy value set by the test.
"""
import os
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ny  # noqa: E402
from ny import apiclient  # noqa: E402
from ny.bills import NYBillScraper  # noqa: E402

KEY = "sekrit-key-value-123"
BILLS = {
    f"S{n}": {
        "basePrintNo": f"S{n}",
        "printNo": f"S{n}",
        "session": 2025,
        "title": f"t{n}",
    }
    for n in range(1, 6)
}


class FakeResponse:
    def __init__(self, status, body=None, headers=None, text=""):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self._body


class FakeSenateAPI:
    """400 to any listing carrying full=true (as the real one does), 200 otherwise."""

    def __init__(self, bills=None):
        self.requests = []
        self.bills = bills or BILLS
        self.throttle = []  # statuses to answer before behaving

    def get(self, url, *a, **kw):
        self.requests.append(url)
        if self.throttle:
            return self.throttle.pop(0)
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        parts = parsed.path.split("/api/3/bills/")[1].split("/")
        full = [v.lower() for v in query.get("full", [])]
        if len(parts) == 1:  # listing
            if "true" in full:
                return FakeResponse(
                    400, text="Unsupported parameter: full=true is no longer accepted"
                )
            offset = int(query["offset"][0])
            items = list(self.bills.values())[
                offset - 1 : offset - 1 + int(query["limit"][0])
            ]
            if not items:
                body = {"responseType": "empty list", "offsetStart": 1, "offsetEnd": 0}
            else:
                body = {
                    "responseType": "bill-info list",
                    "offsetStart": offset,
                    "offsetEnd": offset + len(items) - 1,
                    "result": {"items": items},
                }
            return FakeResponse(200, body)
        # single bill: the full item
        printno = parts[1]
        return FakeResponse(
            200, {"result": dict(self.bills[printno], votes={"items": []})}
        )

    def single_urls(self):
        return [
            u
            for u in self.requests
            if len(u.split("/api/3/bills/")[1].split("?")[0].split("/")) == 2
        ]


class FakeScraper:
    raise_errors = True
    retry_attempts = 3

    def __init__(self, api):
        self.api = api

    def info(self, *a, **k):
        pass

    def get(self, url, *a, **kw):
        return self.api.get(url)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("NEW_YORK_API_KEY", KEY)
    monkeypatch.setattr(apiclient.time, "sleep", lambda s: None)
    yield
    apiclient.remove_log_redaction()


@pytest.fixture
def api():
    return FakeSenateAPI()


def _scraper(api):
    scraper = NYBillScraper.__new__(NYBillScraper)
    import logging

    scraper.logger = logging.getLogger("t")
    scraper.api_client = apiclient.OpenLegislationAPIClient(FakeScraper(api))
    return scraper


def test_session_list_works_against_an_api_that_rejects_full(monkeypatch, api):
    monkeypatch.setattr(ny.requests, "get", lambda url, *a, **k: api.get(url))
    sessions = ny.NewYork().get_session_list()
    assert sessions and "2025" in sessions
    assert not any("full" in u for u in api.requests)


def test_full_walk_fetches_every_bill_singly_without_full(api):
    got = list(_scraper(api)._generate_bills("2025-2026"))
    assert [b["basePrintNo"] for b in got] == list(BILLS)
    assert all(b["votes"] == {"items": []} for b in got)  # the full single item
    assert len(api.single_urls()) == len(BILLS)
    assert not any("full=" in u.lower() for u in api.requests)


def test_a_walk_pages_through_a_listing_longer_than_one_page():
    many = {
        f"S{n}": {"basePrintNo": f"S{n}", "printNo": f"S{n}", "session": 2025}
        for n in range(1, 1202)
    }
    api = FakeSenateAPI(many)
    got = list(_scraper(api)._generate_bills("2025-2026"))
    assert len(got) == 1201 and len(api.single_urls()) == 1201


def test_bill_no_fetches_only_that_bill(api):
    got = list(_scraper(api)._generate_bills("2025-2026", bill_no="s3"))
    assert [b["basePrintNo"] for b in got] == ["S3"]
    assert len(api.single_urls()) == 1


def test_the_fake_rejects_full_true(api):
    r = api.get(
        "https://legislation.nysenate.gov/api/3/bills/2025?limit=1&offset=1&full=True"
    )
    assert r.status_code == 400


def test_429_is_waited_out_and_retried(monkeypatch, api):
    slept = []
    monkeypatch.setattr(apiclient.time, "sleep", slept.append)
    api.throttle = [FakeResponse(429, headers={"retry-after": "7"}) for _ in range(2)]
    got = list(_scraper(api)._generate_bills("2025-2026"))
    assert len(got) == len(BILLS)
    assert slept.count(7) == 2


def test_persistent_429_gives_up(monkeypatch, api):
    monkeypatch.setattr(apiclient.time, "sleep", lambda s: None)
    api.throttle = [
        FakeResponse(429, headers={"retry-after": "1"})
        for _ in range(apiclient.MAX_429_RETRIES + 1)
    ]
    with pytest.raises(apiclient.BadAPIResponse):
        list(_scraper(api)._generate_bills("2025-2026"))


def test_400_error_names_the_parameter_and_never_the_key_or_url(api):
    client = apiclient.OpenLegislationAPIClient(FakeScraper(api))
    client.resources = dict(
        client.resources, bills=client.resources["bills"] + "&full={full}"
    )
    with pytest.raises(apiclient.BadAPIResponse) as e:
        client.get("bills", session_year=2025, limit=1, offset=1, full=True)
    text = str(e.value)
    assert "full=true" in text and "400" in text
    assert KEY not in text and "nysenate.gov" not in text


def test_a_key_echoed_in_the_body_is_scrubbed(api):
    api.throttle = [FakeResponse(400, text=f"bad request key={KEY}")]
    client = apiclient.OpenLegislationAPIClient(FakeScraper(api))
    with pytest.raises(apiclient.BadAPIResponse) as e:
        client.get("bills", session_year=2025, limit=1, offset=1)
    assert KEY not in str(e.value)


def test_the_logged_url_carries_no_key(api):
    logged = []
    scraper = FakeScraper(api)
    scraper.info = lambda msg, *a: logged.append(msg)
    apiclient.OpenLegislationAPIClient(scraper).get(
        "bill", session_year=2025, bill_id="S1"
    )
    assert logged and all(KEY not in m for m in logged)


def test_requests_are_paced_to_at_most_ten_a_second(monkeypatch, api):
    clock = [100.0]
    monkeypatch.setattr(apiclient.time, "monotonic", lambda: clock[0])

    def sleep(s):
        clock[0] += s

    monkeypatch.setattr(apiclient.time, "sleep", sleep)
    stamps = []
    orig = api.get
    api.get = lambda url, *a, **k: (stamps.append(clock[0]), orig(url))[1]
    list(_scraper(api)._generate_bills("2025-2026"))
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert len(stamps) > 5 and min(gaps) >= 0.1
