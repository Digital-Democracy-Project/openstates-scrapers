"""OPEN-1150 / OPEN-1166: South Carolina's vote-history rows, read from the site's own cells, get their motion, result and label.

The two fixtures hold the real eleven cells of the one vote row on each of two vote-history pages (S 1162, the House's
114-0 "Passage of Bill"; S 1151, the Senate's 44-1 "2nd Reading"), as the production agent read them from the saved pages
(note 62eac95, 2026-12-01). The table around the cells is rebuilt (two header rows). Only these two wordings have been seen:
every other wording is a constructed text and says so.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from classify_motion import classify_motion  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from sc.bills import SCBillScraper  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "sc_open1150")
VURL = (
    "https://www.scstatehouse.gov/votehistory.php?type=BILL&session=126&bill_number=1"
)


def run(name, chamber="lower"):
    with open(os.path.join(FIXTURES, name)) as fh:
        html = fh.read()
    s = SCBillScraper.__new__(SCBillScraper)
    s.warnings = []
    s.warning = lambda message, *a: s.warnings.append(message % a)
    s._seen_vote_ids = set()
    s.get = lambda url, *a, **k: type("R", (), {"text": html})()
    s.scrape_rollcall = (
        lambda vote, url: None
    )  # the roll call PDF is not what is tested
    bill = Bill("S 1", "126", "A bill", chamber="upper")
    (vote,) = list(s.scrape_vote_history(bill, VURL))
    return vote, s.warnings


def test_s1162_the_house_passage_of_bill_is_a_passed_114_to_0_passage():
    vote, warnings = run("vote_page_S1162.html")

    assert vote.motion_text == "Passage of Bill"
    assert vote.result == "pass"
    assert vote.motion_classification == ["passage"]
    assert (
        vote.as_dict()["organization"] == '~{"classification": "lower"}'
        and vote.start_date == "2026-05-12"
    )
    assert [(c["option"], c["value"]) for c in vote.counts] == [
        ("yes", 114),
        ("no", 0),
        ("other", 10),
    ]
    assert warnings == []


def test_s1151_the_senate_second_reading_is_a_passed_44_to_1_vote_that_is_not_passage():
    vote, warnings = run("vote_page_S1151.html")

    assert vote.motion_text == "2nd Reading"
    assert vote.result == "pass"
    assert vote.motion_classification == []
    assert (
        vote.as_dict()["organization"] == '~{"classification": "upper"}'
        and vote.start_date == "2026-05-05"
    )
    assert [(c["option"], c["value"]) for c in vote.counts] == [
        ("yes", 44),
        ("no", 1),
        ("other", 1),
    ]
    assert warnings == []


@pytest.mark.parametrize(
    "text,expected",
    [
        # seen on the real pages
        ("Passage of Bill", ["passage"]),
        ("2nd Reading", []),
        # case and padding do not matter
        ("PASSAGE OF BILL", ["passage"]),
        ("2nd reading", []),
        # constructed, not seen: unseen wordings keep the label the scraper gave every row before this rule (passage)
        ("3rd Reading", ["passage"]),
        ("Passage of Bill as Amended", ["passage"]),
        ("", ["passage"]),
    ],
)
def test_the_sc_wordings(text, expected):
    assert classify_motion("sc", text) == expected
