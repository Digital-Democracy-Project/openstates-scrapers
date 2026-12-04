"""OPEN-1252: the "de" block of config/motion_classification.yaml, written from the Delaware probes of 2026-12-03.

The rows are the whole vocabulary of the v117 and v119 probes (100 bills, 136 vote events each, identical rows; prod
notes 895e584 and b49fda7): "Passage" 134 events, the recess motion 1, the table motion 1. The "needs more samples"
wordings below are carried over from the scraper's earlier regex and are not in those probes.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from classify_motion import classify_motion  # noqa: E402
from de.bills import DEBillScraper  # noqa: E402


@pytest.mark.parametrize(
    "text,label",
    [
        ("Passage", ["passage"]),  # 134 of 136 measured events, both chambers
        (
            "motion to recess to read amendment - HB 445 w HA 1 and SA 3",
            [],
        ),  # measured, failed 15-26
        ("Motion to Table HB 403", []),  # measured, passed 25-14
        (
            "HCR 83 revote after reconsideration",
            ["passage"],
        ),  # earlier wording, not in the probes
        ("Motion to adopt HCR 12", ["passage"]),  # earlier wording
        ("Something never seen", []),  # unseen stays unlabelled
    ],
)
def test_measured_texts(text, label):
    assert classify_motion("de", text) == label


@pytest.mark.parametrize(
    "measured",
    [
        "motion to recess to read amendment - HB 445 w HA 1 and SA 3",
        "Motion to Table HB 403",
    ],
)
def test_each_measured_not_passage_text_hits_the_exclusion_rule_not_just_the_default(
    measured,
):
    # a passage word added to the exact measured text: only the not_passage rule keeps it out of passage
    assert classify_motion("de", measured + " passage") == []
    assert classify_motion("de", measured + " adopt") == []


def _motion(header_line):
    pdf_page = types.SimpleNamespace(get_text=lambda: header_line)
    scraper = DEBillScraper.__new__(DEBillScraper)
    scraper.get = lambda url: types.SimpleNamespace(content=b"")
    import de.bills as mod

    original = mod.fitz.open
    mod.fitz.open = lambda *a, **k: [pdf_page]
    try:
        return scraper.scrape_vote_motion("http://x")
    finally:
        mod.fitz.open = original


def test_the_scraper_labels_through_the_block():
    assert _motion("Motion: Motion to Table HB 403\nVote requirement: SM") == (
        "Motion to Table HB 403",
        [],
    )
    assert _motion("Reason Taken: HCR 83 revote after reconsideration") == (
        "HCR 83 revote after reconsideration",
        ["passage"],
    )
    assert _motion("Motion: Veto Override") == ("Veto Override", ["veto-override"])
