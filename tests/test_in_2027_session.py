"""Indiana: the 125th General Assembly (2027) session and a scrape that is given no session.

The v110 Indiana probe (prod read 5417ca9) found the API listing "First Regular Session 125th General Assembly (2027)", which the
scraper's list lacked: gate A failed (check_session_list), no active session was found, and gate D ran the bill scraper with no session,
which the API answers with "Invalid Year ... got None". The label below is the one the probe saw. The dates are UNCONFIRMED (see the comment
in scrapers/in/__init__.py); these tests pin the shape, the flip and the scrape's handling of a missing session, not the dates.
"""
import datetime
import importlib
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.cli.update import check_session_list  # noqa: E402
from openstates.exceptions import CommandError  # noqa: E402

indiana = importlib.import_module("in")  # `in` is a keyword: no import statement
bills = importlib.import_module("in.bills")

LABEL_2027 = "First Regular Session 125th General Assembly (2027)"


def by_id():
    return {s["identifier"]: s for s in indiana.Indiana.legislative_sessions}


def site_list():
    """The names the API lists: every session of ours, plus the ones ignored (a superset, as the real list is)."""
    ours = [
        s["_scraped_name"]
        for s in indiana.Indiana.legislative_sessions
        if "_scraped_name" in s
    ]
    return ours + list(indiana.Indiana.ignored_scraped_sessions)


def test_the_2027_entry_is_the_sites_label_a_regular_session():
    new = by_id()["2027"]
    assert new["_scraped_name"] == LABEL_2027
    assert new["classification"] == "primary" and new["name"] == "2027 Regular Session"
    assert (
        new["start_date"] == indiana.SESSION_2027_START
        and new["start_date"] < new["end_date"]
    )


def test_the_session_check_accepts_the_list_with_2027(monkeypatch):
    monkeypatch.setattr(indiana.Indiana, "get_session_list", lambda self: site_list())
    # OPEN-1085 (Ramon 2026-12-16): 2027 is on now for pre-filed bills, on any day
    assert check_session_list(indiana.Indiana()) == {"2027"}


def test_the_session_check_fails_when_2027_is_unknown_as_it_did_in_the_probe(
    monkeypatch,
):
    listed = (
        site_list()
    )  # what the API lists, taken before the scraper loses its 2027 entry
    monkeypatch.setattr(indiana.Indiana, "get_session_list", lambda self: listed)
    monkeypatch.setattr(
        indiana.Indiana,
        "legislative_sessions",
        # 2026 is off now (OPEN-1085), so keep it active here: the old scraper's only active session
        [
            dict(s, active=True) if s["identifier"] == "2026" else s
            for s in indiana.Indiana.legislative_sessions
            if s["identifier"] != "2027"
        ],
    )
    with pytest.raises(CommandError, match="125th General Assembly"):
        check_session_list(indiana.Indiana())


@pytest.mark.parametrize(
    "today,active",
    [
        (datetime.date(2026, 11, 30), {"2027"}),
        (datetime.date(2027, 1, 3), {"2027"}),
        (datetime.date(2027, 1, 4), {"2027"}),
        (datetime.date(2027, 6, 1), {"2027"}),
    ],
)
def test_2027_is_the_only_active_session_on_every_day_from_now_on(
    monkeypatch, today, active
):
    class FakeDate(datetime.date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(datetime, "date", FakeDate)
    try:
        importlib.reload(indiana)
        got = {
            s["identifier"]
            for s in indiana.Indiana.legislative_sessions
            if s.get("active")
        }
    finally:
        monkeypatch.undo()
        importlib.reload(indiana)
    assert got == active


class Stop(Exception):
    pass


def scraper_with(sessions, monkeypatch):
    """An INBillScraper whose API client records the session it is asked about and then stops the scrape."""
    asked = []

    class FakeClient:
        root = "https://api.example"

        def __init__(self, scraper):
            pass

        def get_session_no(self, session):
            asked.append(session)
            raise Stop()

    monkeypatch.setattr(bills, "ApiClient", FakeClient)
    scraper = bills.INBillScraper(
        jurisdiction=mock.Mock(legislative_sessions=sessions), datadir="/tmp"
    )
    return scraper, asked


def test_a_scrape_with_no_session_uses_the_active_one_instead_of_asking_the_api_for_none(
    monkeypatch,
):
    scraper, asked = scraper_with(
        [
            {"identifier": "2025", "active": False},
            {"identifier": "2026", "active": True},
        ],
        monkeypatch,
    )
    for given in (None, ""):
        with pytest.raises(Stop):
            list(scraper.scrape(session=given))
    assert asked == ["2026", "2026"]


def test_the_newest_active_session_is_used_when_two_are_active(monkeypatch):
    scraper, asked = scraper_with(
        [
            {"identifier": "2026", "active": True},
            {"identifier": "2027", "active": True},
        ],
        monkeypatch,
    )
    with pytest.raises(Stop):
        list(scraper.scrape())
    assert asked == ["2027"]


def test_a_given_session_is_used_as_given(monkeypatch):
    scraper, asked = scraper_with([{"identifier": "2026", "active": True}], monkeypatch)
    with pytest.raises(Stop):
        list(scraper.scrape(session="2025"))
    assert asked == ["2025"]


def test_with_no_session_and_none_active_it_says_so_and_asks_the_api_nothing(
    monkeypatch,
):
    scraper, asked = scraper_with(
        [{"identifier": "2025", "active": False}], monkeypatch
    )
    with pytest.raises(ValueError, match="no active session"):
        list(scraper.scrape())
    assert asked == []
