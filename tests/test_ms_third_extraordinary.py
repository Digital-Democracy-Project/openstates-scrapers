"""OPEN-1486: Mississippi's 02:00 UTC nightly run of 2026-12-10 failed at core's check_session_list ("2026 Third
Extraordinary Session were reported by Mississippi.get_session_list() but were not found in Mississippi.legislative_sessions
or Mississippi.ignored_scraped_sessions"). The session is ignored until its dates can be read (see scrapers/ms/__init__.py).

The name set fed to the check is OPEN-1331's fixture (the site's session page as fetched 2026-12-06) plus the new name.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ms  # noqa: E402
from ms import Mississippi  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402

with open(
    os.path.join(
        os.path.dirname(__file__), "fixtures", "ms_open1331", "sessions_link_texts.txt"
    )
) as fh:
    SITE = [line.rstrip("\n").split("\t")[1] for line in fh if line.strip()]

THIRD = "2026 Third Extraordinary Session"


def _feed(monkeypatch, names):
    monkeypatch.setattr(ms, "url_xpath", lambda *a, **k: list(names))


def test_the_guard_passes_when_the_site_lists_the_third_extraordinary_session(
    monkeypatch,
):
    _feed(monkeypatch, SITE + [THIRD])
    check_session_list(Mississippi())


def test_the_guard_still_stops_a_name_that_is_neither_listed_nor_ignored(monkeypatch):
    # the guard is not switched off: a different unknown name still fails
    _feed(monkeypatch, SITE + [THIRD, "2026 Fourth Extraordinary Session"])
    with pytest.raises(Exception, match="2026 Fourth Extraordinary Session"):
        check_session_list(Mississippi())


def test_the_third_session_is_ignored_not_listed_with_invented_dates():
    assert THIRD in Mississippi.ignored_scraped_sessions
    assert THIRD not in {s["_scraped_name"] for s in Mississippi.legislative_sessions}
