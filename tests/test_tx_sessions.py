"""OPEN-1034: Texas's session check accepts the list capitol.texas.gov serves now.

capitol.texas.gov (the page get_session_list reads: the cboLegSess menu) lists "90(R) - 2027" (prod probe
report e1ca2c4, 2026-11-30: gate A "Session(s) 90(R) - 2027 were reported by Texas.get_session_list() but
were not found"); the scraper's legislative_sessions did not know it, so check_session_list() raised and
the dry scrape found no session.

No saved copy of the page is in the repo. The menu used here is built from the names the scraper already
knows (its legislative_sessions and ignored_scraped_sessions) plus the one name the probe reported; that is
stated, not a saved page. The 90th's dates are the Legislative Reference Library's scheduled ones (OPEN-1288, see
scrapers/tx/__init__.py, pinned in tests/test_session_classification.py); this test pins the entry's shape, the session check and the dates' rule (second
Tuesday of January, 140 days, as the 88th and 89th ran), not a published calendar.

The 88th's and 89th's regular sessions were labelled "regular", which is not one of core's two session
classifications ("primary", "special"); OPEN-1042 made them "primary" like the new entry
(tests/test_session_classification_values.py checks every state).
"""
import datetime
import importlib
import os
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import tx  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402
from openstates.exceptions import CommandError  # noqa: E402

REPORTED = "90(R) - 2027"


def known_names():
    state = tx.Texas
    return [s["_scraped_name"] for s in state.legislative_sessions] + list(
        state.ignored_scraped_sessions
    )


@pytest.fixture
def served_menu(monkeypatch):
    names = [n for n in known_names() if n != REPORTED] + [REPORTED]
    monkeypatch.setattr(tx, "url_xpath", lambda url, xpath: names)


def test_the_served_menu_names_the_90th(served_menu):
    assert REPORTED in tx.Texas().get_session_list()


def test_session_check_accepts_the_menu_with_the_90th(served_menu):
    active = check_session_list(tx.Texas())
    # OPEN-1464: 90R is active from its pre-filing; the 89th's 2nd Called Session stays active until
    # the 90th's start date, then goes off
    started = date.today() >= date.fromisoformat(tx.SESSION_90R_START)
    assert active == ({"90R"} if started else {"892", "90R"})


def test_session_check_rejects_the_menu_when_the_90th_is_unknown(
    served_menu, monkeypatch
):
    # the scraper as it was before OPEN-1034
    monkeypatch.setattr(
        tx.Texas,
        "legislative_sessions",
        [s for s in tx.Texas.legislative_sessions if s["identifier"] != "90R"],
    )
    with pytest.raises(CommandError, match=r"90\(R\) - 2027"):
        check_session_list(tx.Texas())


def test_the_90th_is_a_regular_entry_following_the_88th_and_89th():
    by_id = {s["identifier"]: s for s in tx.Texas.legislative_sessions}
    new = by_id["90R"]
    assert new["_scraped_name"] == REPORTED
    assert new["classification"] == "primary"
    assert new["name"] == "90th Legislature (2027)"
    assert new["start_date"] == tx.SESSION_90R_START
    # second Tuesday of an odd year's January, and 140 days (the start is day 1), as the 88th ran
    start = date.fromisoformat(new["start_date"])
    assert start.weekday() == 1 and 8 <= start.day <= 14 and start.year == 2027
    assert date.fromisoformat(new["end_date"]) == start + timedelta(days=139)
    b88 = by_id["88"]
    assert date.fromisoformat(b88["end_date"]) == date.fromisoformat(
        b88["start_date"]
    ) + timedelta(days=139)
    # OPEN-1034 changes no date of any other session
    assert (by_id["89R"]["start_date"], by_id["89R"]["end_date"]) == (
        "2025-01-14",
        "2025-06-02",
    )
    assert len({s["identifier"] for s in tx.Texas.legislative_sessions}) == len(
        tx.Texas.legislative_sessions
    )
    # OPEN-1464: 90R is always on; 892 is on only until the 90th's start date
    assert [
        s["identifier"] for s in tx.Texas.legislative_sessions if s.get("active")
    ] in (["892", "90R"], ["90R"])


@pytest.mark.parametrize(
    "today,active",
    [
        (date(2026, 11, 30), {"892", "90R"}),
        (date(2027, 1, 11), {"892", "90R"}),
        (date(2027, 1, 12), {"90R"}),
    ],
)
def test_the_90th_is_always_active_and_the_892_goes_off_on_its_start_date(
    monkeypatch, today, active
):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(datetime, "date", FakeDate)
    try:
        importlib.reload(tx)
        got = {
            s["identifier"] for s in tx.Texas.legislative_sessions if s.get("active")
        }
    finally:
        monkeypatch.undo()
        importlib.reload(tx)
    assert got == active
