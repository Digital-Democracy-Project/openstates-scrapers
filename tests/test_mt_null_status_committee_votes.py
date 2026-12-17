"""OPEN-670: a Montana committee roll call with voters but no `billStatusId` is stored, under its own key.

Read on 2026-12-17 (13 executiveActions pages of 2025): every one of the 13 votes govbot held and we lacked has a null
`billStatusId` and 11 to 21 voters; the scraper skipped it as a "voice vote". A row with NO voters is a real voice
vote and stays skipped. Of the 45 null-status rows with voters, 22 are "be_amended" and 2 "reconsider_previous_action"
(motions that never have a status and are not stored today); those stay skipped, the others are stored.

The rows below are CONSTRUCTED from the real shape (standingCommitteeMeeting, motion, billStatusId, voteTime,
legislatorVotes with committeeVote); no member names.
"""
import os
import sys

import pytz

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from mt.bills import MTBillScraper  # noqa: E402

CMTE = "https://api.legmt.gov/committees/v1/executiveActions/findByBillId?billId=1"


class _Names(dict):
    def __missing__(self, key):
        return "member %s" % key


class _Resp:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def row(row_id, motion, status_id, votes=("YES", "YES", "NO")):
    return {
        "id": row_id,
        "motion": motion,
        "billStatusId": status_id,
        "voteTime": "2025-02-27T16:20:43",
        "standingCommitteeMeeting": {"standingCommittee": {"chamber": "HOUSE"}},
        "legislatorVotes": [
            {"legislatorId": i, "committeeVote": v} for i, v in enumerate(votes, 1)
        ],
    }


def counts(vote):
    return {c["option"]: c["value"] for c in vote.counts}


def committee_votes(rows):
    scraper = MTBillScraper.__new__(MTBillScraper)
    scraper.tz = pytz.timezone("America/Denver")
    scraper.info = scraper.warning = lambda *a, **k: None
    scraper.legislators_by_id = _Names()
    scraper.actions_by_id = {"15902": "(H) Committee Executive Action--Bill Passed"}
    scraper.action_text_by_id = {}
    scraper.get = lambda url: _Resp(rows)
    bill = Bill("HB 1", legislative_session="2025", chamber="lower", title="t")
    bill.add_source("https://bills.legmt.gov/")
    return {v.dedupe_key: v for v in scraper.scrape_committee_votes(bill, "1")}


def test_null_status_row_with_voters_is_stored_with_its_own_key_and_no_bill_action():
    votes = committee_votes([row(4628, "do_pass", None)])
    vote = votes["%s#4628" % CMTE]
    assert vote.bill_action is None
    assert counts(vote) == {"yes": 2, "no": 1, "absent": 0, "excused": 0, "abstain": 0}
    assert vote.result == "pass"
    assert vote.motion_classification == ["committee-passage"]
    assert len(vote.votes) == 3


def test_null_status_row_keeps_its_own_tally_beside_its_status_twin():
    votes = committee_votes(
        [
            row(4807, "to_table", None, ("YES", "YES", "ABSTAINED")),
            row(4813, "to_table", 15902, ("YES", "YES", "YES")),
        ]
    )
    assert sorted(votes) == ["%s#4807" % CMTE, "%s#4813" % CMTE]
    assert counts(votes["%s#4807" % CMTE])["abstain"] == 1
    assert counts(votes["%s#4813" % CMTE])["yes"] == 3


def test_null_status_row_with_no_voters_stays_skipped():
    assert committee_votes([row(1982, "do_pass", None, votes=())]) == {}


def test_row_with_a_status_is_unchanged():
    votes = committee_votes([row(3558, "do_pass", 15902)])
    vote = votes["%s#3558" % CMTE]
    assert vote.bill_action == "(H) Committee Executive Action--Bill Passed"
    assert vote.motion_classification == ["committee-passage"]


def test_row_with_an_unknown_status_keeps_no_action_but_is_stored():
    votes = committee_votes([row(3559, "do_pass", 99999)])
    assert votes["%s#3559" % CMTE].bill_action is None


def test_amendment_and_reconsider_rows_with_no_status_stay_skipped():
    rows = [
        row(3775, "be_amended", None),
        row(3469, "reconsider_previous_action", None),
        row(3470, None, None),
    ]
    assert committee_votes(rows) == {}


def test_amendment_row_with_a_status_is_still_stored():
    # not seen in the data (22 of 22 be_amended rows have no status), but nothing here changes it
    votes = committee_votes([row(3776, "be_amended", 15902)])
    assert list(votes) == ["%s#3776" % CMTE]
