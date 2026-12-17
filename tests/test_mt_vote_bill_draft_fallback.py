"""OPEN-670: a Montana floor vote whose status the bill search did not list no longer crashes the run.

Read live on 2026-12-17 (bills/v1/votes/findByBillId, 6 rows): a floor-vote row's `bill` object has NO `draft` key
(billNumber, billType, id, sessionId, sponsorId, sessionLawChapterNumber, ...). The fallback that looks the status up
in the vote's own copy of the bill read row["bill"]["draft"]["billStatuses"] and raised KeyError 'draft' for a vote
whose `billStatus.id` is not in the scraper's own actions table. Now the vote is stored with no bill action, as an
unknown status id already is for a committee vote, and a warning names the page and the vote id.

The rows are CONSTRUCTED in the real shape; no member names.
"""
import os
import sys

import pytz

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from mt.bills import MTBillScraper  # noqa: E402

FLOOR = "https://api.legmt.gov/bills/v1/votes/findByBillId?billId=1"
KNOWN = "(H) 2nd Reading Passed"


class _Names(dict):
    def __missing__(self, key):
        return "member %s" % key


class _Resp:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def row(row_id, status_id, bill):
    return {
        "id": row_id,
        "motion": "Third Reading Passed",
        "dateTime": "2025-02-27T16:20:43",
        "systemId": {"chamber": "HOUSE", "sequence": 1},
        "billStatus": {
            "id": status_id,
            "billStatusCode": {"chamber": "HOUSE"},
        },
        "bill": bill,
        "legislatorVotes": [
            {"legislatorId": i, "voteType": v}
            for i, v in enumerate(("YES", "YES", "NO"), 1)
        ],
    }


NO_DRAFT = {"id": 1, "billNumber": 55, "billType": {"code": "HB"}, "sponsorId": 7}


def floor_votes(rows):
    warnings = []
    scraper = MTBillScraper.__new__(MTBillScraper)
    scraper.tz = pytz.timezone("America/Denver")
    scraper.info = lambda *a, **k: None
    scraper.warning = warnings.append
    scraper.legislators_by_id = _Names()
    scraper.actions_by_id = {"100": KNOWN}
    scraper.action_text_by_id = {}
    scraper.get = lambda url: _Resp(rows)
    bill = Bill("HB 1", legislative_session="2025", chamber="lower", title="t")
    bill.add_source("https://bills.legmt.gov/")
    votes = {v.dedupe_key: v for v in scraper.scrape_votes(bill, "1")}
    return votes, warnings


def test_unlisted_status_and_bill_with_no_draft_key_is_stored_with_no_action():
    votes, warnings = floor_votes([row(5, 999, NO_DRAFT)])
    vote = votes["%s#5" % FLOOR]
    assert vote.bill_action is None
    assert len(vote.votes) == 3
    assert any("999" in w and "vote 5 " in w and FLOOR in w for w in warnings)


def test_unlisted_status_and_no_bill_object_or_null_draft_is_stored_too():
    rows = [row(6, 999, None), row(7, 999, {"draft": None}), row(8, 999, {"id": 1})]
    del rows[2]["bill"]
    votes, _ = floor_votes(rows)
    assert sorted(votes) == ["%s#%d" % (FLOOR, i) for i in (6, 7, 8)]
    assert all(v.bill_action is None for v in votes.values())


def test_unlisted_status_found_in_the_votes_own_copy_still_gets_its_action():
    bill = {
        "draft": {
            "billStatuses": [
                {"id": 998, "billStatusCode": {"name": "other"}},
                {"id": 999, "billStatusCode": {"name": "(H) Third Reading Passed"}},
            ]
        }
    }
    votes, warnings = floor_votes([row(9, 999, bill)])
    assert votes["%s#9" % FLOOR].bill_action == "(H) Third Reading Passed"
    assert warnings == []


def test_listed_status_is_unchanged():
    votes, warnings = floor_votes([row(10, 100, NO_DRAFT)])
    assert votes["%s#10" % FLOOR].bill_action == KNOWN
    assert warnings == []
