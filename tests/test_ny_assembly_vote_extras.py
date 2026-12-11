"""OPEN-1439: the New York Assembly vote keeps the heading text the page gave in extras, and its label comes from
the "ny" block of motion_classification.yaml (as the Senate's does), not from a constant.

PAGE has the caption structure of a real nyassembly.gov votes page (A8805, term 2023, read 2026-12-09: spans DATE:,
04/18/2024, "Assembly Vote", a non-breaking space, then "YEA/NAY: 120/29"); the vote-name divs are shortened.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ny.bills import NYBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

PAGE = """<html><body>Floor Votes:
<div class="floor-vote-container">
<table><caption>
<span>DATE:</span><span>04/18/2024</span>
<span>Assembly Vote</span><span>&nbsp;</span>
<span>YEA/NAY: <span>YEA/NAY: 120/29</span></span>
</caption></table>
<div class="vote-name"><div class="vote">Yes</div><div class="name">Smith</div></div>
<div class="vote-name"><div class="vote">No</div><div class="name">Jones</div></div>
</div></body></html>"""


class _Resp:
    def __init__(self, text):
        self.text = text


def _events(monkeypatch, page=PAGE):
    scraper = NYBillScraper.__new__(NYBillScraper)
    monkeypatch.setattr(scraper, "get", lambda url: _Resp(page), raising=False)
    bill = Bill("A1", "2025", "t", chamber="lower")
    return list(
        scraper.scrape_assembly_votes(
            "2025", bill, "https://nyassembly.gov/x?a=1", "A1"
        )
    )


def test_the_assembly_heading_is_kept_in_extras(monkeypatch):
    (vote,) = _events(monkeypatch)
    assert vote.extras["ny_assembly_heading"] == "Assembly Vote"
    assert "Assembly Vote" in vote.extras["ny_assembly_caption"]


def test_the_real_heading_is_labelled_passage_through_the_ny_block(monkeypatch):
    (vote,) = _events(monkeypatch)
    assert vote.motion_classification == ["passage"]
    assert vote.motion_text == "Assembly Vote"
    assert vote.counts[0]["value"] == 120


def test_an_unseen_heading_stays_unlabelled_never_passage(monkeypatch):
    page = PAGE.replace("Assembly Vote", "Motion to Recommit")
    (vote,) = _events(monkeypatch, page)
    assert vote.motion_classification == []
    assert vote.extras["ny_assembly_heading"] == "Motion to Recommit"


def _events_for(monkeypatch, identifier, page=PAGE):
    scraper = NYBillScraper.__new__(NYBillScraper)
    monkeypatch.setattr(scraper, "get", lambda url: _Resp(page), raising=False)
    bill = Bill(identifier, "2025", "t", chamber="lower")
    return list(
        scraper.scrape_assembly_votes(
            "2025", bill, "https://nyassembly.gov/x?a=1", identifier
        )
    )


def test_an_assembly_vote_on_an_a_bill_is_passage(monkeypatch):
    (vote,) = _events_for(monkeypatch, "A1234B")
    assert vote.motion_classification == ["passage"]


def test_an_assembly_vote_on_a_senate_bill_is_passage(monkeypatch):
    (vote,) = _events_for(monkeypatch, "S1234")
    assert vote.motion_classification == ["passage"]


def test_an_assembly_vote_on_a_resolution_is_not_passage(monkeypatch):
    # OPEN-1610: E (Assembly resolution), J, K, R, B, C
    for identifier in ("E3", "J100", "K17", "R55", "B438", "C151"):
        (vote,) = _events_for(monkeypatch, identifier)
        assert vote.motion_classification == [], identifier
        assert vote.motion_text == "Assembly Vote"
