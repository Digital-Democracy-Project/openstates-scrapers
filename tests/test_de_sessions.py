"""OPEN-1033: Delaware's session check accepts the list legis.delaware.gov serves now.

legis.delaware.gov (the page get_session_list reads: the billSearchGARefiner menu) lists "2026 - 2028
(GA 154)" (prod probe report e1ca2c4, 2026-11-30: gate A "Session(s) 2026 - 2028 (GA 154) were reported
by Delaware.get_session_list() but were not found"); the scraper's legislative_sessions did not know it,
so check_session_list() raised and the dry scrape found no session.

No saved copy of the page is in the repo. The menu used here is built from the names the scraper already
knows (its legislative_sessions and ignored_scraped_sessions) plus the one name the probe reported; that is
stated, not a saved page. GA 154's start and end dates are NOT confirmed by a page we hold (see
scrapers/de/__init__.py); this test pins the entry's shape and the session check, not the dates.
"""
import datetime
import importlib
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import de  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402
from openstates.exceptions import CommandError  # noqa: E402

REPORTED = "2026 - 2028 (GA 154)"


class _FakeResponse:
    def __init__(self, content):
        self.content = content


def known_names():
    state = de.Delaware
    return [s["_scraped_name"] for s in state.legislative_sessions] + list(
        state.ignored_scraped_sessions
    )


@pytest.fixture
def served_menu(monkeypatch):
    names = [n for n in known_names() if n != REPORTED] + [REPORTED]
    html = (
        '<html><body><select id="billSearchGARefiner"><option> </option>'
        + "".join(f"<option>{n}</option>" for n in names)
        + "</select></body></html>"
    )
    monkeypatch.setattr(
        de.checked_requests, "get", lambda url, **kw: _FakeResponse(html.encode())
    )


def test_the_served_menu_names_ga_154(served_menu):
    assert REPORTED in de.Delaware().get_session_list()


def test_session_check_accepts_the_menu_with_ga_154(served_menu):
    active = check_session_list(de.Delaware())
    # OPEN-659: GA 154 is collected from now (prefiled bills); GA 153 stays active until GA 154 starts, then 154 alone
    started = date.today() >= date.fromisoformat(de.GA154_START)
    assert active == ({"154"} if started else {"153", "154"})


def test_session_check_rejects_the_menu_when_ga_154_is_unknown(
    served_menu, monkeypatch
):
    # the scraper as it was before OPEN-1033
    monkeypatch.setattr(
        de.Delaware,
        "legislative_sessions",
        [s for s in de.Delaware.legislative_sessions if s["identifier"] != "154"],
    )
    with pytest.raises(CommandError, match=r"GA 154"):
        check_session_list(de.Delaware())


def test_ga_154_is_a_regular_entry_shaped_like_its_neighbours():
    by_id = {s["identifier"]: s for s in de.Delaware.legislative_sessions}
    new, ga153 = by_id["154"], by_id["153"]
    assert new["_scraped_name"] == REPORTED
    assert new["classification"] == "primary"
    assert new["name"] == "154th General Assembly (2027-2028)"
    assert new["start_date"] == de.GA154_START
    assert new["start_date"] < new["end_date"]
    # the site labels a General Assembly from the election year to its end year: 153 is "2024 - 2026"
    # and sits in 2025-2026, so 154 ("2026 - 2028") sits in 2027-2028
    assert ga153["_scraped_name"] == "2024 - 2026 (GA 153)"
    assert new["start_date"][:4] == "2027" and new["end_date"][:4] == "2028"
    # the General Assemblies of 2021 and 2025 opened on the second Tuesday of January
    for ident in ("151", "153"):
        d = date.fromisoformat(by_id[ident]["start_date"])
        assert d.weekday() == 1 and 8 <= d.day <= 14, ident
    d = date.fromisoformat(new["start_date"])
    assert d.weekday() == 1 and 8 <= d.day <= 14
    # OPEN-1033 changes no date of any other General Assembly
    assert (ga153["start_date"], ga153["end_date"]) == ("2025-01-14", "2026-06-30")
    assert len({s["identifier"] for s in de.Delaware.legislative_sessions}) == len(
        de.Delaware.legislative_sessions
    )
    # OPEN-659: 154 is always active; 153 is active only until 154 starts
    assert [
        s["identifier"] for s in de.Delaware.legislative_sessions if s.get("active")
    ] in (["153", "154"], ["154"])


@pytest.mark.parametrize(
    "today,active",
    [
        (date(2026, 11, 30), {"153", "154"}),
        (date(2027, 1, 11), {"153", "154"}),
        (date(2027, 1, 12), {"154"}),
    ],
)
def test_ga_154_takes_over_as_the_active_session_on_its_start_date(
    monkeypatch, today, active
):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(datetime, "date", FakeDate)
    try:
        importlib.reload(de)
        got = {
            s["identifier"] for s in de.Delaware.legislative_sessions if s.get("active")
        }
    finally:
        monkeypatch.undo()
        importlib.reload(de)
    assert got == active
