"""OPEN-1782: a Colorado bill the whole chamber killed at second reading counts as that chamber's passage vote when no
later passage vote of that chamber follows (Ramon, 2026-12-20: "same shape as Utah and North Carolina").

The texts are the stored ones of SB 112 (2026A): its actions, its two failed "COW * (S.001)" roll calls (17-16, then the
same-day reconsideration 16-17) and its committee rows. SB 6's shape (lost, then passed) is the same bill with a later
passage roll call; its own action reads "Special Order - Lost", so the lost-action text is the one SB 112 has.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill, VoteEvent  # noqa: E402

from co.bills import settle_second_reading_lost  # noqa: E402

LOST = datetime.date(2026, 3, 23)


def bill(identifier, lost_text, chamber="upper"):
    b = Bill(identifier, legislative_session="2026A", chamber=chamber, title="t")
    for day in (12, 13, 16, 17, 18, 19, 20):
        b.add_action(
            f"Senate Second Reading Laid Over to 03/{day + 1:02d}/2026 - No Amendments",
            datetime.date(2026, 3, day),
            chamber="upper",
        )
    if lost_text:
        b.add_action(
            lost_text,
            LOST,
            chamber=lost_text.split()[0].lower() == "house" and "lower" or "upper",
        )
    return b


def vote(b, motion, result, classification, when=LOST, chamber="upper", roll=None):
    v = VoteEvent(
        legislative_session="2026A",
        chamber=chamber,
        start_date=when,
        motion_text=motion,
        result=result,
        bill=b,
        classification=list(classification),
    )
    if roll:
        v.extras[f"{'senate' if chamber == 'upper' else 'house'}-rollcall-num"] = roll
    return v


SB112_LOST = "Senate Second Reading Lost with Amendments - Committee, Floor"


def sb112_votes(b):
    return [
        vote(
            b,
            "Adopt amendment L.005 (Attachment L)",
            "pass",
            ["amendment"],
            datetime.date(2026, 3, 9),
        ),
        vote(
            b,
            "Refer Senate Bill 26-112, as amended, to the Committee of the Whole.",
            "pass",
            ["committee-passage"],
            datetime.date(2026, 3, 9),
        ),
        vote(b, "COW * (S.001)", "fail", [], roll="28803"),
        vote(b, "COW * (S.001)", "fail", [], roll="28805"),
    ]


def labels(votes):
    return [v.motion_classification for v in votes]


def test_sb112_the_reconsideration_roll_call_is_the_chambers_vote():
    b = bill("SB 112", SB112_LOST)
    votes = sb112_votes(b)
    settle_second_reading_lost(b, votes)
    assert labels(votes) == [["amendment"], ["committee-passage"], [], ["passage"]]


def test_the_later_roll_call_wins_whatever_the_page_order():
    b = bill("SB 112", SB112_LOST)
    votes = sb112_votes(b)
    votes[2:] = votes[2:][::-1]
    settle_second_reading_lost(b, votes)
    assert labels(votes)[2:] == [["passage"], []]


def test_lost_then_passed_the_same_day_does_not_count():
    # SB 6's shape: lost and passed on reconsideration the same day
    b = bill("SB 6", "House Second Reading Lost with Amendments - Committee", "lower")
    votes = [
        vote(b, "COW * (H.001)", "fail", [], chamber="lower", roll="1"),
        vote(b, "BILL", "pass", ["passage"], chamber="lower", roll="2"),
    ]
    settle_second_reading_lost(b, votes)
    assert labels(votes) == [[], ["passage"]]


def test_lost_then_passed_on_a_later_day_does_not_count():
    # the bill went on to a third reading the next day
    b = bill("SB 6", "House Second Reading Lost with Amendments - Committee", "lower")
    votes = [
        vote(b, "COW * (H.001)", "fail", [], chamber="lower", roll="1"),
        vote(
            b,
            "BILL",
            "pass",
            ["passage"],
            datetime.date(2026, 3, 24),
            chamber="lower",
            roll="2",
        ),
    ]
    settle_second_reading_lost(b, votes)
    assert labels(votes) == [[], ["passage"]]


def test_a_failed_cow_vote_on_a_bill_with_no_lost_action_stays_unlabelled():
    # 19 stored failed "COW *" votes share SB 112's text but their bills went on to a third reading
    b = bill("SB 99", None)
    votes = [vote(b, "COW * (S.001)", "fail", [], roll="5")]
    settle_second_reading_lost(b, votes)
    assert labels(votes) == [[]]


def test_a_vote_on_another_day_than_the_lost_action_stays_unlabelled():
    b = bill("SB 112", SB112_LOST)
    votes = [vote(b, "COW * (S.001)", "fail", [], datetime.date(2026, 3, 20), roll="5")]
    settle_second_reading_lost(b, votes)
    assert labels(votes) == [[]]


def test_a_passage_roll_call_of_the_other_chamber_does_not_block_it():
    b = bill("SB 112", SB112_LOST)
    votes = sb112_votes(b) + [
        vote(
            b,
            "BILL",
            "pass",
            ["passage"],
            datetime.date(2026, 4, 1),
            chamber="lower",
            roll="9",
        )
    ]
    settle_second_reading_lost(b, votes)
    assert labels(votes)[3] == ["passage"]


def test_a_resolution_is_not_counted():
    for identifier in ("HJR 1029", "SJR 7", "HR 1008", "SR 3", "HCR 1001"):
        b = bill(identifier, SB112_LOST)
        votes = sb112_votes(b)
        settle_second_reading_lost(b, votes)
        assert labels(votes)[2:] == [[], []], identifier


def test_a_lost_action_with_no_roll_call_changes_nothing():
    # SB 63: lost by voice vote, only committee rows stored
    b = bill("SB 63", "Senate Second Reading Lost - No Amendments")
    votes = [
        vote(
            b,
            "Adopt amendment L.001",
            "pass",
            ["amendment"],
            datetime.date(2026, 2, 26),
        )
    ]
    settle_second_reading_lost(b, votes)
    assert labels(votes) == [["amendment"]]


def test_a_passed_cow_vote_and_a_passage_labelled_vote_are_left_alone():
    b = bill("SB 112", SB112_LOST)
    votes = [vote(b, "COW * (S.001)", "pass", [], roll="5")]
    settle_second_reading_lost(b, votes)
    assert labels(votes) == [[]]
