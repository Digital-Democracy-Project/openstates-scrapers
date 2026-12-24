"""OPEN-1820: New Mexico takes start= and skips a bill whose newest action is older than it, before any page is read.

Everything is faked (no network): the LegInfo tables are small dicts shaped like the real columns (tests/fixtures/nm_2026 holds
real rows of the Actions table), and `get` answers the listing directories (one file per bill) and the bill pages, counting every
bill-page request. `start` is the collector's own form, YYYY-MM-DDTHH:MM:SS."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.exceptions import EmptyScrape  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

from nm import NewMexico  # noqa: E402
from nm import bills as nm_bills  # noqa: E402
from nm.bills import NMBillScraper  # noqa: E402

PAGE_MARK = "Legislation/Legislation?"
START = (
    "2026-03-10T12:00:00"  # the cutoff day is 2026-03-09 (the day before: start is UTC)
)

# BillID, newest action's EntryDate (MM/DD/YY) or None for "no actions"
BILLS = {
    "old": ("H     1", ["02/01/26 10:00:00", "03/08/26 09:00:00"]),
    "on_cutoff_day": ("H     2", ["03/09/26 00:00:01"]),
    "newer": ("H     3", ["02/01/26 10:00:00", "03/20/26 09:00:00"]),
    "no_actions": ("H     4", []),
    "out_of_order": ("H     5", ["03/25/26 09:00:00", "01/05/26 09:00:00"]),
}


def tables():
    legislation = []
    for _, (bill_id, _) in BILLS.items():
        legislation.append(
            {
                "BillID": bill_id,
                "Chamber": "H",
                "LegType": "B",
                "LegNo": bill_id.split()[-1],
                "Title": "t",
                "SponsorCode": "S1",
                "SponsorCode2": "",
                "SponsorCode3": "",
                "SponsorCode4": "",
                "SponsorCode5": "",
                "SubjectCode1": "",
                "SubjectCode2": "",
                "SubjectCode3": "",
            }
        )
    actions = []
    key = 0
    for _, (bill_id, dates) in BILLS.items():
        for seq, date in enumerate(dates, 1):
            key += 1
            actions.append(
                {
                    "BillID": bill_id,
                    "Sequence": str(seq),
                    "KeyID": str(key),
                    "EntryDate": date,
                    "LocationCode": "HFLR",
                    "ActionCode": "7601",
                    "Referral": "",
                    "Succeeding": "",
                }
            )
    return {
        "Legislation": legislation,
        "Actions": actions,
        "tblSponsors": [{"SponsorCode": "S1", "FullName": "A Member"}],
        "TblSubjects": [],
        "TblLocations": [],
        "tblActions": [],
    }


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(nm_bills.time, "sleep", lambda s: None)


def make_scraper(data=None):
    data = data if data is not None else tables()
    s = NMBillScraper(NewMexico(), "/tmp/")
    s.calls = []
    s._init_mdb = lambda session: None

    class Resp:
        def __init__(self, text):
            self.text = text

    def get(url, **kwargs):
        s.calls.append(url)
        if PAGE_MARK in url:
            return Resp("<html><body>no dates</body></html>")
        links = "".join(
            "<a>{}</a>".format(f)
            for f in ["[To Parent Directory]"]
            + ["HB{:04d}.pdf".format(n) for n in range(1, 6)]
        )
        return Resp("<html><body>{}</body></html>".format(links))

    s.get = get
    s.access_to_csv = lambda name: iter(data[name])
    return s


def run(start=None, data=None, chamber="lower"):
    s = make_scraper(data)
    out = list(s.scrape(chamber=chamber, session="2026", start=start))
    pages = [u for u in s.calls if PAGE_MARK in u]
    return [b.identifier for b in out], pages, s


def numbers(pages):
    return sorted(int(p.split("legNo=")[1].split("&")[0]) for p in pages)


def test_a_bill_before_start_is_not_emitted_and_its_page_is_never_requested():
    ids, pages, _ = run(START)
    assert "HB1" not in ids
    assert 1 not in numbers(pages)


def test_bills_with_a_newer_action_are_kept_and_read():
    ids, pages, _ = run(START)
    # HB 2 (action on the cutoff day), HB 3, and HB 5 (newest by date, though its first row in order is older)
    assert {"HB2", "HB3", "HB5"} <= set(ids)
    assert {2, 3, 5} <= set(numbers(pages))


def test_a_bill_with_no_actions_is_kept():
    ids, pages, _ = run(START)
    assert "HB4" in ids
    assert 4 in numbers(pages)


def test_an_unreadable_action_date_keeps_the_bill():
    s = make_scraper()
    bills = {"H1": Bill("HB1", "2026", "t", chamber="lower")}
    bills["H1"].add_action("x", "not-a-date", chamber="lower")
    assert NMBillScraper.changed_since(bills["H1"], s.start_cutoff(START)) is True


def test_an_action_with_no_date_key_keeps_the_bill():
    bill = Bill("HB1", "2026", "t", chamber="lower")
    bill.add_action("x", "2026-01-01", chamber="lower")
    del bill.actions[0]["date"]
    assert (
        NMBillScraper.changed_since(bill, NMBillScraper.start_cutoff(None, START))
        is True
    )


def test_exactly_the_old_bill_is_dropped():
    ids, pages, _ = run(START)
    assert sorted(ids) == ["HB2", "HB3", "HB4", "HB5"]
    assert numbers(pages) == [2, 3, 4, 5]


def test_no_start_is_the_full_walk_as_before():
    ids, pages, _ = run(None)
    assert sorted(ids) == ["HB1", "HB2", "HB3", "HB4", "HB5"]
    assert numbers(pages) == [1, 2, 3, 4, 5]


def test_an_unparseable_start_is_a_full_walk():
    ids, _, _ = run("yesterday")
    assert sorted(ids) == ["HB1", "HB2", "HB3", "HB4", "HB5"]


def test_dry_mode_plans_only_the_kept_bills(monkeypatch):
    monkeypatch.setenv("NM_SCRAPE_PAGE_DATES", "dry")
    ids, pages, s = run(START)
    assert pages == []
    assert sorted(p.split("legNo=")[1].split("&")[0] for p in s.planned_pages) == [
        "2",
        "3",
        "4",
        "5",
    ]


def test_the_off_switch_reads_no_page_and_still_drops_the_old_bill(monkeypatch):
    monkeypatch.setenv("NM_SCRAPE_PAGE_DATES", "off")
    ids, pages, _ = run(START)
    assert pages == []
    assert "HB1" not in ids


def test_nothing_newer_than_start_is_an_empty_scrape_not_a_failure():
    data = tables()
    data["Legislation"] = [r for r in data["Legislation"] if r["BillID"] == "H     1"]
    data["Actions"] = [r for r in data["Actions"] if r["BillID"] == "H     1"]
    s = make_scraper(data)
    with pytest.raises(EmptyScrape):
        list(s.scrape(chamber="lower", session="2026", start=START))
    assert [u for u in s.calls if PAGE_MARK in u] == []


def test_known_gap_a_new_version_without_a_new_action_is_skipped():
    """OPEN-1820 known gap, pinned so a change of behaviour is seen: HB 1 has a new version file in the listing, but its
    newest action is old, so the incremental run skips it (it waits for the next full walk)."""
    ids, _, s = run(START)
    assert "HB1" not in ids
