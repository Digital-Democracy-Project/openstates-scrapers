"""OPEN-1199: North Dakota's roll-call and member pages are read through the scraper's own client.

The probe's recorded layer (`--record-responses`, OPEN-1107) wraps the scraper's `request`; the bill-actions pages
(the roll calls) and the member pages were read with a bare `requests.get`, so it saved none of them. These tests pin
that every page of the bills scrape goes through the scraper, and that the read itself is unchanged: one GET at full
speed, an error page returned like any other, the scraper's settings put back.
"""
import os
import sys

import pytest
from spatula import URL

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nd import bills as nd_bills  # noqa: E402
from nd.bills import BillList, fetch_page  # noqa: E402

ACTIONS_URL = "https://ndlegis.gov/assembly/69-2025/regular/bill-actions/ba1001.html"
MEMBER_URLS = {
    "yes": "https://ndlegis.gov/biography/ann-example",
    "no": "https://ndlegis.gov/biography/bob-sample",
    "absent": "https://ndlegis.gov/biography/cy-missing",  # its page is a 404 with no heading
}
ACTIONS_HTML = f"""<html><body><table><tr><td></td><td></td><td>Second reading, passed, yeas 1 nays 1</td></tr>
<tr><td><div id="vote-modal-202501H01001" aria-labelledby="vote-modal"><div class="modal-dialog"><div class="modal-content">
<h5 class="modal-title">Final Passage</h5>
<div class="modal-body"><span class="float-right">02/03/2025 10:15 AM</span><span class="bold">Passed in House</span>
<div><h6>1 Yeas</h6><a href="{MEMBER_URLS['yes']}">Ann Example</a></div>
<div><h6>1 Nays</h6><a href="{MEMBER_URLS['no']}">Bob Sample</a></div>
<div><h6>1 Absent</h6><a href="{MEMBER_URLS['absent']}">Cy Missing</a></div>
</div></div></div></div></td></tr></table></body></html>"""
BIO_HTML = {
    MEMBER_URLS["yes"]: "<html><body><h1>Representative Ann Example</h1></body></html>",
    MEMBER_URLS["no"]: "<html><body><h1>Senator Bob Sample</h1></body></html>",
    MEMBER_URLS[
        "absent"
    ]: "<html><body></body></html>",  # no <h1>: the name is read from the address
}
BILLS_JSON = {
    "bills": {
        "HB 1001": {
            "name": "HB 1001",
            "title": "A test bill",
            "chamber": "House",
            "url": "https://ndlegis.gov/assembly/69-2025/regular/bill-overview/bo1001.html",
            "summary": "",
            "session_id": "202501",
            "sponsors": [],
            "actions": [],
            "versions": [],
        }
    }
}


class Resp:
    def __init__(self, content=b"", payload=None):
        self.content = content
        self._payload = payload

    def json(self):
        return self._payload


class StubScraper:
    """What the scrape needs of a scraper: `get` and the three scrapelib settings. Every call is noted with the
    settings in force while it ran."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []
        self.requests_per_minute = 5
        self.retry_attempts = 6
        self.raise_errors = True

    def get(self, url, **kwargs):
        self.calls.append(
            (url, self.requests_per_minute, self.retry_attempts, self.raise_errors)
        )
        body = self.pages[url]
        if isinstance(body, Exception):
            raise body
        return Resp(content=body if isinstance(body, bytes) else body.encode())


@pytest.fixture(autouse=True)
def fresh_member_cache():
    """The module must not make a request of its own any more, and the members cache (a class attribute) starts empty."""
    assert not hasattr(nd_bills, "requests")
    BillList.members_cache.clear()
    yield
    BillList.members_cache.clear()


def make_list(stub):
    pages = {ACTIONS_URL: ACTIONS_HTML, **BIO_HTML}
    stub.pages.update(pages)
    bill_list = BillList(
        {"session": "69th", "assembly": "69-2025", "site_session_id": "202501"},
        scraper=stub,
    )
    bill_list.source = URL(
        bill_list.source
    )  # spatula turns the string into this before it reads the page
    bill_list.response = Resp(payload=BILLS_JSON)
    return bill_list


def test_fetch_page_reads_through_the_scraper_once_at_full_speed():
    stub = StubScraper({ACTIONS_URL: b"<html></html>"})
    assert fetch_page(stub, ACTIONS_URL) == b"<html></html>"
    # one GET, no throttle, no retry, no raise while it ran
    assert stub.calls == [(ACTIONS_URL, 0, 0, False)]
    # and the scraper's own settings are back afterwards
    assert (stub.requests_per_minute, stub.retry_attempts, stub.raise_errors) == (
        5,
        6,
        True,
    )


def test_fetch_page_puts_the_settings_back_when_the_request_fails():
    stub = StubScraper({ACTIONS_URL: ConnectionError("down")})
    with pytest.raises(ConnectionError):
        fetch_page(stub, ACTIONS_URL)
    assert (stub.requests_per_minute, stub.retry_attempts, stub.raise_errors) == (
        5,
        6,
        True,
    )


def test_every_page_of_a_bill_is_read_through_the_scraper_and_the_votes_are_unchanged():
    stub = StubScraper({})
    items = list(make_list(stub).process_page())
    bills = [i for i in items if i.__class__.__name__ == "Bill"]
    votes = [i for i in items if i.__class__.__name__ == "VoteEvent"]
    assert [b.identifier for b in bills] == ["HB 1001"]
    # the roll-call page and the three member pages, each once, in the order the scrape reads them
    assert [c[0] for c in stub.calls] == [ACTIONS_URL, *MEMBER_URLS.values()]
    assert all(c[1:] == (0, 0, False) for c in stub.calls)
    assert len(votes) == 1
    vote = votes[0]
    assert vote.dedupe_key == f"{ACTIONS_URL}#vote-modal-202501H01001"
    assert (vote.result, vote.motion_text) == (
        "pass",
        "Motion for Final Passage on HB 1001",
    )
    assert '"identifier": "HB 1001"' in vote.bill  # the vote is on this bill
    assert '"classification": "lower"' in vote.as_dict()["organization"]  # the House
    assert {c["option"]: c["value"] for c in vote.counts} == {
        "yes": 1,
        "no": 1,
        "other": 1,
    }
    # names: titles stripped; the page without a heading is read from its address (it must not raise)
    names = {(v["option"], v["voter_name"]) for v in vote.votes}
    assert names == {
        ("yes", "Ann Example"),
        ("no", "Bob Sample"),
        ("other", "Cy Missing"),
    }


def test_a_member_page_is_read_once_per_run():
    stub = StubScraper({})
    bill_list = make_list(stub)
    first = bill_list.get_voter_name_from_url_request(MEMBER_URLS["yes"])
    second = bill_list.get_voter_name_from_url_request(MEMBER_URLS["yes"])
    assert first == second == "Ann Example"
    assert [c[0] for c in stub.calls] == [MEMBER_URLS["yes"]]


def test_the_session_scrape_reads_the_bill_list_and_its_pages_through_itself(
    monkeypatch, tmp_path
):
    seen = {}

    def fake_do_scrape(self, scraper=None):
        seen["list_scraper"] = scraper
        seen["page_scraper"] = self.scraper
        seen["list_retries"] = scraper.retry_attempts
        return iter(())

    monkeypatch.setattr(BillList, "do_scrape", fake_do_scrape)

    class Jurisdiction:
        legislative_sessions = [
            {"identifier": "69th", "start_date": "2025-01-07", "extras": {}}
        ]

    scraper = nd_bills.NDBillScraper(Jurisdiction(), str(tmp_path))
    list(scraper.scrape(session="69th"))
    assert seen["list_scraper"] is scraper and seen["page_scraper"] is scraper
    # the list was read by spatula's own client, which never retried: still one attempt (the state's 6 retries of
    # 30 s would be new volume and timing on a failure)
    assert seen["list_retries"] == 0


def test_fetch_page_without_a_scraper_fails_clearly():
    with pytest.raises(ValueError, match="needs the scraper"):
        fetch_page(None, ACTIONS_URL)
