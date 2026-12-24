"""OPEN-1035: Wisconsin's scrapers run at 30 requests a minute, not the platform's 60.

docs.legis.wisconsin.gov answered HTTP 429 to the dry scrape of both probes (2026-10-31 and 2026-11-30,
prod report e1ca2c4): the fiscal-estimate page /2025/related/fe/my6_sb1 returned 429 on each of scrapelib's
retries (waits of 10, 20 and 40 seconds, read in the 10-31 log digest), so a retry alone does not clear it.
The state package's `settings` dict is what `os-update` applies for the run (openstates/cli/update.py:
`overrides.update(getattr(module, "settings", {}))`); Virginia, South Carolina and Vermont pace the same way.

The 30 is an ESTIMATE (half the default): no saved log gives the rate the site accepts, so these tests pin
that the setting reaches the scrapers and only Wisconsin's, not that 30 is enough.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import sc  # noqa: E402
import wi  # noqa: E402
from openstates import settings as core_settings  # noqa: E402
from openstates.cli.update import override_settings  # noqa: E402
from wi.bills import WIBillScraper  # noqa: E402
from wi.events import WIEventScraper  # noqa: E402


def make(cls):
    return cls(wi.Wisconsin(), "/tmp/wi-pacing-test")


def test_the_state_package_asks_for_30_requests_a_minute():
    # OPEN-1818: the retry settings sit beside the pace (tests: scrapers/wi/tests/test_retry_settings.py)
    assert wi.settings == {
        "SCRAPELIB_RPM": 30,
        "SCRAPELIB_RETRY_ATTEMPTS": 5,
        "SCRAPELIB_RETRY_WAIT_SECONDS": 30,
    }
    assert wi.settings["SCRAPELIB_RPM"] < core_settings.SCRAPELIB_RPM


def test_a_run_with_the_states_settings_paces_the_bill_and_event_scrapers():
    # what os-update does for a run: apply the state package's settings, then build the scrapers
    with override_settings(core_settings, wi.settings):
        assert make(WIBillScraper).requests_per_minute == 30
        assert make(WIEventScraper).requests_per_minute == 30


def test_without_the_states_settings_the_scrapers_keep_the_platform_pace():
    assert make(WIBillScraper).requests_per_minute == core_settings.SCRAPELIB_RPM == 60


def test_the_setting_is_applied_for_the_run_only():
    before = core_settings.SCRAPELIB_RPM
    with override_settings(core_settings, wi.settings):
        assert core_settings.SCRAPELIB_RPM == 30
    assert core_settings.SCRAPELIB_RPM == before


def test_no_other_states_pace_changed():
    # South Carolina's own 30 is untouched; no other state module is edited by this ticket
    assert sc.settings == {"SCRAPELIB_RPM": 30}


def test_a_429_is_already_retried_with_a_growing_wait_so_no_second_backoff_is_added():
    scraper = make(WIBillScraper)
    assert scraper.retry_attempts >= 1
    assert scraper.retry_wait_seconds >= 10

    class Response:
        status_code = 429

    # scrapelib treats any status of 400 or more as not accepted and retries it
    assert scraper.accept_response(Response()) is False
