"""OPEN-1218: Alaska lists the 35th Legislature (2027-2028) before akleg.gov does, so the session check cannot fail on it.

An unlisted-by-us session that the site lists fails check_session_list() and stops every run (Arizona OPEN-632, South Dakota
OPEN-1016, Arkansas OPEN-1032, Texas OPEN-1034 all failed this way). Alaska's first scrape is 2026-12-06.
"""
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ak  # noqa: E402
from ak import Alaska  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402
from openstates.exceptions import CommandError  # noqa: E402

LISTED = [
    "28th Legislature (2013-2014)",
    "29th Legislature (2015-2016)",
    "30th Legislature (2017-2018)",
    "31st Legislature (2019-2020)",
    "32nd Legislature (2021-2022)",
    "33rd Legislature (2023-2024)",
    "34th Legislature (2025-2026)",
]
THIRTY_FIFTH = "35th Legislature (2027-2028)"


def _entry(identifier):
    return next(s for s in Alaska.legislative_sessions if s["identifier"] == identifier)


def _run_check(monkeypatch, scraped):
    monkeypatch.setattr(Alaska, "get_session_list", lambda self: scraped)
    return check_session_list(Alaska())


def test_the_session_check_passes_when_the_site_does_not_list_the_35th_yet(monkeypatch):
    assert _run_check(monkeypatch, LISTED)


def test_the_session_check_passes_when_the_site_lists_the_35th(monkeypatch):
    assert _run_check(monkeypatch, LISTED + [THIRTY_FIFTH])


def test_the_session_check_still_fails_on_a_36th_we_do_not_know(monkeypatch):
    # the check itself is not weakened: a session the site lists that we have no entry for still stops the run
    with pytest.raises(CommandError):
        _run_check(monkeypatch, LISTED + [THIRTY_FIFTH, "36th Legislature (2029-2030)"])


def test_the_35th_is_a_primary_session_named_the_way_the_site_writes_it():
    s = _entry("35")
    assert s["_scraped_name"] == THIRTY_FIFTH == s["name"]
    assert s["classification"] == "primary"


def test_the_35th_starts_on_the_third_tuesday_of_january_2027_and_does_not_overlap_the_34th():
    start = date.fromisoformat(_entry("35")["start_date"])
    assert start == date(2027, 1, 19) and start.weekday() == 1  # Tuesday
    assert [d for d in range(1, 32) if date(2027, 1, d).weekday() == 1][
        2
    ] == 19  # the third Tuesday
    assert date.fromisoformat(_entry("34")["end_date"]) < start
    assert date.fromisoformat(_entry("35")["end_date"]) > date(
        2028, 12, 31
    )  # a Legislature's entry runs to its second year's end


def test_the_34th_is_active_until_the_35th_starts_and_exactly_one_is_active():
    assert _entry("34")["active"] is (not ak.SESSION_35_STARTED)
    assert _entry("35")["active"] is ak.SESSION_35_STARTED
    assert sum(1 for s in Alaska.legislative_sessions if s.get("active")) == 1


def test_today_is_before_the_start_so_the_first_scrape_runs_on_the_34th():
    # holds until 2027-01-19, the date the flip is meant to happen
    if date.today() < date(2027, 1, 19):
        assert _entry("34")["active"] and not _entry("35")["active"]
