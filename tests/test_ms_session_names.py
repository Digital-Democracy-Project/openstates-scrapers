"""OPEN-1331: Mississippi's weekly run failed in 3 seconds on 2026-12-06 ("2026 Second Extraordinary Session, 2025 First
Extraordinary Session, 2026 First Extraordinary Session were reported by Mississippi.get_session_list() but were not
found in Mississippi.legislative_session"): the site's session page (billstatus.ls.state.ms.us/sessions.htm) prints "First"
and "Second" where the scraper's `_scraped_name` said "1st" and "2nd". Core's check compares the text the site prints with
each session's `_scraped_name`.

tests/fixtures/ms_open1331/sessions_link_texts.txt is the link text of every session on that page as fetched on 2026-12-06
(one GET), one line per session: the site's folder code (the session identifier), a tab, the link text.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ms import Mississippi  # noqa: E402

with open(
    os.path.join(
        os.path.dirname(__file__), "fixtures", "ms_open1331", "sessions_link_texts.txt"
    )
) as fh:
    ROWS = [line.rstrip("\n").split("\t") for line in fh if line.strip()]
SITE = [text for _, text in ROWS]

KNOWN = {s["_scraped_name"] for s in Mississippi.legislative_sessions}


def test_the_three_sessions_that_broke_the_weekly_run_are_in_the_page_and_the_list():
    for name in (
        "2025 First Extraordinary Session",
        "2026 First Extraordinary Session",
        "2026 Second Extraordinary Session",
    ):
        assert name in SITE, name
        assert name in KNOWN, name


def test_every_session_from_2024_on_that_the_site_prints_is_known():
    # the check core makes: a name the site reports that the list does not have stops the run before it scrapes anything
    recent = [n for n in SITE if int(n[:4]) >= 2024]
    assert recent, "the fixture holds no 2024+ sessions"
    missing = [n for n in recent if n not in KNOWN]
    assert missing == [], missing


def test_the_old_wording_is_gone():
    for name in KNOWN:
        assert " 1st " not in name and " 2nd " not in name, name


def test_each_session_is_named_as_the_site_names_its_own_folder():
    # a name swapped between two sessions would still be "known": check each identifier against its own folder's text
    ours = {
        s["identifier"].upper(): s["_scraped_name"]
        for s in Mississippi.legislative_sessions
    }
    expected = {
        "20251E": "2025 First Extraordinary Session",
        "20261E": "2026 First Extraordinary Session",
        "20262E": "2026 Second Extraordinary Session",
    }
    site = {folder: text for folder, text in ROWS}
    for folder, name in expected.items():
        assert site[folder] == name
        assert ours[folder] == name
    for folder, text in site.items():
        if folder in ours and int(folder[:4]) >= 2025:
            assert ours[folder] == text, folder
