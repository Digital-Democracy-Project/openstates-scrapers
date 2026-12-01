"""OPEN-1188: a Wyoming run given start= reads only the bills whose last action is on or after the day before it.

fixtures/wy_open1188/bill_list_cut.json is six real rows (HB 1, HB 2, HJ 1, SF 1, SF 2, SJ 1) of the list
lsoservice.wyoleg.gov/api/BillInformation?$filter=Year eq 2026 read 2026-12-01 (335 bills; each row has lastActionDate,
a day with no time, and lastAction). Their last-action days: HB1 03-02, HB2 03-05, SF1 03-09, SF2 03-03, HJ1 02-09, SJ1 02-27.
"""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.exceptions import EmptyScrape  # noqa: E402
from wy import Wyoming  # noqa: E402
from wy.bills import WYBillScraper  # noqa: E402
import types  # noqa: E402

LIST = json.load(
    open(
        os.path.join(
            os.path.dirname(__file__), "fixtures", "wy_open1188", "bill_list_cut.json"
        )
    )
)


def run(rows=LIST, **kw):
    """(bills read, the scraper) over a fake site serving `rows` as the list."""
    scraper = WYBillScraper(Wyoming(), "/tmp/")
    scraper.get = lambda url, *a, **k: types.SimpleNamespace(
        content=json.dumps(rows).encode()
    )
    read = []
    scraper.scrape_bill = lambda bill_num, session: iter(
        read.append(bill_num) or [bill_num]
    )
    out = list(scraper.scrape(session="2026", **kw))
    return sorted(read), out


def test_the_expected_days_are_the_saved_rows():
    got = {b["billNum"]: b["lastActionDate"][:10] for b in LIST}
    assert got == {
        "HB0001": "2026-03-02",
        "HB0002": "2026-03-05",
        "HJ0001": "2026-02-09",
        "SF0001": "2026-03-09",
        "SF0002": "2026-03-03",
        "SJ0001": "2026-02-27",
    }


def test_without_start_every_bill_is_read():
    read, _ = run()
    assert read == ["HB0001", "HB0002", "HJ0001", "SF0001", "SF0002", "SJ0001"]


def test_start_reads_only_bills_with_a_last_action_on_or_after_the_day_before():
    # start 2026-03-04T10:00 UTC: the day before is 03-03, so SF2 (03-03), HB2 (03-05) and SF1 (03-09) are read
    read, _ = run(start="2026-03-04T10:00:00")
    assert read == ["HB0002", "SF0001", "SF0002"]


def test_the_cutoff_day_itself_counts_and_the_day_before_it_does_not():
    read, _ = run(start="2026-03-03T00:00:00")  # cutoff 03-02: HB1 (03-02) is in
    assert "HB0001" in read and "SJ0001" not in read and "HJ0001" not in read
    read, _ = run(start="2026-03-04T00:00:00")  # cutoff 03-03: HB1 (03-02) is out
    assert "HB0001" not in read


def test_a_quiet_window_is_an_empty_scrape():
    with pytest.raises(EmptyScrape):
        run(start="2026-12-01T00:00:00")


def test_a_start_that_is_not_a_date_is_a_full_walk_with_a_warning():
    scraper = WYBillScraper(Wyoming(), "/tmp/")
    warned = []
    scraper.warning = lambda m, *a: warned.append(m % a)
    assert scraper.start_cutoff("nonsense") is None
    assert warned and "invalid start" in warned[0]
    read, _ = run(start="nonsense")
    assert len(read) == 6


@pytest.mark.parametrize("missing", ["none", "blank", "unreadable", "absent"])
def test_a_bill_whose_date_cannot_be_read_is_read_not_skipped(missing):
    rows = copy.deepcopy(LIST)
    row = next(
        r for r in rows if r["billNum"] == "SJ0001"
    )  # an old bill, out of the window
    if missing == "none":
        row["lastActionDate"] = None
    elif missing == "blank":
        row["lastActionDate"] = ""
    elif missing == "unreadable":
        row["lastActionDate"] = "someday"
    else:
        del row["lastActionDate"]

    read, _ = run(rows, start="2026-03-04T10:00:00")

    assert "SJ0001" in read and "HJ0001" not in read


def test_one_chamber_is_filtered_the_same_way_and_quiet_is_judged_across_the_run():
    read, _ = run(start="2026-03-04T10:00:00", chamber="upper")
    assert read == ["SF0001", "SF0002"]
