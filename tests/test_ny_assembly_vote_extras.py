"""OPEN-1439: the New York Assembly vote keeps the heading text the page gave, in extras.

The page HTML below is hand-built from the selectors scrape_assembly_votes reads (caption spans, vote-name divs);
no real Assembly page with votes has been seen yet. The label stays "passage" (rules wait for real texts).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ny.bills import NYBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

PAGE = """<html><body>Floor Votes:
<div class="floor-vote-container">
<table><caption>
<span>DATE:</span><span>03/04/2025</span>
<span>Motion:  </span><span>  Third   Reading </span>
<span>Ayes/Nays: <span>Total:100/40</span></span>
</caption></table>
<div class="vote-name"><div class="vote">Yes</div><div class="name">Smith</div></div>
<div class="vote-name"><div class="vote">No</div><div class="name">Jones</div></div>
</div></body></html>"""


class _Resp:
    text = PAGE


def _events(monkeypatch):
    scraper = NYBillScraper.__new__(NYBillScraper)
    monkeypatch.setattr(scraper, "get", lambda url: _Resp(), raising=False)
    bill = Bill("A1", "2025", "t", chamber="lower")
    return list(
        scraper.scrape_assembly_votes(
            "2025", bill, "https://nyassembly.gov/x?a=1", "A1"
        )
    )


def test_the_assembly_heading_is_kept_in_extras(monkeypatch):
    (vote,) = _events(monkeypatch)
    assert vote.extras["ny_assembly_heading"] == "Motion: Third Reading"
    assert "Third Reading" in vote.extras["ny_assembly_caption"]


def test_label_motion_text_and_counts_are_unchanged(monkeypatch):
    (vote,) = _events(monkeypatch)
    assert vote.motion_classification == ["passage"]
    assert vote.motion_text == "Motion:Third   Reading"
    assert vote.counts[0]["value"] == 100
