"""OPEN-1188: an Alaska run given start= reads only the bills whose Status Date is on or after the day before it.

fixtures/ak_open1188/range_list_cut.html is eight real rows of https://www.akleg.gov/basis/Bill/Range/34 read 2026-12-01
(857 bills; the table has Bill, Short Title, Prime Sponsor(s), Current Status and Status Date columns), with the page's
own header row. Their Status Dates: HB4 02/09/2026, HB20 03/05/2026, HCR31 05/22/2026, HB1 05/30/2026, HCR4 09/22/2026,
SB1 01/28/2025, SB2 and SB3 01/22/2025.
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ak.bills import AKBillScraper  # noqa: E402
from openstates.exceptions import EmptyScrape  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "ak_open1188")
LIST = open(os.path.join(FIX, "range_list_cut.html")).read()


def run(page=LIST, **kw):
    """(bill ids read, in list order) over a fake site serving `page` as the list."""
    s = AKBillScraper.__new__(AKBillScraper)
    s.warnings = []
    s.warning = lambda m, *a: s.warnings.append(m % a if a else m)
    s.info = lambda *a, **k: None
    read = []
    s.get = lambda url, **k: types.SimpleNamespace(
        text="<html></html>" if "Committee" in url else page
    )
    s.scrape_bill = lambda chamber, session, bill_id, *a: iter(
        read.append(bill_id) or []
    )
    list(s.scrape(session="34", **kw))
    return read, s


def test_without_start_every_bill_is_read():
    read, _ = run()
    assert sorted(read) == ["HB1", "HB20", "HB4", "HCR31", "HCR4", "SB1", "SB2", "SB3"]


def test_start_reads_only_bills_with_a_status_date_on_or_after_the_day_before():
    # start 2026-05-23T08:00 UTC: the day before is 05-22, so HCR31 (05/22), HB1 (05/30) and HCR4 (09/22) are read
    read, _ = run(start="2026-05-23T08:00:00")
    assert sorted(read) == ["HB1", "HCR31", "HCR4"]


def test_the_cutoff_day_itself_counts_and_the_day_before_it_does_not():
    read, _ = run(start="2026-05-23T00:00:00")  # cutoff 05-22
    assert "HCR31" in read
    read, _ = run(start="2026-05-24T00:00:00")  # cutoff 05-23
    assert "HCR31" not in read and "HB1" in read


def test_a_quiet_window_is_an_empty_scrape():
    with pytest.raises(EmptyScrape):
        run(start="2026-12-01T00:00:00")


def test_a_start_that_is_not_a_date_is_a_full_walk_with_a_warning():
    read, s = run(start="nonsense")
    assert len(read) == 8
    assert any("invalid start" in w for w in s.warnings)


@pytest.mark.parametrize("damage", ["blank", "unreadable", "missing cell"])
def test_a_row_whose_date_cannot_be_read_is_read_not_skipped(damage):
    old = "01/22/2025"  # SB2's and SB3's day
    if damage == "blank":
        page = LIST.replace(old, "", 1)
    elif damage == "unreadable":
        page = LIST.replace(old, "someday", 1)
    else:
        i = LIST.index(old)
        j = LIST.rindex('<td class="col05">', 0, i)
        page = LIST[:j] + LIST[i + len(old) + len("</td>") :]
    read, _ = run(page, start="2026-05-23T08:00:00")
    assert "SB2" in read and "SB3" not in read and "HB4" not in read
