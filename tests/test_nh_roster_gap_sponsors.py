"""OPEN-1030 (roster gap): sponsors who are former members and missing from legislators.txt.

A carried-over New Hampshire bill has no billinfo page, so its sponsors come from LsrSponsors.txt.
Three former members (employee ids 909 Michael Vose, 692 Glenn Cordelli, 9079 Donald Bouchard) are
absent from legislators.txt, so their rows were dropped and six bills were one sponsor short of the
legislature's page: HB221 (6), HB232 (10), HB303 (4), HB454 (4), HB748 (5), HCR11 (9).

The fixtures are real: the six bills' LsrSponsors.txt rows, the legislators.txt rows of their
sponsors (the three ids left out, as NH serves it), and the Sponsors section of each bill's legacy
bill_status page, all read from gc.nh.gov on 2026-12-11. scraper.get serves them; no request is made.
"""
import os
import sys
from unittest import mock

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nh import NewHampshire  # noqa: E402
from nh.bills import NHBillScraper  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "nh_roster_gap")
SESSION = "2026"
# bill id -> (lsr, body, sponsors the legislature's page lists)
SIX = {
    "HB221": ("0263", "H", 6),
    "HB232": ("0296", "H", 10),
    "HB303": ("0450", "H", 4),
    "HB454": ("0910", "H", 4),
    "HB748": ("0091", "H", 5),
    "HCR11": ("0832", "H", 9),
}
# a bill whose sponsors are all on the roster (employee ids 768, 901 of legislators.txt below)
ROSTERED = {"HB900": ("9001", "H", 2)}
PRIME_ON_PAGE = {
    "HB221": "Michael Harrington",
    "HB232": "Mark Pearson",
    "HB303": "Brian Sullivan",
    "HB454": "Thomas Walsh",
    "HB748": "Kevin Verville",
    "HCR11": "Gregory Hill",
}


def fixture(name):
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return f.read()


EXTRA_ROSTER = b"768|Rollins|Skip|A.|H|1025\n901|Osborne|Jason|M.|H|2001\n"
EXTRA_ROWS = b"2026|9001|1|768|1\n2026|9001|2|901|0\n"


def lsrs_txt(bills):
    lines = []
    for bill_id, (lsr, body, _) in bills.items():
        fields = [""] * 36
        fields[0], fields[1], fields[2], fields[3] = SESSION, lsr, "t " + bill_id, body
        number = bill_id.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        fields[9] = bill_id[: -len(number)] + " " + number
        fields[10] = bill_id
        lines.append("|".join(fields))
    lines += ["padding|" + "x" * 80] * 20  # the scraper refuses a file under 1 KB
    return "\n".join(lines).encode()


def run(status_page=None, sponsor_rows=None):
    """Scrape the bills. status_page(bill_id) -> bytes, or raises; None serves the real pages."""
    bills = {**SIX, **ROSTERED}
    status_requests = []

    def get(url, **kwargs):
        resp = mock.Mock()
        if "LSRs.txt" in url:
            resp.content = lsrs_txt(bills)
        elif "LsrSponsors.txt" in url:
            resp.content = sponsor_rows or fixture("LsrSponsors.txt") + EXTRA_ROWS
        elif "legislators.txt" in url:
            resp.content = fixture("legislators.txt") + EXTRA_ROSTER
        elif "bill_status.aspx" in url:
            bill_id = url.rsplit("txtbillnumber=", 1)[1]
            status_requests.append(bill_id)
            resp.content = (
                status_page(bill_id)
                if status_page
                else fixture(f"status_{bill_id}.html")
            )
        elif "bill_docket.aspx" in url:
            resp.content = b"<html><head><title>x</title></head><body><table id='Table1'></table></body></html>"
        elif "byAnyMember" in url:
            resp.content = b"<html><body></body></html>"
        else:  # LsrsOnly.txt (no billinfo page for any bill), Docket.txt, ...
            resp.content = b""
        return resp

    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    scraper.get = get
    result = {b.identifier: b for b in scraper.scrape(session=SESSION)}
    return result, status_requests


def test_the_six_bills_read_the_page_counts():
    bills, _ = run()
    got = {b: len(bills[b].sponsorships) for b in SIX}
    assert got == {b: n for b, (_, _, n) in SIX.items()}
    assert [got[b] for b in SIX] == [6, 10, 4, 4, 5, 9]


@pytest.mark.parametrize(
    "bill_id,name", [("HB221", "Michael Vose"), ("HB454", "Michael Vose")]
)
def test_vose_cordelli_bouchard_are_named_from_the_page(bill_id, name):
    bills, _ = run()
    assert name in [s["name"] for s in bills[bill_id].sponsorships]


def test_each_former_member_is_a_named_cosponsor():
    bills, _ = run()
    for bill_id, name in [
        ("HB232", "Glenn Cordelli"),
        ("HB748", "Glenn Cordelli"),
        ("HCR11", "Glenn Cordelli"),
        ("HB303", "Donald Bouchard"),
    ]:
        mine = [s for s in bills[bill_id].sponsorships if s["name"] == name]
        assert len(mine) == 1 and mine[0]["primary"] is False


def test_prime_sponsor_is_the_one_the_page_marks_and_only_one():
    bills, _ = run()
    for bill_id, prime in PRIME_ON_PAGE.items():
        primaries = [s["name"] for s in bills[bill_id].sponsorships if s["primary"]]
        assert primaries == [prime]


def test_a_fully_rostered_bill_is_unchanged_and_asks_for_no_page():
    bills, status_requests = run()
    assert [(s["name"], s["primary"]) for s in bills["HB900"].sponsorships] == [
        ("Skip A. Rollins", True),
        ("Jason M. Osborne", False),
    ]
    assert "HB900" not in status_requests
    assert sorted(status_requests) == sorted(SIX)


def test_a_page_with_a_different_count_keeps_only_the_rostered_sponsors():
    # one sponsor fewer than LsrSponsors.txt has rows for: not trusted, nothing invented
    def short(bill_id):
        page = fixture(f"status_{bill_id}.html").decode()
        first, _, rest = page.partition('<li class="sponsor sponsor--house">')
        second, _, rest2 = rest.partition('<li class="sponsor sponsor--house">')
        return (first + '<li class="sponsor sponsor--house">' + rest2).encode()

    bills, _ = run(status_page=short)
    # roster-named only, as before the fix: one short of the rows (6 rows -> 5)
    assert len(bills["HB221"].sponsorships) == 5
    assert "Michael Vose" not in [s["name"] for s in bills["HB221"].sponsorships]


def test_an_unreachable_page_keeps_the_rostered_sponsors_and_the_run_goes_on():
    def boom(bill_id):
        raise requests.exceptions.ConnectionError("dropped")

    bills, _ = run(status_page=boom)
    assert len(bills["HB221"].sponsorships) == 5
    assert len(bills["HB900"].sponsorships) == 2
    assert len(bills) == 7


def test_an_empty_page_keeps_the_rostered_sponsors():
    bills, _ = run(status_page=lambda b: b"<html><head></head></html>")
    assert len(bills["HB232"].sponsorships) == 9
