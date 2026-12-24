"""OPEN-1395: New Hampshire's scrapers run at 30 requests a minute (2 s apart), not the platform's 60.

gc.nh.gov answered requests 1-63 at 1.0 s spacing, then dropped every later connection (probe v153,
OPEN-1030 comment 28971). The state package's `settings` dict is what `os-update` applies for the run
(openstates/cli/update.py), as for Wisconsin and South Carolina. The 30 is an ESTIMATE (half the default):
these tests pin that the setting reaches NH's scrapers and only NH's, and that the spacing scrapelib
produces is 2 s. No network: the clock and the sleep are replaced.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import nh  # noqa: E402
import sc  # noqa: E402
import wi  # noqa: E402
import scrapelib  # noqa: E402
from openstates import settings as core_settings  # noqa: E402
from openstates.cli.update import override_settings  # noqa: E402
from nh.bills import NHBillScraper  # noqa: E402
from nh.events import NHEventScraper  # noqa: E402


def make(cls):
    return cls(nh.NewHampshire(), "/tmp/nh-pacing-test")


def test_the_state_package_asks_for_30_requests_a_minute():
    assert nh.settings == {"SCRAPELIB_RPM": 30}


def test_a_run_with_the_states_settings_paces_the_bill_and_event_scrapers():
    with override_settings(core_settings, nh.settings):
        assert make(NHBillScraper).requests_per_minute == 30
        assert make(NHEventScraper).requests_per_minute == 30


def test_without_the_states_settings_the_scrapers_keep_the_platform_pace():
    assert make(NHBillScraper).requests_per_minute == core_settings.SCRAPELIB_RPM == 60


def test_other_states_are_unchanged():
    assert sc.settings == {"SCRAPELIB_RPM": 30}
    # OPEN-1818: Wisconsin also carries its longer retry; its pacing is still 30 a minute
    assert wi.settings == {
        "SCRAPELIB_RPM": 30,
        "SCRAPELIB_RETRY_ATTEMPTS": 5,
        "SCRAPELIB_RETRY_WAIT_SECONDS": 30,
    }


def test_requests_are_two_seconds_apart(monkeypatch):
    """scrapelib's own throttle (what every self.get() goes through) with a fake clock; no network."""
    clock = [1000.0]
    monkeypatch.setattr(scrapelib.time, "time", lambda: clock[0])
    monkeypatch.setattr(
        scrapelib.time,
        "sleep",
        lambda seconds: clock.__setitem__(0, clock[0] + seconds),
    )
    with override_settings(core_settings, nh.settings):
        scraper = make(NHBillScraper)
    sent = []
    for _ in range(5):
        scraper._throttle()
        sent.append(clock[0])
    gaps = [b - a for a, b in zip(sent, sent[1:])]
    assert gaps == [2.0, 2.0, 2.0, 2.0]
