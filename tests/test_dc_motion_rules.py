"""OPEN-1145: the District of Columbia's Council roll calls are labelled by the "dc" block of
scrapers/config/motion_classification.yaml.

tests/fixtures/dc_open1145/motion_texts.json is the v112 probe sample (10 bills, 11 vote events; prod's read of
2026-12-04, notes/ops-handoff fee889b): each motion text with the label the scraper stored before this block.
B26-0003.json is one real bill of that sample (the bulk-list row and the details answer, as the LIMS API returned them).
"""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("DC_API_KEY", "test-not-a-key")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from dc.bills import DCBillScraper, is_act  # noqa: E402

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
        # OPEN-1627: a whole-bill veto override is passage (B 26-0614)
        ("Override of Mayor's Veto", ["passage"]),
        ("Override of Mayor\u2019s Veto", ["passage"]),
        ("override of mayors veto", ["passage"]),
        # a motion about the override, or a budget item's override, is not covered
        ("Motion to Reconsider Override of Mayor's Veto", []),
        ("Override of Mayor's Veto of Line Item 5", []),
        ("Mayor's Veto", []),
        ("Override of MayorXs Veto", []),
        ("Override of Mayor-s Veto", []),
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


def _run_scraper(number="B26-0003", final_text=None):
    s = DCBillScraper.__new__(DCBillScraper)
    row = dict(BILL["bulk_row"], legislationNumber=number)
    details = copy.deepcopy(BILL["details"])
    if final_text is not None:
        for act in details["actions"]:
            if (act["action"] or "").strip().startswith("Final Reading"):
                act["action"] = final_text
    bulk = {"1": [row]}

    def post(url, headers=None):
        return _Resp(bulk.get(url.split("BulkData/")[1].split("/")[0], []))

    def get(url, headers=None):
        assert url.endswith(number)
        return _Resp(details)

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


def _labels(number, final_text=None):
    return {
        v.motion_text.strip(): v.motion_classification
        for v in _run_scraper(number, final_text)
        if hasattr(v, "motion_text")
    }


@pytest.mark.parametrize("number", ["B26-0003", "B27-0614"])
def test_an_act_keeps_passage_on_both_final_readings(number):
    assert _labels(number)["Final Reading, CC"] == ["passage", "reading-3"]
    assert _labels(number, "Final Reading")["Final Reading"] == ["passage", "reading-3"]


@pytest.mark.parametrize("number", ["PR26-0003", "CER26-0003"])
def test_a_resolution_final_reading_is_not_passage_but_keeps_its_reading_label(number):
    # OPEN-1613: 826 stored PR/CER final readings carried passage
    for text in (None, "Final Reading"):
        votes = _labels(number, text)
        final = [k for k in votes if k.startswith("Final Reading")]
        assert len(final) == 1
        assert votes[final[0]] == ["reading-3"]


@pytest.mark.parametrize("number", ["B26-0003", "PR26-0003", "CER26-0003"])
def test_first_reading_is_unchanged_for_every_kind(number):
    assert _labels(number).get("First Reading", ["reading-1"]) == ["reading-1"]


@pytest.mark.parametrize(
    "number,expected",
    [
        ("B26-0003", True),
        ("B27-0614", True),
        ("PR26-0003", False),
        ("CER26-0003", False),
        ("RES26-1", False),  # a prefix not yet seen is not an act
        ("", False),
        (None, False),
    ],
)
def test_is_act(number, expected):
    assert is_act(number) is expected


def _override_labels(number):
    s = DCBillScraper.__new__(DCBillScraper)
    row = dict(BILL["bulk_row"], legislationNumber=number)
    details = copy.deepcopy(BILL["details"])
    act = copy.deepcopy(
        next(a for a in details["actions"] if (a["action"] or "").startswith("Final"))
    )
    act["action"] = "Override of Mayor's Veto"
    details["actions"] = [act]

    s.post = lambda url, headers=None: _Resp(
        {"1": [row]}.get(url.split("BulkData/")[1].split("/")[0], [])
    )
    s.get = lambda url, headers=None: _Resp(details)
    return [
        v.motion_classification
        for v in s.scrape(session="26")
        if hasattr(v, "motion_text")
    ]


def test_an_act_override_is_passage_and_a_resolution_override_is_not():
    assert _override_labels("B26-0614") == [["passage"]]
    assert _override_labels("PR26-0003") == [[]]
