"""OPEN-1772: a lost second-reading vote that ends a bill in a chamber counts as that chamber's passage vote.

Ramon, /ask-me 2026-12-20: "Yes, count them as that chamber's vote". Bills only (HB, SB): a resolution stays out
(OPEN-1618). Second reading is unlabelled (config/motion_classification.yaml, mt block); mt.bills.
settle_failed_second_readings() adds the passage typing to a chamber's last lost second-reading roll call when that
chamber has no passage roll call on the bill and no later second-reading roll call of its own that passed.

The rows are real: every floor roll call of eight 2025 bills as stored on the Mac replica (2026-12-20), with the bill
action each one belongs to, trimmed to the fields the rule reads (tests/fixtures/mt_open1772/floor_votes.json). The
expectations below are written by hand from reading each bill's votes, not produced by the code.
"""
import json
import os
import random
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill, VoteEvent  # noqa: E402

from mt.bills import (  # noqa: E402
    NULL_STATUS_COMMITTEE_MOTIONS,
    WHOLE_CHAMBER_MOTION,
    settle_failed_second_readings,
    vote_classification,
)
from test_mt_draft_requests import ListScraper  # noqa: E402
from test_mt_action_outcomes import bill_row  # noqa: E402

ROWS = json.load(
    open(
        os.path.join(
            os.path.dirname(__file__), "fixtures", "mt_open1772", "floor_votes.json"
        )
    )
)
CHAMBER = {"H": "lower", "S": "upper"}
P = ["passage"]

# (bill, chamber letter, start minute) of every roll call that must become passage: each is the chamber's last lost
# second-reading vote on a bill that has no third reading there (HB 223 House has a third reading, the Senate has none)
EXPECTED = {
    (
        "HB 223",
        "S",
        "2025-03-28T21:14",
    ),  # the earlier lost vote of 03-26 is not the last one
    ("HB 322", "H", "2025-02-22T16:39"),
    ("HB 709", "H", "2025-03-05T17:41"),  # "Not Passed as Amended", Do Pass As Amended
    (
        "SB 114",
        "S",
        "2025-02-15T16:29",
    ),  # two lost votes on 02-05 and a later one on 02-15: the last counts
    (
        "SB 543",
        "S",
        "2025-04-04T23:54",
    ),  # the action says "Passed" but the tally lost (22-27); same minute as a postponement
}


def votes_of(bill, rows=None):
    out = []
    for r in rows or ROWS:
        if r["bill"] != bill:
            continue
        out.append(
            VoteEvent(
                motion_text=r["motion"],
                start_date=datetime.fromisoformat(r["start_date"]),
                classification=list(r["stored"]),
                result=r["result"],
                legislative_session="2025",
                bill=r["bill"],
                bill_action=r["bill_action"],
                chamber=CHAMBER[r["chamber"]],
            )
        )
    return out


def minute(vote):
    return vote.start_date.isoformat()[:16]


def settled(bill):
    votes = votes_of(bill)
    settle_failed_second_readings(votes)
    return votes


def labelled(votes):
    return {
        (
            v.bill_identifier,
            "H" if v.organization.endswith('"lower"}') else "S",
            minute(v),
        )
        for v in votes
        if v.motion_classification == P
    }


BILLS = sorted({r["bill"] for r in ROWS})


def test_exactly_the_expected_roll_calls_become_passage():
    got = set()
    for bill in BILLS:
        votes = settled(bill)
        got |= labelled(votes)
    # the passage roll calls already stored (third readings) stay; only the new ones are in EXPECTED
    already = {
        (r["bill"], r["chamber"], r["start_date"][:16])
        for r in ROWS
        if r["stored"] == P
    }
    assert got - already == EXPECTED
    assert already <= got


def test_every_other_roll_call_keeps_its_stored_typing_and_result():
    for bill in BILLS:
        votes = settled(bill)
        for vote, row in zip(votes, [r for r in ROWS if r["bill"] == bill]):
            assert vote.result == row["result"]
            if (bill, row["chamber"], row["start_date"][:16]) not in EXPECTED:
                assert vote.motion_classification == row["stored"]


def test_the_yaml_still_leaves_second_reading_unlabelled():
    # the rule is the bill-level settle step, not a text pattern: the text alone does not type it
    assert vote_classification("(H) 2nd Reading Not Passed", "Do Pass") == []
    assert vote_classification("(S) 2nd Reading Not Concurred", "Do Concur") == []


def test_a_resolution_stays_out():
    # HJ 67: House 2nd Reading Not Passed, Do Pass, 50-50, the same wording and result as a bill's
    votes = settled("HJ 67")
    assert [v.motion_classification for v in votes] == [[]]
    # ... and the same row on a bill is counted: the prefix decides
    rows = [dict(r, bill="HB 67") for r in ROWS if r["bill"] == "HJ 67"]
    bill_votes = votes_of("HB 67", rows)
    settle_failed_second_readings(bill_votes)
    assert [v.motion_classification for v in bill_votes] == [P]


def test_a_chamber_with_a_third_reading_is_not_doubled():
    # HB 827 House: lost second reading (50-50), later passed second reading, third reading passed (stored passage)
    votes = settled("HB 827")
    house = [v for v in votes if v.organization.endswith('"lower"}')]
    assert sum(v.motion_classification == P for v in house) == 1
    assert [v.bill_action for v in house if v.motion_classification == P] == [
        "(H) 3rd Reading Passed"
    ]
    # the Senate's lost Do Concur (second reading) is not typed either: the Senate has its 3rd Reading Concurred (lost)
    senate = [v for v in votes if v.organization.endswith('"upper"}')]
    assert [v.bill_action for v in senate if v.motion_classification == P] == [
        "(S) 3rd Reading Concurred"
    ]


def test_a_lost_vote_that_a_later_second_reading_reversed_does_not_end_the_bill():
    # SB 159: lost 22-28 on 02-04, then the Senate passed it on second reading 39-11 on 02-06 (no third reading)
    votes = settled("SB 159")
    assert not any(v.motion_classification == P for v in votes)


def test_only_a_second_reading_action_counts():
    # derived from the real HB 322 row: the same lost Do Pass under another bill action is not a second-reading vote
    rows = [
        dict(r, bill_action="(H) Scheduled for 2nd Reading")
        for r in ROWS
        if r["bill"] == "HB 322"
    ]
    votes = votes_of("HB 322", rows)
    settle_failed_second_readings(votes)
    assert [v.motion_classification for v in votes] == [[]]


def test_a_reversal_at_the_same_moment_is_not_a_later_vote_to_miss():
    # derived from the real SB 159 rows: the passing second reading carries the lost vote's own start time
    rows = [r for r in ROWS if r["bill"] == "SB 159"]
    lost = rows[0]["start_date"]
    rows = [dict(r, start_date=lost) if r["result"] == "pass" else r for r in rows]
    votes = votes_of("SB 159", rows)
    settle_failed_second_readings(votes)
    assert not any(v.motion_classification == P for v in votes)


def test_a_committee_motion_is_never_a_whole_chamber_motion():
    # the committee roll calls the scraper stores carry these snake_case motions, never "Do Pass"
    for motion in NULL_STATUS_COMMITTEE_MOTIONS:
        assert not WHOLE_CHAMBER_MOTION.match(motion)


def test_the_other_chamber_is_independent():
    # HB 223: the House passed it (third reading); the Senate lost it on second reading and counts
    votes = settled("HB 223")
    assert {c for _, c, _ in labelled(votes)} == {"H", "S"}


def test_a_passed_second_reading_is_never_typed():
    for bill in BILLS:
        for v in settled(bill):
            if v.result == "pass" and "2nd Reading" in v.bill_action:
                assert v.motion_classification != P


def test_amendment_postponement_and_reconsideration_motions_never_count():
    for bill in BILLS:
        for v in settled(bill):
            if v.motion_text.startswith(
                ("AMD", "SB0", "Indefinitely", "ReconsAction", "Rerefer")
            ):
                assert v.motion_classification != P


def test_the_order_the_roll_calls_arrive_in_does_not_matter():
    for bill in BILLS:
        want = labelled(settled(bill))
        for seed in range(5):
            votes = votes_of(bill)
            random.Random(seed).shuffle(votes)
            settle_failed_second_readings(votes)
            assert labelled(votes) == want


def test_settling_twice_changes_nothing():
    votes = votes_of("SB 114")
    settle_failed_second_readings(votes)
    once = [v.motion_classification[:] for v in votes]
    settle_failed_second_readings(votes)
    assert [v.motion_classification for v in votes] == once


class VoteListScraper(ListScraper):
    def scrape_votes(self, bill, bill_id):
        for r in ROWS:
            if r["bill"] == "HB 322":
                yield VoteEvent(
                    motion_text=r["motion"],
                    start_date=datetime.fromisoformat(r["start_date"]),
                    classification=list(r["stored"]),
                    result=r["result"],
                    legislative_session="2025",
                    bill=bill,
                    bill_action=r["bill_action"],
                    chamber=CHAMBER[r["chamber"]],
                )


def test_the_list_scrape_settles_a_bills_votes_before_yielding_them():
    row = bill_row("mt_open694", "HB228")
    assert row["billType"]["code"] == "HB"
    scraped = list(VoteListScraper([row]).scrape_list_page("2027", 0))
    votes = [x for x in scraped if isinstance(x, VoteEvent)]
    assert [v.motion_classification for v in votes] == [P]
    assert votes[0].result == "fail"
    assert isinstance(scraped[0], Bill)  # the bill is still yielded first
