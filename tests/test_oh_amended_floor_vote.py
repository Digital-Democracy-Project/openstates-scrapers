"""OPEN-1313: a floor "Passed" vote on an amended Ohio bill is a passage vote, not "amendment" only.

Measured on the Mac replica (session 136, 2026-12-05): "Passed" 462 votes labelled passage and 9 labelled amendment
(HB 54, 125, 479, 646, 650, 730, SB 2, 113, 276), and "Reported" 97 votes labelled amendment + committee-passage.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from oh.bills import OHBillScraper  # noqa: E402


def _labels(description, amended, cmte_name=None, result="Passed"):
    action = {
        "yeas": [1],
        "nays": [],
        "occurred": "2026-03-26T12:00:00",
        "chamber": "Senate",
        "cmte_name": cmte_name,
        "amended": amended,
        "description": description,
        "result": result,
        "revno": 7,
    }
    scraper = OHBillScraper.__new__(OHBillScraper)
    scraper.short_base_url = "http://x"
    scraper.legislators = {1: "A Member"}
    scraper.get = lambda url: types.SimpleNamespace(json=lambda: [action])
    scraper.warning = lambda *a, **k: None
    votes = list(scraper.scrape_votes_api(_fake_bill(), "136", {"number": "HB730"}))
    assert len(votes) == 1
    return votes[0].motion_classification


def _fake_bill():
    from openstates.scrape import Bill

    return Bill("HB 730", "136", "A title", chamber="upper")


@pytest.mark.parametrize("amended", [True, False])
def test_a_floor_passed_vote_is_passage_whether_or_not_the_bill_was_amended(amended):
    assert _labels("Passed", amended) == ["passage"]


def test_a_concurrence_is_not_passage_whether_or_not_the_bill_was_amended():
    # OPEN-1629: a vote on the other chamber's amendment never counts
    assert _labels("Concurred in Senate amendments", True) == []


def test_committee_reports_keep_their_labels():
    # the stored form is sorted: the replica shows {amendment,committee-passage} on the 97 reports
    assert _labels("Reported", True, cmte_name="Finance") == [
        "amendment",
        "committee-passage",
    ]
    assert _labels("Reported", False, cmte_name="Finance") == ["committee-passage"]
