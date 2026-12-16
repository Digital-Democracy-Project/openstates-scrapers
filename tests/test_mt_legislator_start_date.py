"""OPEN-1737: a Montana legislator record without a startDate must not stop the run.

The feed records here are constructed (the real feed was not read), shaped like the fields
scrape_legislators() reads.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mt import bills as mt_bills  # noqa: E402
from mt.bills import MTBillScraper  # noqa: E402


def record(leg_id, **extra):
    row = {
        "id": leg_id,
        "firstName": "First%d" % leg_id,
        "lastName": "Last%d" % leg_id,
        "middleName": None,
        "namePrefix": None,
        "nameSuffix": None,
        "endDate": "2027-01-01",
        "chamber": "SENATE",
        "politicalParty": {"name": "Independent"},
        "district": {"number": 7},
        "emailAddress": None,
        "position": None,
    }
    row.update(extra)
    return row


class _Resp:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def run(monkeypatch, feed):
    warnings = []
    scraper = MTBillScraper.__new__(MTBillScraper)
    scraper.warning = lambda *a, **k: warnings.append(a)
    scraper.legislators_by_id = {}
    monkeypatch.setattr(mt_bills.requests, "get", lambda url: _Resp(feed))
    scraper.scrape_legislators()
    return scraper, warnings


def test_record_without_start_date_is_kept_without_the_field(monkeypatch):
    feed = [record(1, startDate="2023-01-02"), record(2)]
    scraper, _ = run(monkeypatch, feed)
    by_id = {leg["id"]: leg for leg in scraper.legislators}
    assert set(by_id) == {1, 2}
    assert "start_date" not in by_id[2]
    assert by_id[2]["last_name"] == "Last2"
    assert scraper.legislators_by_id["2"] == "First2 Last2"


def test_null_start_date_is_treated_as_missing(monkeypatch):
    scraper, warnings = run(monkeypatch, [record(3, startDate=None)])
    assert "start_date" not in scraper.legislators[0]
    assert len(warnings) == 1


def test_record_with_start_date_is_unchanged(monkeypatch):
    scraper, warnings = run(monkeypatch, [record(1, startDate="2023-01-02")])
    assert scraper.legislators == [
        {
            "id": 1,
            "first_name": "First1",
            "last_name": "Last1",
            "middle_name": None,
            "start_date": "2023-01-02",
            "end_date": "2027-01-01",
            "chamber": "upper",
            "party": "Independent",
            "district": 7,
            "email": None,
            "legislative_position": None,
        }
    ]
    assert warnings == []


def test_one_warning_with_count_and_ids_only(monkeypatch):
    feed = [record(1, startDate="2023-01-02"), record(2), record(5)]
    _, warnings = run(monkeypatch, feed)
    assert len(warnings) == 1
    text = warnings[0][0] % warnings[0][1:]
    assert "2 legislator" in text
    assert "[2, 5]" in text
    assert "First" not in text and "Last" not in text
