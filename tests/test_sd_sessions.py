"""OPEN-1016: South Dakota's session check accepts the list sdlegislature.gov serves now.

https://sdlegislature.gov/api/Sessions/ (the page get_session_list reads) has listed the 2027
session (SessionId 174, "One Hundred-Second", StartDate 2027-01-12, not special) since
2026-11-05; the scraper's legislative_sessions did not know it, so check_session_list() raised.
The fixture is that list as saved on 2026-11-29 (the OPEN-996 read, 44 entries).

2027's END date is NOT confirmed by a page we hold (see the comment in scrapers/sd/__init__.py);
this test pins the entry's shape, the start date from the list and the session check, not the end.
"""
import datetime
import importlib
import json
import os
import sys
from datetime import date

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import sd  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402
from openstates.exceptions import CommandError  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "sd_open1016", "sessions.json"
)


class _FakeResponse:
    def __init__(self, content):
        self.content = content


@pytest.fixture
def saved_list(monkeypatch):
    with open(FIXTURE, "rb") as f:
        body = f.read()
    monkeypatch.setattr(requests, "get", lambda url, **kw: _FakeResponse(body))


def test_the_saved_list_names_session_2027(saved_list):
    scraped = sd.SouthDakota().get_session_list()
    assert scraped[:2] == ["2027", "2026"]


def test_session_check_accepts_the_list_with_2027(saved_list):
    active = check_session_list(sd.SouthDakota())
    # 2026 stays the active session until 2027 starts, then 2027 takes over
    started = date.today() >= date.fromisoformat(sd.SESSION_2027_START)
    assert active == ({"2027"} if started else {"2026"})


def test_session_check_rejects_the_list_when_2027_is_unknown(saved_list, monkeypatch):
    # the scraper as it was before OPEN-1016
    monkeypatch.setattr(
        sd.SouthDakota,
        "legislative_sessions",
        [s for s in sd.SouthDakota.legislative_sessions if s["identifier"] != "2027"],
    )
    with pytest.raises(CommandError, match=r"2027"):
        check_session_list(sd.SouthDakota())


def test_2027_is_a_regular_session_starting_on_the_legislatures_date():
    with open(FIXTURE, encoding="utf-8") as f:
        row = next(r for r in json.load(f) if r["SessionId"] == 174)
    assert row["SpecialSession"] is False
    by_id = {s["identifier"]: s for s in sd.SouthDakota.legislative_sessions}
    new = by_id["2027"]
    assert new["_scraped_name"] == "2027" == row["Year"]
    assert new["classification"] == "primary"
    assert new["name"] == "2027 Regular Session"
    # the start is the list's own StartDate (a date, the offset is the legislature's time zone)
    assert new["start_date"] == row["StartDate"][:10] == sd.SESSION_2027_START
    assert new["start_date"] < new["end_date"]
    # OPEN-1016 changes no date of any other session (2026's are as before)
    old = by_id["2026"]
    assert (old["start_date"], old["end_date"]) == ("2026-01-14", "2026-03-31")
    assert len(by_id) == len(sd.SouthDakota.legislative_sessions)
    # exactly one of the two is active at a time
    assert old["active"] != new["active"]


def test_the_bill_scraper_knows_the_2027_session_id():
    # the scraper looks the legislature's SessionId up by identifier; 174 is 2027's in the list
    from sd.bills import SESSION_IDS

    assert SESSION_IDS["2027"] == "174"


@pytest.mark.parametrize(
    "today,active",
    [
        (date(2026, 11, 29), {"2026"}),
        (date(2027, 1, 11), {"2026"}),
        (date(2027, 1, 12), {"2027"}),
    ],
)
def test_2027_takes_over_as_the_active_session_on_its_start_date(
    monkeypatch, today, active
):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(datetime, "date", FakeDate)
    try:
        importlib.reload(sd)
        got = {
            s["identifier"]
            for s in sd.SouthDakota.legislative_sessions
            if s.get("active")
        }
    finally:
        monkeypatch.undo()
        importlib.reload(sd)
    assert got == active
