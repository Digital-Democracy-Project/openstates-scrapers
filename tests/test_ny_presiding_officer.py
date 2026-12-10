"""OPEN-1530: "Mr. Speaker" on a New York Assembly floor roll call is the session's Speaker, read from
the manifest's votes.house_speaker_by_session through utils/presiding_officers.py (the reader Oklahoma,
OPEN-790, and Louisiana, OPEN-764, use). With no manifest value the title stays as printed.

PAGE has the caption structure of a real nyassembly.gov votes page (see test_ny_assembly_vote_extras.py);
the vote-name divs are shortened. In the real roll calls the Speaker's line reads "Mr. Speaker" (6 of 6
sampled 2025-2026 floor votes). The 2025-2026 Speaker, Carl E. Heastie, is named on nyassembly.gov
(read 2026-12-10) and holds the person "Carl Heastie" in the people data.
"""
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ny.bills import NYBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from openstates.utils import get_pseudo_id  # noqa: E402

PAGE = """<html><body>Floor Votes:
<div class="floor-vote-container">
<table><caption>
<span>DATE:</span><span>04/18/2024</span>
<span>Assembly Vote</span><span>&nbsp;</span>
<span>YEA/NAY: <span>YEA/NAY: 2/1</span></span>
</caption></table>
<div class="vote-name"><div class="vote">Yes</div><div class="name">Mr. Speaker</div></div>
<div class="vote-name"><div class="vote">Yes</div><div class="name">Smith</div></div>
<div class="vote-name"><div class="vote">No</div><div class="name">Jones</div></div>
</div></body></html>"""
NY = "ny:\n  votes:\n    house_speaker_by_session:\n      '2025': Carl Heastie\n"


@pytest.fixture
def manifest(tmp_path, monkeypatch):
    """Point the manifest reader at a file holding `text` (a new file each time: the reader
    caches a file by its modification time)."""
    written = []

    def write(text):
        written.append(text)
        path = tmp_path / "jurisdictions{}.yaml".format(len(written))
        path.write_text(text)
        monkeypatch.setenv("DDP_JURISDICTIONS_MANIFEST", str(path))

    return write


class _Resp:
    def __init__(self, text):
        self.text = text


def _voters(session="2025", scraper=None):
    if scraper is None:
        scraper = NYBillScraper.__new__(NYBillScraper)
        scraper.warning = mock.Mock()
    scraper.get = lambda url: _Resp(PAGE)
    bill = Bill("A1", session, "t", chamber="lower")
    (vote,) = scraper.scrape_assembly_votes(
        session, bill, "https://nyassembly.gov/x?a=1", "A1"
    )
    return {
        x["voter_name"]: (x["option"], get_pseudo_id(x["voter_id"])) for x in vote.votes
    }


def test_mr_speaker_is_the_sessions_speaker(manifest):
    manifest(NY)
    option, spec = _voters()["Mr. Speaker"]
    assert (option, spec) == ("yes", {"name": "Carl Heastie"})


def test_everyone_else_keeps_their_printed_name(manifest):
    manifest(NY)
    names = _voters()
    assert names["Smith"] == ("yes", {"name": "Smith"})
    assert names["Jones"] == ("no", {"name": "Jones"})


def test_a_session_the_manifest_does_not_list_leaves_the_title_and_warns_once(manifest):
    manifest(NY)
    scraper = NYBillScraper.__new__(NYBillScraper)
    scraper.warning = mock.Mock()
    assert _voters("2027", scraper)["Mr. Speaker"][1] == {"name": "Mr. Speaker"}
    _voters("2027", scraper)
    assert scraper.warning.call_count == 1
    assert "house_speaker_by_session" in scraper.warning.call_args[0]


def test_no_ny_entry_at_all_leaves_the_title(manifest):
    manifest("la:\n  votes:\n    house_speaker_by_session:\n      '2025': Someone\n")
    assert _voters()["Mr. Speaker"][1] == {"name": "Mr. Speaker"}


def test_the_name_comes_from_the_manifest_not_the_code(manifest):
    manifest(NY.replace("Carl Heastie", "Some Other Speaker"))
    assert _voters()["Mr. Speaker"][1] == {"name": "Some Other Speaker"}
