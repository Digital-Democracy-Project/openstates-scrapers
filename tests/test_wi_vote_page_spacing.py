"""OPEN-1191: Wisconsin's vote pages are requested at least 10 s apart; bill and index pages are not slowed.

The 12-01 and 12-02 cloud probes got 429 on the first vote page when the scraper's requests were 1 to 2 s apart, and
200 for 8 distinct vote pages fetched 8 to 10 s apart (prod notes 967e6fb, ca7bfb6). A fake clock and a sleep recorder
stand in for time: nothing waits and nothing is requested.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import scrapelib  # noqa: E402
import wi  # noqa: E402
from openstates.scrape import VoteEvent  # noqa: E402
from wi.bills import VOTE_PAGE_GAP_SECONDS, WIBillScraper  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def make(monkeypatch):
    scraper = WIBillScraper(wi.Wisconsin(), "/tmp/wi-vote-spacing-test")
    clock, sleeps = Clock(), []

    def sleep(seconds):
        sleeps.append(seconds)
        clock.now += seconds

    scraper._clock, scraper._sleep = clock, sleep
    monkeypatch.setattr(
        scrapelib.Scraper,
        "get",
        lambda self, url, *a, **k: types.SimpleNamespace(text="", content=b""),
    )
    return scraper, clock, sleeps


def test_the_gap_is_ten_seconds():
    assert VOTE_PAGE_GAP_SECONDS == 10


def test_the_first_vote_page_does_not_wait(monkeypatch):
    scraper, _, sleeps = make(monkeypatch)
    scraper.get_vote_page("https://docs.legis.wisconsin.gov/document/votes/2025/av0001")
    assert sleeps == []


def test_consecutive_vote_pages_start_ten_seconds_apart(monkeypatch):
    scraper, clock, sleeps = make(monkeypatch)
    starts = []
    for n in range(4):
        scraper.get_vote_page(
            f"https://docs.legis.wisconsin.gov/document/votes/2025/av000{n}"
        )
        starts.append(clock.now)
    assert sleeps == [10, 10, 10]
    assert [b - a for a, b in zip(starts, starts[1:])] == [10, 10, 10]


def test_time_spent_on_other_requests_counts_toward_the_gap(monkeypatch):
    scraper, clock, sleeps = make(monkeypatch)
    scraper.get_vote_page("https://docs.legis.wisconsin.gov/document/votes/2025/av0001")
    clock.now += 7  # bill pages and the redirect took 7 s
    scraper.get_vote_page("https://docs.legis.wisconsin.gov/document/votes/2025/av0002")
    assert sleeps == [3]
    clock.now += 25  # more than the gap has passed: no wait
    scraper.get_vote_page("https://docs.legis.wisconsin.gov/document/votes/2025/av0003")
    assert sleeps == [3]


def test_bill_and_index_pages_are_not_slowed_by_the_gap(monkeypatch):
    scraper, _, sleeps = make(monkeypatch)
    scraper.get_vote_page("https://docs.legis.wisconsin.gov/document/votes/2025/av0001")
    for n in range(5):
        scraper.get(f"https://docs.legis.wisconsin.gov/2025/proposals/ab{n}")
    assert sleeps == []


def vote():
    return VoteEvent(
        chamber="lower",
        start_date="2025-01-01",
        motion_text="m",
        result="pass",
        classification="passage",
        legislative_session="2025",
        bill="AB 1",
    )


def test_both_chambers_read_their_vote_pages_through_the_gap(monkeypatch):
    scraper, _, sleeps = make(monkeypatch)
    seen = []
    monkeypatch.setattr(
        scraper,
        "get_vote_page",
        lambda url: seen.append(url)
        or (_ for _ in ()).throw(
            scrapelib.HTTPError(
                types.SimpleNamespace(status_code=404, url=url, text="")
            )
        ),
    )
    scraper.warning = lambda *a: None
    scraper.add_house_votes(
        vote(), "https://docs.legis.wisconsin.gov/document/votes/2025/av0001"
    )
    scraper.add_senate_votes(
        vote(), "https://docs.legis.wisconsin.gov/document/votes/2025/sv0001"
    )
    assert len(seen) == 2


def test_a_refused_vote_page_still_raises(monkeypatch):
    scraper, _, _ = make(monkeypatch)

    def refused(self, url, *a, **k):
        raise scrapelib.HTTPError(
            types.SimpleNamespace(status_code=429, url=url, text="")
        )

    monkeypatch.setattr(scrapelib.Scraper, "get", refused)
    import pytest

    with pytest.raises(ValueError, match="refused"):
        scraper.add_house_votes(
            vote(), "https://docs.legis.wisconsin.gov/document/votes/2025/av0001"
        )
