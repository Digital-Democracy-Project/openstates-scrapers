"""OPEN-670 / OPEN-1737: a Montana legislator record without `startDate` must not stop the run.

The 2026-12-16 nightly died with KeyError 'startDate' while reading api.legmt.gov/legislators/v1/legislators. The
record below is constructed (the real feed was not read): the field names are those scrape_legislators reads, and the
second record is the first with `startDate` removed.
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mt import bills as mt_bills  # noqa: E402
from test_mt_action_outcomes import OfflineScraper  # noqa: E402

FULL = {
    "id": 101,
    "firstName": "Ada",
    "lastName": "Example",
    "middleName": None,
    "namePrefix": "Rep.",
    "nameSuffix": None,
    "startDate": "2025-01-06",
    "endDate": None,
    "chamber": "HOUSE",
    "politicalParty": {"name": "Democratic"},
    "district": {"number": 12},
    "emailAddress": "ada@example.org",
    "position": None,
}


def run(monkeypatch, records):
    class Response:
        status_code = 200
        content = b"[]"

        def json(_):
            return records

    monkeypatch.setattr(mt_bills.requests, "get", lambda url, **kw: Response())
    scraper = OfflineScraper()
    scraper.warned = []
    scraper.warning = lambda message, *args: scraper.warned.append(message % args)
    scraper.legislators_by_id = {}
    scraper.scrape_legislators()
    return scraper


def test_record_with_start_date_is_unchanged(monkeypatch):
    s = run(monkeypatch, [FULL])
    assert s.legislators[0]["start_date"] == "2025-01-06"
    assert s.warned == []


def test_record_without_start_date_is_kept_with_empty_date_and_warned(monkeypatch):
    bare = copy.deepcopy(FULL)
    bare["id"] = 102
    del bare["startDate"]
    s = run(monkeypatch, [FULL, bare])
    assert [x["id"] for x in s.legislators] == [101, 102]
    assert s.legislators[1]["start_date"] is None
    assert s.legislators_by_id["102"] == "Rep. Ada Example"
    assert s.warned == [
        "MT legislators feed: 1 record(s) without startDate, start_date left empty: ids [102]"
    ]
