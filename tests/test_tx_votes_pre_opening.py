"""OPEN-1525: the Texas vote scraper does not fail a session that has not convened.

The 90R (2027) session is active for pre-filing from 2026-11-09 but convenes 2027-01-12. The vote scraper walked
journal pages for dates in 2027, found none and yielded nothing, so core raised "no objects returned from
TXVoteScraper scrape" and the collector (OPEN-592) refused to publish the 1,961 bills the bills scraper had saved.
Before the session starts there is nothing to find, so the scraper says so (EmptyScrape); after it starts, finding
nothing is still the loud failure OPEN-592 depends on.
"""
import datetime
import os
import sys
import types
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402
import scrapelib  # noqa: E402

from openstates.exceptions import ScrapeError  # noqa: E402
from tx import votes  # noqa: E402

SESSIONS = [
    {"identifier": "892", "start_date": "2025-08-15"},
    {"identifier": "90R", "start_date": "2027-01-12"},
]


def dt(y, m, d):
    return datetime.datetime(y, m, d)


def test_range_none_before_the_session_starts():
    assert votes.get_journal_date_range("2027-01-12", dt(2026, 12, 10)) is None
    assert votes.get_journal_date_range("2027-01-12", dt(2027, 1, 11)) is None


def test_range_runs_from_start_through_today_in_the_session_year():
    assert votes.get_journal_date_range("2027-01-12", dt(2027, 1, 12)) == (
        dt(2027, 1, 12),
        dt(2027, 1, 12),
    )
    assert votes.get_journal_date_range("2027-01-12", dt(2027, 3, 1)) == (
        dt(2027, 1, 12),
        dt(2027, 3, 1),
    )


def test_range_for_an_earlier_year_session_runs_through_dec_31():
    assert votes.get_journal_date_range("2025-08-15", dt(2026, 12, 10)) == (
        dt(2025, 8, 15),
        dt(2025, 12, 31),
    )


def test_range_without_a_start_date_is_an_error_not_a_guess():
    with pytest.raises(ValueError):
        votes.get_journal_date_range(None, dt(2026, 3, 5))


def scraper_on(tmp_path, today):
    class FakeDatetime(datetime.datetime):
        @classmethod
        def today(cls):
            return today

    jurisdiction = mock.Mock()
    jurisdiction.legislative_sessions = SESSIONS
    scraper = votes.TXVoteScraper(jurisdiction, str(tmp_path))
    fake_module = types.SimpleNamespace(
        datetime=FakeDatetime, timedelta=datetime.timedelta
    )
    return scraper, mock.patch.object(votes, "datetime", fake_module)


def no_journal(url, *args, **kwargs):
    raise scrapelib.HTTPError(mock.Mock(status_code=404, url=url))


def test_session_that_has_not_convened_finishes_with_no_objects(tmp_path):
    scraper, patched = scraper_on(tmp_path, dt(2026, 12, 10))
    get = mock.Mock(side_effect=no_journal)
    with patched, mock.patch.object(scraper, "get", get):
        record = scraper.do_scrape(session="90R")
    assert sum(record["objects"].values()) == 0
    get.assert_not_called()  # no journal pages are requested for dates that have not happened


def test_session_that_has_convened_and_finds_no_votes_still_fails(tmp_path):
    scraper, patched = scraper_on(tmp_path, dt(2027, 2, 1))
    get = mock.Mock(side_effect=no_journal)
    with patched, mock.patch.object(scraper, "get", get):
        with pytest.raises(ScrapeError, match="no objects returned"):
            scraper.do_scrape(session="90R")
    assert get.call_count > 0


def test_earlier_session_with_no_votes_found_still_fails(tmp_path):
    scraper, patched = scraper_on(tmp_path, dt(2026, 12, 10))
    with patched, mock.patch.object(scraper, "get", mock.Mock(side_effect=no_journal)):
        with pytest.raises(ScrapeError, match="no objects returned"):
            scraper.do_scrape(session="892")
