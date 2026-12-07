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


def test_s1151_the_senate_second_reading_is_a_passed_44_to_1_passage_vote():
    vote, warnings = run("vote_page_S1151.html")

    assert vote.motion_text == "2nd Reading"
    assert vote.result == "pass"
    assert vote.motion_classification == ["passage"]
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
        # seen on the real pages (OPEN-1150)
        ("Passage of Bill", ["passage"]),
        ("2nd Reading", ["passage"]),  # OPEN-1381 (Ramon): the Senate's passage vote
        # case and padding do not matter
        ("PASSAGE OF BILL", ["passage"]),
        ("2nd reading", ["passage"]),
        # OPEN-1363: every text below is a real motion_text of the 2,053 South Carolina vote events on the Mac replica
        # (openstates_rds_repl_20260911). The whole chamber's final votes are passage ...
        ("3rd Reading", ["passage"]),
        ("Passage of Joint Resolution", ["passage"]),
        ("Adopt Concurrent Resolution", ["passage"]),
        ("Adopt House Resolution", ["passage"]),
        ("to adopt the Resolution", ["passage"]),
        ("Override Veto by the Governor", ["passage"]),
        ("to override the veto", ["passage"]),
        # ... including the whole chamber adopting a conference report (Ramon, OPEN-1382: counts)
        ("Adopt Conference Report", ["passage"]),
        ("to adopt the conference report", ["passage"]),
        ("Adopt Free Conference Report", ["passage"]),
        ("to adopt the free conference report", ["passage"]),
        # OPEN-1382 (Ramon, 2026-12-07): concurring is a vote only on the other chamber's amendments, not passage
        ("Concur in Senate Amendments", []),
        ("to concur", []),
        # amendment votes
        ("Adopt Amendment 5 Amendment number 5", []),
        ("Adopt Amendment 12A Amendment number 12A", []),
        ("to adopt amendment Amendment number 3", []),
        ("to adopt amendment", []),
        ("Table Amendment 3 Amendment number 3", []),
        ("to lay on the table Amendment number 2", []),
        ("to lay on the table", []),
        ("to take up amendment 4 on third reading", []),
        ("to allow amendment on third reading Amendment number 7", []),
        # budget sections (a section of the appropriations bill is not the bill)
        ("to adopt section 12 - DEPARTMENT OF EDUCATION - X", []),
        ("to adopt section 5 \u2013 PORTS AUTHORITY", []),
        ("Adopt Section 1, Part 1A", []),
        ("Passage of Section 3, Part 1B", []),
        ("Passage of SectionNE, Part 1A", []),
        # table / reconsider / recommit motions
        ("Table Motion to Reconsider", []),
        ("Table Motion to Recommit", []),
        ("Table Motion to Adjourn Debate", []),
        ("Table Motion to Appeal the Speakers ruling", []),
        ("Table Motin to Reconsider the Vote", []),
        ("Table cloture", []),
        ("Reconsider the Vote", []),
        # procedure
        ("Adjourn For The Day", []),
        ("Commit", []),
        ("Recommit bill", []),
        ("Motion to Recommit", []),
        ("Continue", []),
        ("Motion to Continue", []),
        ("to continue the Bill", []),
        ("Recede", []),
        ("Motion to Recede", []),
        ("Recede until 8:00 p.m.", []),
        ("to recede for 10 minutes", []),
        ("motion to suspend Rule 15", []),
        ("Waive Rule 5.15 Printing", []),
        ("Rule 15B", []),
        ("Proviso to 1.2", []),
        ("Grant Free Conference Powers", []),
        ("to grant free conference powers", []),
        ("Invoke the Previous Question (Cloture)", []),
        ("Cloture Motion", []),
        ("to set for Special Order", []),
        # an unseen wording is unclassified, never passage (the default is null since OPEN-1363)
        ("Passage of Bill as Amended", []),
        ("Something nobody has seen", []),
        ("", []),
    ],
)
def test_the_sc_wordings(text, expected):
    assert classify_motion("sc", text) == expected
