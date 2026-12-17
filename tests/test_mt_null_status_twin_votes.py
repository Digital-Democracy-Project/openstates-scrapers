"""OPEN-670: a Montana committee roll call with no bill status that repeats a roll call of the same bill WITH a status is not
stored a second time.

#667 stores the 21 null-status committee roll calls of 13 bills (2025). Four of them are the same vote as a roll call the
committee entered again with a status: HB 257 (553 and 2827), SB 404 (2542 and 4053), HB 68 (29 and 3558), HB 860 (6454
and 6829): same meeting, same motion, every voter in the same position, entered 7 s to 267 s apart. Rule: dropped only
if a status-bearing row of the same page has the same meeting id, the same motion, the same voter-to-position map and
a time within 10 minutes. HB 55 4628 (be_concurred_in_as_amended, 14:50:22) has the same 13 voters as 4685 (be_concurred_in,
14:45:05) but another motion, so it stays.

tests/fixtures/mt_open670 are the 13 saved executiveActions answers (read 2026-12-17), cut to the fields the vote loop
reads (id, motion, billStatusId, voteTime, meeting id and chamber, each voter's id and committeeVote); no names.
"""
import glob
import json
import os
import sys

import pytz

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from mt.bills import MTBillScraper, NULL_STATUS_COMMITTEE_MOTIONS  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "mt_open670")
CMTE = "https://api.legmt.gov/committees/v1/executiveActions/findByBillId?billId=1"

# the four twins dropped, and the one same-voters row kept (a different motion)
TWINS = {"HB257": 553, "SB404": 2542, "HB68": 29, "HB860": 6454}


class _Names(dict):
    def __missing__(self, key):
        return "member %s" % key


class _Resp:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def load(slug):
    with open(os.path.join(FIXTURES, slug + ".json")) as f:
        return json.load(f)


def run(rows, ident="HB 1"):
    scraper = MTBillScraper.__new__(MTBillScraper)
    scraper.tz = pytz.timezone("America/Denver")
    scraper.info = scraper.warning = lambda *a, **k: None
    scraper.legislators_by_id = _Names()
    scraper.actions_by_id = {}
    scraper.action_text_by_id = {}
    scraper.get = lambda url: _Resp(rows)
    bill = Bill(ident, legislative_session="2025", chamber="lower", title="t")
    bill.add_source("https://bills.legmt.gov/")
    return {v.dedupe_key: v for v in scraper.scrape_committee_votes(bill, "1")}


def stored_before(rows):
    """The keys #667 stores (its rule, restated from the data): voters, and a status or one of the eight motions."""
    return {
        "%s#%s" % (CMTE, r["id"])
        for r in rows
        if r["legislatorVotes"]
        and (r["billStatusId"] or r["motion"] in NULL_STATUS_COMMITTEE_MOTIONS)
    }


def null_status_stored(rows):
    return {
        r["id"]
        for r in rows
        if not r["billStatusId"]
        and r["legislatorVotes"]
        and r["motion"] in NULL_STATUS_COMMITTEE_MOTIONS
    }


# ---- the real pages -------------------------------------------------------------------------------------------------


def test_real_pages_21_null_status_rows_four_dropped_seventeen_kept():
    new_rows, dropped, kept = 0, set(), 0
    for path in sorted(glob.glob(os.path.join(FIXTURES, "*.json"))):
        slug = os.path.basename(path)[:-5]
        rows = load(slug)
        before = stored_before(rows)
        after = set(run(rows))
        assert after <= before  # nothing is added, no key changes
        new = null_status_stored(rows)
        new_rows += len(new)
        gone = {int(k.split("#")[1]) for k in before - after}
        dropped |= {(slug, i) for i in gone}
        kept += len(new) - len(gone)
        assert gone <= new  # a row with a status is never dropped
    assert new_rows == 21
    assert dropped == {(slug, i) for slug, i in TWINS.items()}
    assert kept == 17


def test_hb257_twin_dropped_and_its_status_row_unchanged():
    rows = load("HB257")
    votes = run(rows)
    assert "%s#553" % CMTE not in votes
    held = votes["%s#2827" % CMTE]
    assert held.identifier == "2025-HB 1-2827"
    assert sorted(c["value"] for c in held.counts if c["option"] in ("yes", "no")) == [
        1,
        13,
    ]


def test_sb404_twin_dropped_seven_seconds_apart():
    votes = run(load("SB404"))
    assert "%s#2542" % CMTE not in votes
    assert "%s#4053" % CMTE in votes


def test_hb55_same_voters_other_motion_is_kept():
    votes = run(load("HB55"))
    assert "%s#4628" % CMTE in votes  # be_concurred_in_as_amended 14:50:22
    assert "%s#4685" % CMTE in votes  # be_concurred_in 14:45:05, same 13 voters


def test_real_non_twin_null_status_rows_are_kept_with_their_keys():
    votes = run(load("HB101"))
    assert "%s#3387" % CMTE in votes and "%s#3388" % CMTE in votes
    votes = run(load("HB511"))
    assert {"%s#4790" % CMTE, "%s#4791" % CMTE, "%s#4807" % CMTE} <= set(votes)


# ---- constructed rows -----------------------------------------------------------------------------------------------


def row(row_id, status, minute=0, motion="do_pass", meeting=7, votes=None):
    votes = votes or {1: "YES", 2: "YES", 3: "NO"}
    return {
        "id": row_id,
        "motion": motion,
        "billStatusId": status,
        "voteTime": "2025-02-27T16:%02d:00" % minute,
        "standingCommitteeMeeting": {
            "id": meeting,
            "standingCommittee": {"chamber": "HOUSE"},
        },
        "legislatorVotes": [
            {"committeeVote": v, "membership": {"legislatorId": i}}
            for i, v in votes.items()
        ],
    }


def keys(rows):
    return sorted(int(k.split("#")[1]) for k in run(rows))


def test_twin_is_dropped_whatever_the_order():
    assert keys([row(1, None), row(2, 15902, minute=1)]) == [2]
    assert keys([row(2, 15902, minute=1), row(1, None)]) == [2]


def test_proxy_and_excused_spellings_count_as_the_same_position():
    twin = row(1, None, votes={1: "YES_BY_PROXY", 2: "YES", 3: "NO_EXCUSED"})
    assert keys([twin, row(2, 15902)]) == [2]


def test_different_meeting_is_kept():
    assert keys([row(1, None, meeting=8), row(2, 15902)]) == [1, 2]


def test_different_motion_is_kept():
    assert keys([row(1, None, motion="do_pass_as_amended"), row(2, 15902)]) == [1, 2]


def test_one_voter_in_another_position_is_kept():
    other = {1: "YES", 2: "NO", 3: "NO"}  # the same 3 voters, one position moved
    assert keys([row(1, None, votes=other), row(2, 15902)]) == [1, 2]


def test_one_voter_missing_or_added_is_kept():
    assert keys([row(1, None, votes={1: "YES", 2: "YES"}), row(2, 15902)]) == [1, 2]
    assert keys(
        [row(1, None, votes={1: "YES", 2: "YES", 3: "NO", 4: "YES"}), row(2, 15902)]
    ) == [1, 2]


def test_thirty_minutes_apart_is_kept_ten_minutes_is_dropped():
    assert keys([row(1, None, minute=30), row(2, 15902)]) == [1, 2]
    assert keys([row(1, None, minute=10), row(2, 15902)]) == [2]
    assert keys([row(1, None, minute=11), row(2, 15902)]) == [1, 2]


def test_two_status_rows_are_never_merged():
    assert keys([row(1, 15902), row(2, 15903)]) == [1, 2]


def test_a_status_row_is_never_dropped_by_a_null_status_row():
    assert keys([row(1, None), row(2, 15902), row(3, 15904)]) == [2, 3]


def test_two_null_status_rows_are_not_merged_with_each_other():
    assert keys([row(1, None), row(2, None)]) == [1, 2]


def test_null_status_row_without_a_match_is_kept():
    assert keys([row(1, None)]) == [1]


def test_a_status_row_of_another_bill_does_not_match():
    twin = run([row(1, None)])
    other_bill = run([row(2, 15902)], ident="HB 2")
    assert list(twin) and "%s#2" % CMTE in other_bill  # each page is its own bill


def test_a_voter_listed_twice_counts_by_the_first_entry_as_the_vote_loop_does():
    # the API sometimes repeats a legislator's vote under a new record id; the loop keeps the first entry
    twice = row(1, None)
    twice["legislatorVotes"].append(
        {"committeeVote": "NO", "membership": {"legislatorId": 1}}
    )
    assert keys([twice, row(2, 15902)]) == [2]
    first_differs = row(3, None, votes={1: "NO", 2: "YES", 3: "NO"})
    first_differs["legislatorVotes"].append(
        {"committeeVote": "YES", "membership": {"legislatorId": 1}}
    )
    assert keys([first_differs, row(2, 15902)]) == [2, 3]
