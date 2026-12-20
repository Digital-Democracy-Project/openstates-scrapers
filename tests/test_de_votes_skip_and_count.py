"""OPEN-1775: Delaware's votes step skips and counts a votes page that never answers with JSON, instead of killing the run.

On 2026-12-20 the weekly run died 21 minutes in: the votes service answered something that was not JSON three times in about
25 s and the JSONDecodeError ended the whole scrape, loading nothing. Now: longer waits (4 attempts, 30 to 60 s apart), and a
page that still is not JSON is skipped, counted, logged with its bill, and named in the closing line "DE votes skipped: ...".
The bodies below are the real shapes a failing endpoint gives. The first group hands the retry helper an answer object
directly (so a 5xx status is only a label there); the last two tests go through the scraper's real scrapelib post(): a 200 with
an HTML page is retried and skipped, while a 5xx/4xx is raised by scrapelib as HTTPError before any decoding, which this change
does NOT alter.
"""
import json
import os
import sys
from unittest import mock

import pytest
from requests.exceptions import JSONDecodeError as RequestsJSONDecodeError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from de import bills as de_bills  # noqa: E402
from de.bills import DEBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

HTML_ERROR_PAGE = (
    b"<!DOCTYPE html><html><body><h1>Service Unavailable</h1></body></html>"
)
GOOD_LIST = {"Total": 1, "Data": [{"RollCallId": 77}]}
TRUNCATED = json.dumps(GOOD_LIST).encode()[:-6]

BAD_ANSWERS = {
    "html error page": (200, HTML_ERROR_PAGE),
    "empty body, status 503 (answer object only)": (503, b""),
    "truncated json": (200, TRUNCATED),
    "html page, status 500 (answer object only)": (500, HTML_ERROR_PAGE),
}


class Reply:
    def __init__(self, status_code, content):
        self.status_code = status_code
        self.content = content


def make_scraper(replies):
    """A scraper whose POSTs answer `replies` in order (the last one repeats); `calls` counts the requests made."""
    scraper = DEBillScraper(jurisdiction=mock.Mock(), datadir="/tmp")
    scraper.headers = {}
    scraper.timeout = 1
    scraper.skipped_votes = de_bills.collections.Counter()
    scraper.skipped_vote_bills = []
    scraper.calls = []

    def post(**kwargs):
        scraper.calls.append(kwargs["url"].rsplit("/", 1)[-1])
        i = min(len(scraper.calls), len(replies)) - 1
        return replies[i]

    scraper.post = post
    return scraper


def a_bill(identifier="HB 7"):
    return Bill(identifier=identifier, legislative_session="153", title="t")


@pytest.fixture(autouse=True)
def no_sleep():
    with mock.patch.object(de_bills.time, "sleep") as sleep:
        yield sleep


@pytest.mark.parametrize("status,body", BAD_ANSWERS.values(), ids=BAD_ANSWERS.keys())
def test_a_votes_list_that_never_answers_json_is_skipped_and_counted(
    status, body, no_sleep
):
    scraper = make_scraper([Reply(status, body)])

    votes = list(scraper.scrape_votes(a_bill("HB 7"), 1, "153"))

    assert votes == []
    assert len(scraper.calls) == de_bills.VOTES_RETRIES
    assert dict(scraper.skipped_votes) == {"votes list not JSON": 1}
    assert scraper.skipped_vote_bills == ["HB 7"]


def test_the_waits_between_votes_tries_are_the_long_ones():
    scraper = make_scraper([Reply(200, HTML_ERROR_PAGE)])
    with mock.patch.object(de_bills.random, "uniform", return_value=42) as uniform:
        list(scraper.scrape_votes(a_bill(), 1, "153"))
    assert uniform.call_args_list == [
        mock.call(de_bills.VOTES_WAIT_MIN_SECONDS, de_bills.VOTES_WAIT_MAX_SECONDS)
    ] * (de_bills.VOTES_RETRIES - 1)
    assert de_bills.VOTES_WAIT_MIN_SECONDS >= 30
    assert de_bills.VOTES_RETRIES >= 4


def test_a_votes_list_that_recovers_on_a_later_try_is_not_skipped():
    scraper = make_scraper(
        [Reply(200, HTML_ERROR_PAGE), Reply(200, HTML_ERROR_PAGE), Reply(200, b"{}")]
    )
    scraper.scrape_vote = lambda bill, vote_id, session: iter(())
    # {} has no "Total" key: use a real empty-list answer instead
    scraper.post = lambda **kw: (
        scraper.calls.append(1)
        or [
            Reply(200, HTML_ERROR_PAGE),
            Reply(200, HTML_ERROR_PAGE),
            Reply(200, json.dumps({"Total": 0, "Data": []}).encode()),
        ][len(scraper.calls) - 1]
    )

    assert list(scraper.scrape_votes(a_bill(), 1, "153")) == []
    assert len(scraper.calls) == 3
    assert not scraper.skipped_votes


def test_an_empty_200_is_a_bill_with_no_votes_not_a_skip():
    scraper = make_scraper([Reply(200, b"")])
    assert list(scraper.scrape_votes(a_bill(), 1, "153")) == []
    assert len(scraper.calls) == 1
    assert not scraper.skipped_votes


def test_a_roll_call_that_never_answers_json_is_skipped_and_counted():
    scraper = make_scraper([Reply(200, HTML_ERROR_PAGE)])
    assert list(scraper.scrape_vote(a_bill("SB 3"), 77, "153")) == []
    assert len(scraper.calls) == de_bills.VOTES_RETRIES
    assert dict(scraper.skipped_votes) == {"roll call not JSON": 1}
    assert scraper.skipped_vote_bills == ["SB 3"]


def test_the_votes_list_is_still_fetched_when_the_roll_call_lists_are_fine():
    """A good list followed by a bad roll call skips only that roll call and finishes the bill's other work."""
    scraper = make_scraper(
        [Reply(200, json.dumps(GOOD_LIST).encode()), Reply(200, HTML_ERROR_PAGE)]
    )
    assert list(scraper.scrape_votes(a_bill("HB 9"), 1, "153")) == []
    assert dict(scraper.skipped_votes) == {"roll call not JSON": 1}


def test_other_requests_keep_the_short_waits_and_still_raise():
    scraper = make_scraper([Reply(200, HTML_ERROR_PAGE)])
    request = lambda: scraper.post(url="x/actions")  # noqa: E731
    with mock.patch.object(de_bills.random, "uniform", return_value=7) as uniform:
        with pytest.raises((RequestsJSONDecodeError, json.JSONDecodeError)):
            scraper.decode_and_retry_request("scrape_actions", request)
    assert uniform.call_args_list == [mock.call(5, 10)] * 2
    assert len(scraper.calls) == 3


def run_scrape(scraper, skipped_bills):
    """scrape() over one list row whose bill gets `skipped_bills` skipped; returns the run's log lines."""
    scraper.scrape_legislators = lambda session: None
    scraper.init_asp = lambda: None
    scraper.list_rows = lambda *a: iter(
        [{"LegislationDisplayCode": "HB 1", "LegislationId": 1}]
    )

    def scrape_bill(row, session):
        for b in skipped_bills:
            scraper.skip_votes_page(b, "votes list not JSON")
        return iter(())

    scraper.scrape_bill = scrape_bill
    lines = []
    scraper.info = lambda msg, *a: lines.append(msg % a if a else msg)
    list(scraper.scrape(session="153"))
    return lines


def test_the_closing_line_names_the_count_and_the_bills():
    lines = run_scrape(make_scraper([]), ["HB 2", "SB 9", "HB 2"])
    assert lines[-1] == (
        "DE votes skipped: {'votes list not JSON': 3} bills=['HB 2', 'SB 9']"
    )


def test_the_closing_line_says_none_when_nothing_was_skipped():
    assert run_scrape(make_scraper([]), [])[-1] == "DE votes skipped: none bills=[]"


def test_counts_are_per_scrape_not_carried_over():
    scraper = make_scraper([])
    run_scrape(scraper, ["HB 2"])
    assert run_scrape(scraper, [])[-1] == "DE votes skipped: none bills=[]"


def _real_post_scraper(status, body):
    """The scraper's real scrapelib post(), with only the network adapter replaced by an answer of `status` and `body`."""
    import requests

    scraper = DEBillScraper(jurisdiction=mock.Mock(), datadir="/tmp")
    scraper.headers = {}
    scraper.timeout = 1
    scraper.retry_attempts = 0
    scraper.requests_per_minute = 0
    scraper.skipped_votes = de_bills.collections.Counter()
    scraper.skipped_vote_bills = []
    sent = []

    def send(request, **kwargs):
        sent.append(1)
        resp = requests.Response()
        resp.status_code = status
        resp._content = body
        resp.url = request.url
        resp.request = request
        return resp

    return scraper, sent, send


def test_through_the_real_post_a_200_html_page_is_retried_then_skipped():
    scraper, sent, send = _real_post_scraper(200, HTML_ERROR_PAGE)
    with mock.patch("requests.adapters.HTTPAdapter.send", side_effect=send):
        assert list(scraper.scrape_votes(a_bill("HB 5"), 1, "153")) == []
    assert len(sent) == de_bills.VOTES_RETRIES
    assert dict(scraper.skipped_votes) == {"votes list not JSON": 1}


def test_through_the_real_post_a_503_is_a_http_error_not_a_skip():
    """Not changed by OPEN-1775: scrapelib raises for 4xx/5xx before any JSON decoding (see the PR's note for Ramon)."""
    import scrapelib

    scraper, sent, send = _real_post_scraper(503, HTML_ERROR_PAGE)
    with mock.patch("requests.adapters.HTTPAdapter.send", side_effect=send):
        with pytest.raises(scrapelib.HTTPError):
            list(scraper.scrape_votes(a_bill("HB 5"), 1, "153"))
    assert not scraper.skipped_votes
