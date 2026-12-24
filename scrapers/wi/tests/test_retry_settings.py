"""OPEN-1818: Wisconsin waits out a 503 of about 15 minutes; no other state's retry changed."""
import glob
import importlib
import os
from unittest import mock

import requests
import scrapelib

from openstates import settings
from openstates.cli.update import override_settings
from openstates.scrape import Scraper

from wi import Wisconsin
from wi.bills import WIBillScraper

SCRAPERS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
RETRY_KEYS = ("SCRAPELIB_RETRY_ATTEMPTS", "SCRAPELIB_RETRY_WAIT_SECONDS")


def wi_scraper():
    # The platform's own path (openstates/cli/update.py): the module's `settings` dict is laid
    # over openstates.settings, then the scraper is built from it.
    module = importlib.import_module("wi")
    with override_settings(settings, dict(module.settings)):
        return WIBillScraper(Wisconsin(), "/tmp/")


def response(status):
    resp = requests.models.Response()
    resp.status_code = status
    resp._content = b""
    resp.headers["Content-Type"] = "text/html"
    resp.url = "https://docs.legis.wisconsin.gov/x"
    return resp


def test_wisconsin_scraper_carries_the_longer_retry():
    scraper = wi_scraper()
    assert scraper.retry_attempts == 5
    assert scraper.retry_wait_seconds == 30
    assert scraper.requests_per_minute == 30  # OPEN-1035 unchanged


def test_platform_default_is_restored_after_the_run():
    wi_scraper()
    assert (
        Scraper(Wisconsin(), "/tmp/").retry_attempts
        == settings.SCRAPELIB_RETRY_ATTEMPTS
    )


def test_ladder_waits_about_fifteen_minutes_then_raises_the_503():
    scraper = wi_scraper()
    sleeps = []
    with mock.patch("time.sleep", side_effect=sleeps.append), mock.patch.object(
        requests.Session, "request", return_value=response(503)
    ) as sent:
        try:
            scraper.get("https://docs.legis.wisconsin.gov/x")
        except scrapelib.HTTPError as e:
            assert e.response.status_code == 503
        else:
            raise AssertionError("a 503 that never clears must still raise")
    assert [s for s in sleeps if s >= 30] == [30, 60, 120, 240, 480]
    assert sum(sleeps) >= 930 and sent.call_count == 6


def test_a_503_that_clears_inside_the_ladder_continues():
    scraper = wi_scraper()
    sleeps = []
    with mock.patch("time.sleep", side_effect=sleeps.append), mock.patch.object(
        requests.Session, "request", side_effect=[response(503)] * 4 + [response(200)]
    ):
        assert scraper.get("https://docs.legis.wisconsin.gov/x").status_code == 200
    assert [s for s in sleeps if s >= 30] == [30, 60, 120, 240]


def test_only_wisconsin_changed_among_the_states_that_set_retry_keys():
    # Snapshot of every state that sets the retry keys: usa, nd and nj were already there before
    # OPEN-1818 and keep their values; any other state gaining one fails here.
    expected = {
        "wi": {"SCRAPELIB_RETRY_ATTEMPTS": 5, "SCRAPELIB_RETRY_WAIT_SECONDS": 30},
        "usa": {"SCRAPELIB_RETRY_ATTEMPTS": 6},
        "nd": {"SCRAPELIB_RETRY_ATTEMPTS": 6, "SCRAPELIB_RETRY_WAIT_SECONDS": 30},
        "nj": {"SCRAPELIB_RETRY_ATTEMPTS": 0},
    }
    carrying = {}
    for path in glob.glob(os.path.join(SCRAPERS_DIR, "*", "__init__.py")):
        with open(path) as f:
            if not any(key in f.read() for key in RETRY_KEYS):
                continue
        code = os.path.basename(os.path.dirname(path))
        module = importlib.import_module(code)
        carrying[code] = {
            k: v for k, v in getattr(module, "settings", {}).items() if k in RETRY_KEYS
        }
    assert carrying == expected
