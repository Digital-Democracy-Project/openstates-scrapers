"""OPEN-1145: the District of Columbia's Council roll calls are labelled by the "dc" block of
scrapers/config/motion_classification.yaml.

tests/fixtures/dc_open1145/motion_texts.json is the v112 probe sample (10 bills, 11 vote events; prod's read of
2026-12-04, notes/ops-handoff fee889b): each motion text with the label the scraper stored before this block.
B26-0003.json is one real bill of that sample (the bulk-list row and the details answer, as the LIMS API returned them).
"""
import json
import os
import sys

import pytest

os.environ.setdefault("DC_API_KEY", "test-not-a-key")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from dc.bills import DCBillScraper  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "dc_open1145")
with open(os.path.join(FIX, "motion_texts.json")) as fh:
    SAMPLE = json.load(fh)
with open(os.path.join(FIX, "B26-0003.json")) as fh:
    BILL = json.load(fh)


def test_the_sample_is_the_whole_read():
    assert len(SAMPLE) == 11
    assert {r["result"] for r in SAMPLE} == {"pass"}


def test_every_sample_text_is_decided_as_judged():
    for row in SAMPLE:
        text = row["motion_text"]
        expected = ["passage"] if text.startswith("Final Reading") else []
        assert classify_motion("dc", text) == expected, row


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Final Reading", ["passage"]),
        ("Final Reading, CC", ["passage"]),
        ("Final Reading, CC ", ["passage"]),
        ("final reading", ["passage"]),
        # a first reading is not passage (judgement call 1)
        ("First Reading", []),
        ("First Reading, CC", []),
        # an amendment vote is not passage (judgement call 3)
        ("Amendment in the Nature of a Substitute (Allen)", []),
        ("Final Reading of the Amendment in the Nature of a Substitute", []),
        # not seen in any sample: stays unlabelled, never passage
        ("Second Reading", []),
        ("Third Reading", []),
        ("3rd Reading", []),
        ("Emergency Reading", []),
        ("", []),
    ],
)
def test_the_dc_wordings(text, expected):
    assert classify_motion("dc", text) == expected


class _Resp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._p


def _run_scraper():
    s = DCBillScraper.__new__(DCBillScraper)
    bulk = {"1": [BILL["bulk_row"]]}

    def post(url, headers=None):
        return _Resp(bulk.get(url.split("BulkData/")[1].split("/")[0], []))

    def get(url, headers=None):
        assert url.endswith("B26-0003")
        return _Resp(BILL["details"])

    s.post, s.get = post, get
    return list(s.scrape(session="26"))


def test_the_scraper_adds_passage_to_the_final_reading_and_keeps_the_reading_label():
    votes = {
        v.motion_text.strip(): v for v in _run_scraper() if hasattr(v, "motion_text")
    }
    assert votes["Final Reading, CC"].motion_classification == ["passage", "reading-3"]
    # a first reading keeps its reading label and gets no passage
    first = votes.get("First Reading")
    if first is not None:
        assert first.motion_classification == ["reading-1"]
