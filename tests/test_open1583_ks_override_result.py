"""OPEN-1583: a Kansas veto override's result is the list's own word, not yeas > nays.

Action texts and tallies are real (Mac replica, Kansas 2025-2026, 2026-12-11): HB 2626's House override, "Motion to
override veto failed; Veto sustained; Yea 81, Nay 42, Absent 2", was stored `pass`; SB 269's overrides prevailed 30-10
and 87-37. parse_vote is driven with the saved real roll-call page of tests/fixtures/ks_open984 (the page carries
only the tally; the action text comes from the list) so the last tests join the two.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ks.votes import KSVoteScraper  # noqa: E402
from test_ks_votes import SESSION, load, make_scraper  # noqa: E402

vote_result = KSVoteScraper.vote_result


@pytest.mark.parametrize(
    "action, yes, no, expected",
    [
        ("Motion to override veto failed; Veto sustained; Yea 81, Nay 42, Absent 2", 81, 42, "fail"),
        ("Motion to override veto prevailed; Yea 87, Nay 37, Absent 1", 87, 37, "pass"),
        ("Motion to override veto prevailed; Yea 30, Nay 10", 30, 10, "pass"),
        # a tally that would be a majority but is not what the action says: the action decides
        ("Motion to override veto failed; Veto sustained; Yea 81, Nay 42, Absent 2", 81, 42, "fail"),
        # every other vote keeps yeas > nays, a failed one too
        ("Final Action - Passed as amended; Yea 118, Nay 4, Absent 3", 118, 4, "pass"),
        ("Final Action - Failed; Yea 50, Nay 70", 50, 70, "fail"),
        ("Motion to concur with amendments failed; Yea 40, Nay 80", 40, 80, "fail"),
        # a line-item override is not read by this rule
        ("Motion to override line item veto failed; Line item veto 54(y)", 81, 42, "pass"),
        ("", 5, 3, "pass"),
        (None, 3, 5, "fail"),
    ],
)
def test_result(action, yes, no, expected):
    assert vote_result(action, yes, no) == expected


@pytest.mark.parametrize(
    "action, expected",
    [
        ("Motion to override veto failed; Veto sustained; Yea 81, Nay 42, Absent 2", "fail"),
        ("Motion to override veto prevailed; Yea 87, Nay 37, Absent 1", "pass"),
    ],
)
def test_parse_vote_uses_the_action_text(action, expected):
    scraper = make_scraper({"u": load("vote_00.html")})
    (vote,) = list(scraper.parse_vote("SB 430", "u", SESSION, action))
    assert vote.result == expected
    assert vote.motion_classification == ["passage"]  # unchanged: the override still counts (motion_classification.yaml)
