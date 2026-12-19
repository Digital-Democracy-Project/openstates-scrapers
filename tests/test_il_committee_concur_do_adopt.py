"""OPEN-1027: the Senate committee's "Motion To Concur Recommended Do Adopt <committee>; NNN-NNN-NNN" is a tally-only committee vote.

Real lines from the 104th General Assembly (Mac replica, 2026-12-19): 121 lines on 95 bills, all Senate, all with a tally. The text
contains "Concur" so it used to take the floor path, where "Adopt" is not a pass word ("adopted" is), so the vote was skipped. It is now
what the other committee tallies are (OPEN-1608): counts only, no voters, committee-passage, never passage, a key no floor vote shares.
"""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))
sys.path.insert(0, os.path.dirname(__file__))

from classify_motion import classify_motion  # noqa: E402
from il import repository as repo  # noqa: E402
from test_il_repository import REAL, Net, listing, row, run  # noqa: E402

REAL_LINES = [
    # (text as stored, committee, yes, no, present)
    (
        "House Committee Amendment No. 1 Motion To Concur Recommended Do Adopt Judiciary; 008-000-000",
        "Judiciary",
        8,
        0,
        0,
    ),
    (
        "House Floor Amendment No. 2 Motion To Concur Recommended Do Adopt Education; 014-000-000",
        "Education",
        14,
        0,
        0,
    ),
    (
        "House Committee Amendment No. 1 Motion To Concur Recommended Do Adopt Higher Education; 013-000-000",
        "Higher Education",
        13,
        0,
        0,
    ),
    (
        "House Floor Amendment No. 3 Motion To Concur Recommended Do Adopt Executive; 013-000-000",
        "Executive",
        13,
        0,
        0,
    ),
    # tally variants (the shape is the real one, the numbers are varied: some committees record nays and presents)
    (
        "House Floor Amendment No. 1 Motion To Concur Recommended Do Adopt State Government; 009-000-001",
        "State Government",
        9,
        0,
        1,
    ),
    (
        "House Floor Amendment No. 1 Motion To Concur Recommended Do Adopt Insurance; 007-005-000",
        "Insurance",
        7,
        5,
        0,
    ),
    (
        "House Floor Amendment No. 1 Motion To Concur Recommended Do Adopt Labor; 000-000-000",
        "Labor",
        0,
        0,
        0,
    ),
]


@pytest.mark.parametrize("text,name,yes,no,present", REAL_LINES)
def test_the_committee_concur_do_adopt_line_is_a_committee_vote_with_its_tally(
    text, name, yes, no, present
):
    assert not repo.is_floor_vote(text)
    assert repo.vote_counts(text) == (yes, no, present)
    # the result is the committee's own wording ("Recommended Do Adopt"), never the counts: 7-5 and 0-0-0 are still pass
    assert repo.committee_vote(text) == (name, "pass")
    assert classify_motion("il", text) == ["committee-passage"]


def test_before_the_fix_these_lines_hit_the_floor_path_with_no_result_word():
    # the cause, on real text: FLOOR_VOTE matches ("Concur") but PASS_WORDS has "adopted", not "adopt"
    text = REAL_LINES[0][0]
    assert repo.FLOOR_VOTE.search(text)
    assert repo.vote_result(text) is None
    assert repo.PASS_WORDS.pattern.count("adopted") == 1


@pytest.mark.parametrize(
    "text",
    [
        # the sibling committee wording stays a floor-shaped line, exactly as before (178 stored events)
        "Senate Committee Amendment No. 1 Motion to Concur Recommends Be Adopted Executive; 008-004-000",
        "House Floor Amendment No. 3 Senate Concurs 036-021-000",
        "House Floor Amendment No. 3 House Concurs 072-040-000",
        "House Refuses to Concur 040-070-000",
        "Third Reading - Passed; 048-004-000",
        "Resolution Adopted 036-020-000",
    ],
)
def test_floor_concurrences_and_the_adopted_wording_are_still_floor(text):
    assert repo.is_floor_vote(text)
    assert repo.committee_vote(text) is None


def test_the_adopted_wording_still_reads_as_a_floor_pass():
    assert (
        repo.vote_result(
            "Senate Committee Amendment No. 1 Motion to Concur Recommends Be Adopted Executive; 008-004-000"
        )
        == "pass"
    )
    assert repo.vote_result("Resolution Adopted 036-020-000") == "pass"
    assert (
        repo.vote_result("House Floor Amendment No. 3 Senate Concurs 036-021-000")
        == "pass"
    )


@pytest.mark.parametrize(
    "text",
    [
        "House Floor Amendment No. 3 Motion To Concur Recommended Do Adopt Executive",  # no tally
        "House Floor Amendment No. 3 Motion To Concur Recommended Do Adopt",
        "Motion To Concur Recommended Do Adopt",
    ],
)
def test_a_do_adopt_text_without_the_exact_shape_or_a_tally_is_not_a_committee_vote(
    text,
):
    assert repo.committee_vote(text) is None
    assert repo.vote_result(text) is None or repo.vote_counts(text) is None
    assert (
        repo.PASS_WORDS.search("Recommended Do Adopt") is None
    )  # "adopt" is not a pass word


def _sb2111_with(lines):
    xml = REAL["10400SB2111.xml"]
    extra = b"".join(
        b"<statusdate>10/15/2025</statusdate><chamber>Senate</chamber><action>"
        + line.encode()
        + b"</action>"
        for line in lines
    )
    xml = xml.replace(b"</actions>", extra + b"</actions>", 1)
    objects, scraper = run(
        Net(listing(row("10400SB2111.xml")), {"10400SB2111.xml": xml})
    )
    events = [o for o in objects if o._type == "vote_event"]
    return events, scraper


def test_the_scraper_records_one_tally_only_committee_vote_per_line_and_floor_is_unchanged():
    base, base_scraper = _sb2111_with([])
    lines = [REAL_LINES[0][0], REAL_LINES[1][0], REAL_LINES[3][0]]
    events, scraper = _sb2111_with(lines)
    new = [e for e in events if e.motion_text in lines]
    assert len(events) == len(base) + 3 and len(new) == 3
    assert scraper.not_recorded == base_scraper.not_recorded
    for e in new:
        assert e.votes == []
        assert e.motion_classification == ["committee-passage"]
        assert "passage" not in e.motion_classification
        assert e.result == "pass"
        assert re.search(r'"classification": "upper"', e.organization)
        assert e.dedupe_key.startswith("il-committee|104th|SB 2111|2025-10-15|upper|")
        e.validate()
    assert [
        (e.extras["ddp_committee"], {c["option"]: c["value"] for c in e.counts})
        for e in new
    ] == [
        ("Judiciary", {"yes": 8, "no": 0, "other": 0}),
        ("Education", {"yes": 14, "no": 0, "other": 0}),
        ("Executive", {"yes": 13, "no": 0, "other": 0}),
    ]
    old = [e for e in base]
    keep = [e for e in events if e not in new]
    assert [
        (e.start_date, e.motion_text, e.result, e.motion_classification) for e in keep
    ] == [(e.start_date, e.motion_text, e.result, e.motion_classification) for e in old]


def test_a_rerun_gives_the_same_keys_and_the_same_text_twice_gets_its_own_occurrence():
    lines = [REAL_LINES[0][0], REAL_LINES[0][0], REAL_LINES[1][0]]
    one, _ = _sb2111_with(lines)
    two, _ = _sb2111_with(lines)
    keys = [e.dedupe_key for e in one if e.motion_text in lines]
    assert keys == [e.dedupe_key for e in two if e.motion_text in lines]  # idempotent
    assert len(set(keys)) == len(keys) == 3
    assert [k.rsplit("|", 1)[1] for k in keys] == ["1", "2", "1"]
    # the same roll call listed once per amendment stays one vote per amendment (the text differs)


def test_a_do_adopt_line_with_no_tally_gives_no_vote():
    base, _ = _sb2111_with([])
    events, _ = _sb2111_with(
        ["House Floor Amendment No. 3 Motion To Concur Recommended Do Adopt Executive"]
    )
    assert len(events) == len(base)
