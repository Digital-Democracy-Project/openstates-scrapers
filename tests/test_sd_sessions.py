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
    # OPEN-659: 2027 is collected from now (prefiled bills); 2026 stays active until 2027 starts, then 2027 alone
    started = date.today() >= date.fromisoformat(sd.SESSION_2027_START)
    assert active == ({"2027"} if started else {"2026", "2027"})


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
    # OPEN-1016 changes no date of any other session (2026's start and end are OPEN-1059's)
    old = by_id["2026"]
    assert (old["start_date"], old["end_date"]) == ("2026-01-13", "2026-03-30")
    assert len(by_id) == len(sd.SouthDakota.legislative_sessions)
    # OPEN-659: 2027 is always active; 2026 is active only until 2027 starts
    assert new["active"] is True
    assert old["active"] is (not sd.SESSION_2027_STARTED)


def test_the_bill_scraper_knows_the_2027_session_id():
    # the scraper looks the legislature's SessionId up by identifier; 174 is 2027's in the list
    from sd.bills import SESSION_IDS

    assert SESSION_IDS["2027"] == "174"


@pytest.mark.parametrize(
    "today,active",
    [
        (date(2026, 11, 29), {"2026", "2027"}),
        (date(2027, 1, 11), {"2026", "2027"}),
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


# --- OPEN-1059: every start date is the legislature's own --------------------------------


def _list_start_dates():
    """{scraper identifier: StartDate} from the saved Sessions list, for the sessions the scraper carries (2009 on)."""
    with open(FIXTURE) as f:
        rows = json.load(f)
    # the list's own "Year" is the identifier get_session_list() returns ("2021r", "2021i", "2025s")
    out = {
        row["Year"].strip(): row["StartDate"][:10]
        for row in rows
        if int(row["Year"][0:4]) > 2008
    }
    return out


def test_every_start_date_is_the_start_date_in_the_legislatures_list():
    ours = {
        s["identifier"]: s["start_date"] for s in sd.SouthDakota.legislative_sessions
    }
    theirs = _list_start_dates()

    # 26 of the list's 44: get_session_list() keeps only sessions from 2009 on (Year > 2008); the other 18 are 1997-2008
    assert len(theirs) == 26
    assert set(ours) == set(theirs)
    assert {i: d for i, d in ours.items() if d != theirs[i]} == {}


@pytest.mark.parametrize(
    "ident,start",
    [
        ("2015", "2015-01-14"),
        ("2021r", "2021-11-08"),
        ("2021i", "2021-11-09"),
        ("2025s", "2025-09-23"),
        ("2026", "2026-01-13"),
    ],
)
def test_the_five_corrected_start_dates(ident, start):
    by_id = {s["identifier"]: s for s in sd.SouthDakota.legislative_sessions}
    assert by_id[ident]["start_date"] == start


def test_no_session_ends_before_it_starts():
    bad = [
        s["identifier"]
        for s in sd.SouthDakota.legislative_sessions
        if s["end_date"] < s["start_date"]
    ]
    assert bad == []


def test_the_end_dates_that_are_confirmed_and_those_left_as_before():
    # the list has no end dates; the 2021 specials' ends are still unconfirmed and left as they were
    by_id = {s["identifier"]: s for s in sd.SouthDakota.legislative_sessions}
    assert by_id["2021r"]["end_date"] == "2021-11-09"
    assert by_id["2021i"]["end_date"] == "2021-11-11"
    # OPEN-1059 (2026-12-10), each from the legislature's own calendar or press release (see scrapers/sd)
    assert by_id["2025s"]["end_date"] == "2025-09-23"  # one legislative day
    assert by_id["2026"]["end_date"] == "2026-03-30"  # veto day, legislative day 38
    assert by_id["2027"]["end_date"] == "2027-03-31"  # veto day, legislative day 38
