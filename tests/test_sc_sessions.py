"""OPEN-1009: South Carolina's session check accepts the list scstatehouse.gov serves now.

billsearch.php (the page get_session_list reads) added "127 - (2027-2028)" to its session menu;
the scraper's legislative_sessions did not know it, so check_session_list() raised and the 2026-11-29
probe found no session. The fixture is that menu as saved on 2026-11-29 (the OPEN-983 read), cut
to the <select> the scraper reads.

127's start and end dates are NOT confirmed by a legislature page we hold (see the comment in
scrapers/sc/__init__.py); this test pins the entry's shape and the session check, not the dates.
"""
import datetime
import importlib
import os
import sys
from datetime import date

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import sc  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402
from openstates.exceptions import CommandError  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "sc_open1009", "billsearch.html"
)


class _FakeResponse:
    def __init__(self, text):
        self.text = text


@pytest.fixture
def saved_list(monkeypatch):
    with open(FIXTURE, encoding="utf-8") as f:
        page = f.read()
    monkeypatch.setattr(requests, "get", lambda url, **kw: _FakeResponse(page))


def test_the_saved_list_names_session_127(saved_list):
    scraped = sc.SouthCarolina().get_session_list()
    assert scraped[:2] == ["127 - (2027-2028)", "126 - (2025-2026)"]


def test_session_check_accepts_the_list_with_127(saved_list):
    active = check_session_list(sc.SouthCarolina())
    # OPEN-1691: 127 is active from its pre-filing; 126 stays active until 127's start date, then goes off
    started = date.today() >= date.fromisoformat(sc.SESSION_127_START)
    assert active == ({"2027-2028"} if started else {"2025-2026", "2027-2028"})


def test_session_check_rejects_the_list_when_127_is_unknown(saved_list, monkeypatch):
    # the scraper as it was before OPEN-1009
    monkeypatch.setattr(
        sc.SouthCarolina,
        "legislative_sessions",
        [
            s
            for s in sc.SouthCarolina.legislative_sessions
            if s["_scraped_name"] != "127 - (2027-2028)"
        ],
    )
    with pytest.raises(CommandError, match=r"127 - \(2027-2028\)"):
        check_session_list(sc.SouthCarolina())


def test_session_127_is_a_regular_session_and_126_is_unchanged():
    by_id = {s["identifier"]: s for s in sc.SouthCarolina.legislative_sessions}
    new = by_id["2027-2028"]
    assert new["_scraped_name"] == "127 - (2027-2028)"
    assert new["classification"] == "primary"
    assert new["name"] == "2027-2028 Regular Session"
    assert new["start_date"] == sc.SESSION_127_START
    assert new["start_date"] < new["end_date"]
    # OPEN-1009 changes no date of 2025-2026
    old = by_id["2025-2026"]
    assert (old["start_date"], old["end_date"]) == ("2025-01-14", "2025-05-08")
    # OPEN-1691: 127 is always active; 126 is active only until 127's start date
    assert new["active"] is True
    assert old["active"] is (not sc.SESSION_127_STARTED)
    # the start date still decides "not started" in api-v3 and the broker's auto-poll
    assert new["start_date"] == "2027-01-12"


@pytest.mark.parametrize(
    "today,active",
    [
        (date(2026, 11, 29), {"2025-2026", "2027-2028"}),
        (date(2026, 12, 14), {"2025-2026", "2027-2028"}),
        (date(2027, 1, 11), {"2025-2026", "2027-2028"}),
        (date(2027, 1, 12), {"2027-2028"}),
    ],
)
def test_127_is_active_from_its_pre_filing_and_126_goes_off_on_its_start_date(
    monkeypatch, today, active
):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(datetime, "date", FakeDate)
    try:
        importlib.reload(sc)
        got = {
            s["identifier"]
            for s in sc.SouthCarolina.legislative_sessions
            if s.get("active")
        }
    finally:
        monkeypatch.undo()
        importlib.reload(sc)
    assert got == active
