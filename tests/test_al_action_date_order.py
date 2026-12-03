"""OPEN-1198: Alabama actions are stored in date order.

The five bills below (HB 307, HB 208, SB 248, SJR 13, HJR 4) were the only Alabama 2026RS bills
(5 of 1,507) whose stored actions were not in date order. Their action lists are the real stored
rows read from the Mac replica on 2026-12-02 (tests/fixtures/al_2026rs/stored_actions_mixed_order_five.json,
description and day, in stored order). ALISON hands the rows newest first, so the test feeds them
back in reverse. ALISON's own reply for these five is not saved (its site refused a fetch with a 403).
No test makes a live call.
"""
import json
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from al import Alabama  # noqa: E402
from al.bills import ALBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "al_2026rs")
with open(os.path.join(FIXTURES, "stored_actions_mixed_order_five.json")) as f:
    STORED = json.load(f)


def row(day, matter):
    return {
        "instrumentNbr": "X",
        "calendarDate": day,
        "body": "House",
        "matter": matter,
        "amdSub": None,
        "amdSubFileUrl": None,
        "committee": None,
        "nays": None,
        "yeas": None,
        "voteType": None,
        "voteTitle": None,
        "rollCallNbr": None,
        "sessionAbbreviation": "2026RS",
    }


def scraped(bill_id, stored):
    reply = {
        "data": {
            "histories": {"data": [row(d, m) for d, m in reversed(stored)]},
            "fiscalNotes": {"data": []},
            "birs": {"data": []},
        }
    }
    scraper = ALBillScraper(Alabama(), "/tmp/")
    scraper.post = lambda *a, **k: mock.Mock(content=json.dumps(reply).encode())
    bill = Bill(bill_id, "2026rs", "A title", chamber="lower", classification="bill")
    scraper.scrape_rest(
        bill,
        {"instrumentNbr": "X", "sessionAbbreviation": "2026RS", "prefiledDate": None},
    )
    return [(str(a["date"])[:10], a["description"]) for a in bill.actions]


@pytest.mark.parametrize("bill_id", sorted(STORED))
def test_the_five_bills_are_stored_in_date_order(bill_id):
    stored = [tuple(x) for x in STORED[bill_id]]
    # the saved rows really are in mixed order (a test of a sorted list proves nothing)
    assert [d for d, _ in stored] != sorted(d for d, _ in stored)
    out = scraped(bill_id, [list(x) for x in stored])
    assert [d for d, _ in out] == sorted(d for d, _ in stored)
    # nothing lost or invented
    assert sorted(out) == sorted(stored)
    # a day's own order is ALISON's order (OPEN-528): the sort is stable
    for day in {d for d, _ in stored}:
        assert [m for d, m in out if d == day] == [m for d, m in stored if d == day]


def test_hb307_delivered_to_governor_comes_before_enrolled_by_date():
    out = scraped("HB 307", STORED["HB 307"])
    names = [m for _, m in out]
    assert names.index("Delivered to Governor") < names.index("Enrolled")
    assert out[-1][1] == "Enacted"


def test_an_already_sorted_list_is_unchanged():
    stored = [["2026-01-01", "a"], ["2026-01-01", "b"], ["2026-01-02", "c"]]
    assert scraped("HB 1", stored) == [tuple(x) for x in stored]
