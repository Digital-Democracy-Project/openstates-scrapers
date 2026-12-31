"""OPEN-1844: Oklahoma's session check accepts the name "1998 Regular Session (WEB)".

The scheduled Oklahoma scrapes of 2026-12-30 02:06 and 14:00 UTC died in 3 to 4 seconds with
"CommandError: Session(s) 1998 Regular Session (WEB) were reported by Oklahoma.get_session_list()
but were not found in legislative_sessions or ignored_scraped_sessions" (prod report aba5a699,
2026-12-31): the legislature's form menu (webapps.oklegislature.gov/WebApplication3/WebForm1.aspx,
what get_session_list reads) began listing that name, a duplicate of the 1998 session the scraper
already ignores. No saved copy of the menu is in the repo: the menu used here is built from the
names the scraper already knows plus the one name the report named (stated, not a saved page).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ok  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402
from openstates.exceptions import CommandError  # noqa: E402

REPORTED = "1998 Regular Session (WEB)"


def serve_menu(monkeypatch, names):
    import utils

    html_text = (
        "<html><body><form><select name='cbxSessionId' id='cbxSessionId'>"
        + "".join(f"<option>{n}</option>" for n in names)
        + "</select></form></body></html>"
    )

    def url_xpath(url, path, verify=None, user_agent=None, **schedule):
        from lxml import html

        return html.fromstring(html_text).xpath(path)

    monkeypatch.setattr(utils, "url_xpath", url_xpath)


def known_names():
    state = ok.Oklahoma
    return [s["_scraped_name"] for s in state.legislative_sessions] + [
        n for n in state.ignored_scraped_sessions if n != REPORTED
    ]


def test_the_session_check_accepts_the_menu_that_lists_the_1998_web_name(monkeypatch):
    serve_menu(monkeypatch, known_names() + [REPORTED])
    assert REPORTED in ok.Oklahoma().get_session_list()
    assert check_session_list(ok.Oklahoma()) == {"2025", "2026", "2027"}


def test_the_1998_web_name_is_ignored_and_not_a_scraped_session():
    assert REPORTED in ok.Oklahoma.ignored_scraped_sessions
    assert REPORTED not in [
        s["_scraped_name"] for s in ok.Oklahoma.legislative_sessions
    ]


def test_the_session_check_rejects_the_menu_when_the_name_is_not_ignored(monkeypatch):
    # the scraper as it was before OPEN-1844
    monkeypatch.setattr(
        ok.Oklahoma,
        "ignored_scraped_sessions",
        [n for n in ok.Oklahoma.ignored_scraped_sessions if n != REPORTED],
    )
    serve_menu(monkeypatch, known_names() + [REPORTED])
    with pytest.raises(CommandError, match=r"1998 Regular Session \(WEB\)"):
        check_session_list(ok.Oklahoma())
