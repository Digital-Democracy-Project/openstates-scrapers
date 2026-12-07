"""OPEN-1367: Minnesota stores each bill's actions oldest first.

The bill page has a House action table and a Senate action table. The scraper used to store the House
table and then the Senate table, so a Senate-origin bill the Senate passed before the House did (SF 908:
Senate 2025-04-30, House 2025-05-12) stored the House passage first; 162 of the 10,588 bills of 2025-2026
(Mac replica, 2026-12-07) were out of date order and 60 never reached "passed one chamber".

The fixtures (tests/fixtures/mn_open1367/) are the House and Senate action blocks of the real revisor.mn.gov
bill pages, saved 2026-12-07: SF 908, SF 3432 (conference committee, Senate repassage), HF 4063 (House
origin, Senate passage and repassage), HF 2184. No test makes a live call.
"""
import os
import sys
from unittest import mock

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from mn.bills import MNBillScraper  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "mn_open1367")


def scrape(name, drop=None):
    with open(os.path.join(FIX, f"{name}.html"), encoding="utf-8") as f:
        doc = lxml.html.fromstring(f.read())
    if drop:  # simulate a bill with a single action table
        for el in doc.cssselect(f".{drop}"):
            el.getparent().remove(el)
    scraper = MNBillScraper.__new__(MNBillScraper)
    scraper.warning = mock.Mock()
    scraper.extract_vote_from_action = mock.Mock(return_value=None)
    bill = Bill(
        f"{name[:2]} {int(name[2:])}",
        "2025-2026",
        "t",
        chamber="upper" if name.startswith("S") else "lower",
    )
    scraper.extract_actions(bill, doc)
    return bill.actions


def dates(actions):
    return [str(a["date"]) for a in actions]


def descriptions(actions):
    return [a["description"] for a in actions]


def test_senate_origin_bill_passed_by_senate_first():
    actions = scrape("SF908")
    assert dates(actions) == sorted(dates(actions))
    desc = descriptions(actions)
    assert desc.index("Third reading Passed") < desc.index("Bill was passed")
    senate_pass = actions[desc.index("Third reading Passed")]
    house_pass = actions[desc.index("Bill was passed")]
    assert str(senate_pass["date"]) == "2025-04-30"
    assert str(house_pass["date"]) == "2025-05-12"
    # the origin chamber's table goes first on a shared day: the Senate acts, then the House receives
    assert desc.index("Third reading Passed") < desc.index("Received from Senate")


def test_house_origin_bill_house_then_senate():
    actions = scrape("HF4063")
    assert dates(actions) == sorted(dates(actions))
    desc = descriptions(actions)
    # 13 Senate rows + 12 House rows, less the undated "Chapter number" row
    assert len(actions) == 24
    assert str(actions[0]["date"]) == "2026-03-09"
    # two Senate passage lines (passed, then reconsidered and repassed) keep their page order
    assert desc.index("Third reading Passed") < desc.index("Bill repassed")


def test_conference_bill_with_both_chambers_acting_on_one_day():
    actions = scrape("SF3432")
    assert dates(actions) == sorted(dates(actions))
    desc = descriptions(actions)
    # 25 + 25 table rows, less the House "Chapter number" and the Senate "Effective date various dates"
    # (no date to store): nothing else is lost
    assert len(actions) == 48
    # the Senate table starts in 2025 and the House table in 2026
    assert str(actions[0]["date"]) == "2025-04-24"
    # within the shared day 2026-05-07 the Senate (origin) rows precede the House rows
    day = [d for d, dt in zip(desc, dates(actions)) if dt == "2026-05-07"]
    assert day[0].startswith("Returned from House with amendment")
    assert day[-1].startswith("House conferees")


def test_house_table_only():
    actions = scrape("HF2184", drop="senate")
    assert dates(actions) == sorted(dates(actions))
    assert len(actions) == 11
    assert descriptions(actions)[0].startswith("Introduction")


def test_senate_table_only():
    actions = scrape("SF908", drop="house")
    assert dates(actions) == sorted(dates(actions))
    assert descriptions(actions)[-1].startswith("Effective date")


def test_same_day_actions_of_one_table_keep_page_order():
    actions = scrape("SF908")
    desc = descriptions(actions)
    assert desc.index("Special Order") < desc.index("Third reading Passed")
