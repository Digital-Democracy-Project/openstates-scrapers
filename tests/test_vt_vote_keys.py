"""OPEN-1494: every Vermont vote event carries a dedupe_key, the legislature's own address for its roll call.

The ids are real VoteHeaderIDs from the replica's stored Vermont roll calls (loadBillRollCallDetails/2026/<id>,
read 2026-12-10: 82, 85, 189, 14 ...); the markup is only the fields the scraper reads. 151 of 151 stored
roll-call addresses were distinct, across 76 bills, in both chambers.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from test_vt_motion_rules import AGREED, DISAGREED, scrape_votes  # noqa: E402

BASE = "http://legislature.vermont.gov/bill/loadBillRollCallDetails/2026/"


def test_key_is_the_roll_calls_own_address():
    (vote,) = scrape_votes(AGREED, header_id="189")
    assert vote.dedupe_key == BASE + "189"
    # the same address is the vote's source
    assert [s["url"] for s in vote.sources] == [BASE + "189"]


def test_key_does_not_come_from_the_motion_text_or_the_chamber():
    (house,) = scrape_votes(AGREED, chamber_code="H", header_id="82")
    (same_text_other_id,) = scrape_votes(AGREED, chamber_code="H", header_id="85")
    (senate,) = scrape_votes(AGREED, chamber_code="S", header_id="85")
    (other_text,) = scrape_votes(DISAGREED, chamber_code="H", header_id="82")
    # same motion text, different roll call: two keys
    assert house.dedupe_key != same_text_other_id.dedupe_key
    # same roll call address: the same key whatever the text or chamber says
    assert same_text_other_id.dedupe_key == senate.dedupe_key
    assert house.dedupe_key == other_text.dedupe_key == BASE + "82"


def test_key_is_stable_across_two_parses():
    first = [
        scrape_votes(AGREED, header_id=i)[0].dedupe_key for i in ("14", "82", "85")
    ]
    second = [
        scrape_votes(AGREED, header_id=i)[0].dedupe_key for i in ("14", "82", "85")
    ]
    assert first == second
    assert len(set(first)) == 3 and all(first)


def test_motion_text_and_classification_are_unchanged():
    (vote,) = scrape_votes(DISAGREED, header_id="189")
    assert vote.motion_text == DISAGREED
    assert vote.motion_classification == []
    assert vote.identifier.endswith("--" + DISAGREED + "--" + BASE + "189")
