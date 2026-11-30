"""OPEN-1032: Arkansas's session check accepts the list arkleg.state.ar.us serves now.

arkleg.state.ar.us/Bills/Search (the page get_session_list reads) lists "Regular Session, 2027" (prod
probe report e1ca2c4, 2026-11-30: gate A "Session(s) Regular Session, 2027 were reported by
Arkansas.get_session_list() but were not found"); the scraper's legislative_sessions did not know it, so
check_session_list() raised and the dry scrape found no session.

No saved copy of the page is in the repo. The list used here is built from the names the scraper already
knows (its legislative_sessions and ignored_scraped_sessions) plus the one name the probe reported; that
is stated, not a saved page. 2027's start and end dates are NOT confirmed by a page we hold (see
scrapers/ar/__init__.py); this test pins the entry's shape and the session check, not the dates.
"""
import datetime
import importlib
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ar  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402
from openstates.exceptions import CommandError  # noqa: E402

REPORTED = "Regular Session, 2027"


class _Label:
    def __init__(self, text):
        self.text = text

    def text_content(self):
        return self.text


def known_names():
    state = ar.Arkansas
    return [s["_scraped_name"] for s in state.legislative_sessions] + list(
        state.ignored_scraped_sessions
    )


@pytest.fixture
def served_list(monkeypatch):
    names = [n for n in known_names() if n != REPORTED] + [REPORTED]
    monkeypatch.setattr(ar, "url_xpath", lambda url, xpath: [_Label(n) for n in names])


def test_the_served_list_names_the_2027_session(served_list):
    assert REPORTED in ar.Arkansas().get_session_list()


def test_session_check_accepts_the_list_with_2027(served_list):
    active = check_session_list(ar.Arkansas())
    # OPEN-1114: 2027 is active now (pre-filed rows); 2026S1 stays beside it until 2027 starts
    started = date.today() >= date.fromisoformat(ar.SESSION_2027_START)
    assert active == ({"2027"} if started else {"2026S1", "2027"})


def test_session_check_rejects_the_list_when_2027_is_unknown(served_list, monkeypatch):
    # the scraper as it was before OPEN-1032
    monkeypatch.setattr(
        ar.Arkansas,
        "legislative_sessions",
        [s for s in ar.Arkansas.legislative_sessions if s["identifier"] != "2027"],
    )
    with pytest.raises(CommandError, match=r"Regular Session, 2027"):
        check_session_list(ar.Arkansas())


def test_2027_is_a_regular_session_entry_shaped_like_its_neighbours():
    by_id = {s["identifier"]: s for s in ar.Arkansas.legislative_sessions}
    new, regular_2025 = by_id["2027"], by_id["2025"]
    assert new["_scraped_name"] == REPORTED
    assert new["classification"] == regular_2025["classification"] == "primary"
    assert new["name"] == "2027 Regular Session"
    assert new["start_date"] == ar.SESSION_2027_START
    assert new["start_date"] < new["end_date"]
    # the regular sessions of 2023 and 2025 opened on the second Monday of January
    for opened in (by_id["2023"]["start_date"], regular_2025["start_date"]):
        d = date.fromisoformat(opened)
        assert d.weekday() == 0 and 8 <= d.day <= 14
    d = date.fromisoformat(new["start_date"])
    assert d.weekday() == 0 and 8 <= d.day <= 14
    # OPEN-1032 changes no date of any other session
    assert (regular_2025["start_date"], regular_2025["end_date"]) == (
        "2025-01-13",
        "2025-04-11",
    )
    assert len({s["identifier"] for s in ar.Arkansas.legislative_sessions}) == len(
        ar.Arkansas.legislative_sessions
    )
    # 2027 is always active (OPEN-1114); 2026S1 only until 2027 starts
    assert [
        s["identifier"] for s in ar.Arkansas.legislative_sessions if s.get("active")
    ] in (
        ["2026S1", "2027"],
        ["2027"],
    )


@pytest.mark.parametrize(
    "today,active",
    [
        (date(2026, 11, 30), {"2026S1", "2027"}),
        (date(2027, 1, 10), {"2026S1", "2027"}),
        (date(2027, 1, 11), {"2027"}),
    ],
)
def test_2027_is_active_from_pre_filing_and_2026S1_drops_on_the_start_date(
    monkeypatch, today, active
):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(datetime, "date", FakeDate)
    try:
        importlib.reload(ar)
        got = {
            s["identifier"] for s in ar.Arkansas.legislative_sessions if s.get("active")
        }
    finally:
        monkeypatch.undo()
        importlib.reload(ar)
    assert got == active


def test_bill_scraper_keeps_2027R_rows_when_scraping_2027():
    # the rows named in the prod report are tagged 2027R; scraping session "2027" must match them
    from ar.common import get_slug_for_session

    assert get_slug_for_session("2027") == "2027R"
    assert get_slug_for_session("2026S1") == "2026S1"
