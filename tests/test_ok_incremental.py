"""OPEN-1188: an Oklahoma run given start= reads only the bills whose list Date is on or after the day before it.

fixtures/ok_open1188/senate_list_cut.html is eight real rows of the list webapps.oklegislature.gov answers to the search form
(session 2600, Senate bills, read 2026-12-01; about 2,200 rows), with the list's own header row and row markup. Their Dates:
SB1 02/04/2025, SB10 02/04/2025, SB100 02/04/2025, SB900 03/06/2025, SB500 05/05/2025, SB1000 05/28/2025, SB3 04/30/2026,
SB2 05/14/2026.
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ok  # noqa: E402
import ok.bills as ok_bills  # noqa: E402
from openstates.exceptions import EmptyScrape  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "ok_open1188")
LIST = open(os.path.join(FIX, "senate_list_cut.html")).read()
FORM = '<html><body><form><input type="hidden" name="__VIEWSTATE" value="x"/></form></body></html>'


def run(monkeypatch, page=LIST, chamber="upper", **kw):
    """(bill ids read, in list order, the scraper) over a fake site: the search form, then `page` as its answer. `page`
    may be a dict {"S": Senate list, "H": House list} for a run over both chambers."""

    class Session:
        cookies = types.SimpleNamespace(get=lambda name: "abc")

        def get(self, url, **k):
            return types.SimpleNamespace(text=FORM)

        def post(self, url, data=None, **k):
            asked = data["lbxTypes"][0][0]  # "S" or "H": the chamber's letter
            return types.SimpleNamespace(
                text=page[asked] if isinstance(page, dict) else page
            )

    monkeypatch.setattr(
        ok_bills, "checked_requests", types.SimpleNamespace(Session=Session)
    )
    s = ok_bills.OKBillScraper(ok.Oklahoma(), "/tmp")
    s.warnings = []
    s.warning = lambda m, *a: s.warnings.append(m % a if a else m)
    s.info = lambda *a, **k: None
    s.scrape_subjects = lambda chamber, session: None
    read = []
    s.scrape_bill = lambda chamber, session, bill_id, url: iter(
        read.append(bill_id) or []
    )
    list(s.scrape(chamber=chamber, session="2026", **kw))
    return read, s


def test_without_start_every_bill_is_read(monkeypatch):
    read, _ = run(monkeypatch)
    assert read == ["SB1", "SB2", "SB3", "SB10", "SB100", "SB500", "SB900", "SB1000"]


def test_start_reads_only_bills_dated_on_or_after_the_day_before(monkeypatch):
    # start 2026-04-30T09:00 UTC: the day before is 04-29, so SB3 (04/30/2026) and SB2 (05/14/2026) are read
    read, _ = run(monkeypatch, start="2026-04-30T09:00:00")
    assert read == ["SB2", "SB3"]


def test_the_cutoff_day_itself_counts_and_the_day_before_it_does_not(monkeypatch):
    read, _ = run(monkeypatch, start="2026-05-14T00:00:00")  # cutoff 05-13
    assert read == ["SB2"]
    read, _ = run(monkeypatch, start="2026-05-15T00:00:00")  # cutoff 05-14: SB2 is in
    assert read == ["SB2"]
    with pytest.raises(EmptyScrape):  # cutoff 05-15: nothing is that new
        run(monkeypatch, start="2026-05-16T00:00:00")


def test_a_quiet_window_is_an_empty_scrape(monkeypatch):
    with pytest.raises(EmptyScrape):
        run(monkeypatch, start="2026-12-01T00:00:00")


def test_a_start_that_is_not_a_date_is_a_full_walk_with_a_warning(monkeypatch):
    read, s = run(monkeypatch, start="nonsense")
    assert len(read) == 8
    assert any("invalid start" in w for w in s.warnings)


@pytest.mark.parametrize("damage", ["blank", "unreadable", "missing cell"])
def test_a_row_whose_date_cannot_be_read_is_read_not_skipped(monkeypatch, damage):
    old = '<td valign="top">02/04/2025</td>'  # SB1's, SB10's and SB100's day
    assert LIST.count(old) == 3
    if damage == "blank":
        page = LIST.replace(old, '<td valign="top"></td>', 1)
    elif damage == "unreadable":
        page = LIST.replace(old, '<td valign="top">someday</td>', 1)
    else:
        page = LIST.replace(old, "", 1)
    read, _ = run(monkeypatch, page, start="2026-04-30T09:00:00")
    assert read == ["SB1", "SB2", "SB3"]


def test_quiet_is_judged_across_both_chambers_not_per_chamber(monkeypatch):
    # the Senate list has nothing new since 2026-05-16, the House list has one bill dated 05/20/2026
    house = LIST.replace("SB2<", "HB2<").replace("05/14/2026", "05/20/2026")
    read, _ = run(
        monkeypatch, {"S": LIST, "H": house}, chamber=None, start="2026-05-16T00:00:00"
    )
    assert read == ["HB2"]

    with pytest.raises(EmptyScrape):  # both quiet
        run(
            monkeypatch,
            {"S": LIST, "H": LIST},
            chamber=None,
            start="2026-05-21T00:00:00",
        )
