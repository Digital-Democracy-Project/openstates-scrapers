"""OPEN-1764: a Maryland roll-call vote is dated by the PDF's Calendar Date.

Each roll-call PDF prints a Calendar Date (the day the vote was taken, the day the bill page's
action line shows) and a Legislative Date (the legislative day it belongs to, days or weeks
earlier). The scraper used to store the Legislative Date. The fixtures are real roll-call PDFs as
pdftotext -layout gives them (mgaleg.maryland.gov, read 2026-11-20 and 2026-12-19).
"""

import datetime
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import md.votes  # noqa: E402
from md.votes import MDVoteScraper  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
DIRS = [
    os.path.join(FIXTURES, d)
    for d in ("md_open1764", "md_open832", "md_open718", "md_open700")
]


def _read(session, chamber, seq):
    name = f"{session.lower()}_{chamber}_{seq}.txt"
    for d in DIRS:
        path = os.path.join(d, name)
        if os.path.exists(path):
            with open(path, "rb") as f:
                return f.read()
    raise FileNotFoundError(name)


class _Votes(MDVoteScraper):
    def __init__(self):
        self.warnings = []
        self.text = None

    def urlretrieve(self, url):
        return url, None

    def warning(self, msg, *args):
        self.warnings.append(msg)


def scrape(session, chamber, seq, text=None):
    s = _Votes()
    body = text if text is not None else _read(session, chamber, seq)
    md.votes.convert_pdf = lambda filename, type="xml": body
    url = f"https://mgaleg.maryland.gov/{session}/votes/{chamber}/{seq}.pdf"
    return s, list(s.scrape_vote(url, session[:4], overrides_only=False))


@pytest.fixture(autouse=True)
def restore_convert_pdf():
    original = md.votes.convert_pdf
    yield
    md.votes.convert_pdf = original


# (session, chamber, seq, calendar date, legislative date, printed for the reader): real PDFs where the two differ, and
# where they agree; a Senate roll call, a veto override (OPEN-718) and a special session (OPEN-799)
CASES = [
    ("2026RS", "house", "0692", "2026-03-21", "2026-03-09"),  # HB 1000, 130-0
    ("2026RS", "senate", "1341", "2026-04-13", "2026-03-27"),
    ("2026RS", "house", "0076", "2026-02-12", "2026-02-12"),
    ("2025S1", "senate", "0018", "2025-12-16", "2025-12-16"),  # veto override
    (
        "2026S1",
        "senate",
        "1392",
        "2026-08-03",
        "2026-08-03",
    ),  # special session override
]


@pytest.mark.parametrize("session,chamber,seq,calendar,legislative", CASES)
def test_vote_is_dated_by_the_calendar_date(
    session, chamber, seq, calendar, legislative
):
    s, votes = scrape(session, chamber, seq)
    assert votes
    for v in votes:
        assert v.start_date == calendar
    assert not [w for w in s.warnings if "Calendar Date" in w]


def test_hb_1000_real_pdf():
    _, votes = scrape("2026RS", "house", "0692")
    assert len(votes) == 1
    assert "HB 1000" in votes[0].bill
    assert votes[0].start_date == "2026-03-21"


def test_pdf_without_a_calendar_date_falls_back_and_warns():
    text = _read("2026RS", "house", "0692").decode()
    text = re.sub(r"Calendar Date: [^\n]*", "", text)
    s, votes = scrape("2026RS", "house", "0692", text=text.encode())
    assert [v.start_date for v in votes] == ["2026-03-09"]
    assert len([w for w in s.warnings if "Calendar Date" in w]) == 1


def test_calendar_date_alone_is_enough():
    text = _read("2026RS", "house", "0692").decode()
    text = re.sub(r"Legislative Date: [^\n]*", "", text)
    s, votes = scrape("2026RS", "house", "0692", text=text.encode())
    assert [v.start_date for v in votes] == ["2026-03-21"]
    assert not [w for w in s.warnings if "Calendar Date" in w]


def test_every_fixture_keeps_its_votes():
    # the date change drops and duplicates nothing: one vote per bill, as before
    for d in DIRS:
        for name in sorted(os.listdir(d)):
            m = re.match(r"(\d{4}(?:rs|s\d))_(house|senate)_(\d+)\.txt$", name)
            if not m:
                continue
            session, chamber, seq = m.groups()
            _, votes = scrape(session.upper(), chamber, seq, text=_read(*m.groups()))
            keys = [v.dedupe_key for v in votes]
            assert len(keys) == len(set(keys))
            # and every vote carries the date the PDF's Calendar Date line prints
            printed = re.search(
                r"Calendar Date: (\w+ \d+, \d{4})", _read(*m.groups()).decode()
            ).group(1)
            iso = datetime.datetime.strptime(printed, "%b %d, %Y").strftime("%Y-%m-%d")
            assert {v.start_date for v in votes} <= {iso}
