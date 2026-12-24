"""OPEN-1741: Montana's legislators feed keeps chamber, district, party, position and dates in `legislativeTerms`.

The nightly of 2026-12-17 died with KeyError 'chamber' in scrape_legislators: api.legmt.gov/legislators/v1/legislators
no longer has those keys on the record (all 238 records read on 2026-12-17); each person has a `legislativeTerms` list
(237 people one term, one person two). The records below have exactly the keys and nesting of the real feed (read
2026-12-17) with invented names and ids; the second term and the term-less record are constructed from it.
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mt import bills as mt_bills  # noqa: E402
from test_mt_action_outcomes import OfflineScraper  # noqa: E402


def term(chamber, number, ordinal, start, end="2028-12-31", party=("R", "Republican")):
    return {
        "chamber": chamber,
        "district": {
            "chamber": chamber,
            "id": 10,
            "name": f"{chamber} DISTRICT {number}",
            "number": number,
        },
        "electionStatus": None,
        "endDate": end,
        "id": 1,
        "legislature": {
            "endDate": "2026-12-31",
            "id": 2,
            "ordinals": ordinal,
            "startDate": "2025-01-06",
        },
        "politicalParty": {"code": party[0], "id": 6, "name": party[1]},
        "position": None,
        "startDate": start,
    }


def person(pid, terms):
    return {
        "city": None,
        "displayName": None,
        "emailAddress": "ada@example.org",
        "firstName": "Ada",
        "floorSeatNumber": None,
        "id": pid,
        "lastName": "Example",
        "legislativeTerms": terms,
        "middleName": None,
        "namePrefix": None,
        "nameSuffix": None,
        "parkingSpace": None,
        "phoneNumber": None,
        "poBox": None,
        "roomNumber": None,
        "sessionMemberships": [],
    }


def run(monkeypatch, records, session_ord=None):
    class Response:
        status_code = 200
        content = b"[]"

        def json(_):
            return records

    monkeypatch.setattr(mt_bills.requests, "get", lambda url, **kw: Response())
    scraper = OfflineScraper()
    scraper.session_ord = session_ord
    scraper.warned = []
    scraper.warning = lambda message, *args: scraper.warned.append(message % args)
    scraper.legislators_by_id = {}
    scraper.scrape_legislators()
    return scraper


def test_terms_feed_gives_chamber_district_party(monkeypatch):
    records = [
        person(1, [term("HOUSE", 10, "69", "2025-01-06")]),
        person(2, [term("SENATE", 4, "69", "2025-01-06", party=("D", "Democratic"))]),
    ]
    s = run(monkeypatch, records)
    assert [x["id"] for x in s.legislators] == [1, 2]
    assert [x["chamber"] for x in s.legislators] == ["lower", "upper"]
    assert s.legislators[0]["district"] == 10
    assert s.legislators[1]["party"] == "Democratic"
    assert s.legislators[0]["start_date"] == "2025-01-06"
    assert s.legislators_by_id["1"] == "Ada Example"
    assert s.warned == []


def test_two_terms_take_the_term_of_the_session_ordinal_else_the_latest(monkeypatch):
    two = person(
        3,
        [
            term("HOUSE", 20, "69", "2023-01-02"),
            term("SENATE", 7, "70", "2027-01-04"),
        ],
    )
    assert run(monkeypatch, [two], session_ord=69).legislators[0]["chamber"] == "lower"
    assert run(monkeypatch, [two], session_ord=70).legislators[0]["chamber"] == "upper"
    assert run(monkeypatch, [two]).legislators[0]["chamber"] == "upper"


def test_record_without_a_term_is_kept_and_warned_by_id(monkeypatch):
    bare = copy.deepcopy(person(4, []))
    s = run(monkeypatch, [person(1, [term("HOUSE", 10, "69", "2025-01-06")]), bare])
    assert [x["id"] for x in s.legislators] == [1, 4]
    assert s.legislators[1]["chamber"] is None
    assert s.legislators_by_id["4"] == "Ada Example"
    assert (
        "MT legislators feed: 1 record(s) without chamber, left empty (name kept): ids [4]"
        in s.warned
    )


def test_term_without_start_date_is_kept_and_warned(monkeypatch):
    t = term("HOUSE", 10, "69", None)
    s = run(monkeypatch, [person(5, [t])])
    assert s.legislators[0]["start_date"] is None
    assert s.legislators[0]["chamber"] == "lower"
    assert s.warned == [
        "MT legislators feed: 1 record(s) without startDate, start_date left empty: ids [5]"
    ]
