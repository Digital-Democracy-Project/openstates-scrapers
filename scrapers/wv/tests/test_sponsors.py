"""
OPEN-1349: West Virginia prints bare surnames ("Martin", "Phillips") and sometimes an
initial without a period ("Ward, B"). Two things must hold for the importer to link them:
every sponsorship carries the bill's chamber (so "Martin" means the delegate on a House
bill and the senator on a Senate bill), and "Ward, B" stays one sponsor instead of
becoming "Ward" and "B".
Pages: real wvlegislature.gov bill pages saved 2026-12-07 (HB 5427 prints "Ward, B" in the
middle of its list; HB 4129 prints a bare "Ward" last). No request is made.
Run directly: `python3 -m pytest scrapers/wv/tests/test_sponsors.py`
"""
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from ..bills import WVBillScraper

DATA = Path(__file__).parent / "testdata"


def _bill(page, chamber):
    scraper = WVBillScraper(
        {"name": "West Virginia"}, tempfile.mkdtemp(), strict_validation=False
    )
    scraper.get = lambda url, **kw: SimpleNamespace(text=(DATA / page).read_text())
    scraper.scrape_versions = lambda *a, **kw: iter(())
    scraper.scrape_amendments = lambda *a, **kw: None
    return next(
        scraper.scrape_bill(
            "2026", chamber, "HB 1", "title", "https://example.invalid/bill"
        )
    )


def _names(bill):
    return [(s["name"], s["classification"]) for s in bill.sponsorships]


def test_initial_without_period_stays_one_sponsor():
    bill = _bill("bill_2026_HB5427_sponsors.html", "lower")
    names = [n for n, _ in _names(bill)]
    assert "Ward, B" in names
    assert "B" not in names and "Ward" not in names
    # the ten printed cosponsors are ten sponsorships, in the printed order
    assert names[1:] == [
        "Butler",
        "Masters",
        "Phillips",
        "Martin",
        "Funkhouser",
        "Kimble",
        "Mallow",
        "Ward, B",
        "Jennings",
        "Holstein",
    ]
    assert _names(bill)[0] == ("Ridenour", "primary")


def test_bare_surname_after_the_list_is_unchanged():
    bill = _bill("bill_2026_HB4129_sponsors.html", "lower")
    assert [n for n, _ in _names(bill)][-1] == "Ward"
    assert len(bill.sponsorships) == 11


@pytest.mark.parametrize("chamber", ["lower", "upper"])
def test_every_sponsorship_carries_the_bills_chamber(chamber):
    bill = _bill("bill_2026_HB5427_sponsors.html", chamber)
    # the pseudo id the importer resolves: chamber is part of the lookup
    ids = [s["person_id"] for s in bill.sponsorships]
    assert len(ids) == 11
    assert all(f'"chamber": "{chamber}"' in i for i in ids), ids[:2]
