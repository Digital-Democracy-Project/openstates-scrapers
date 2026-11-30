"""OPEN-1063: West Virginia votes are labelled by the "wv" block of config/motion_classification.yaml.

The scraper used to label every roll call "passage". The texts below are the 4 distinct motion texts of the 10 vote
events in the saved 2026-10-31 probe sample (read from saved data only): PASSAGE x4, Passage x2, EFFECT FROM PASSAGE x2,
HFA HORNBUCKLE 3-11 x2.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from classify_motion import classify_motion  # noqa: E402
from wv.bills import vote_classification  # noqa: E402

# the 10 events of the sample: (motion text, count in the sample, label before, label now)
SAMPLE = [
    ("PASSAGE", 4, ["passage"]),
    ("Passage", 2, ["passage"]),
    ("EFFECT FROM PASSAGE", 2, []),
    ("HFA HORNBUCKLE 3-11", 2, ["amendment"]),
]


@pytest.mark.parametrize("text,n,expected", SAMPLE)
def test_sample_texts(text, n, expected):
    assert vote_classification(text) == expected


def test_sample_counts_before_and_after():
    events = [t for t, n, _ in SAMPLE for _ in range(n)]
    assert len(events) == 10
    after = [vote_classification(t) for t in events]
    assert after.count(["passage"]) == 6
    assert after.count(["amendment"]) == 2
    assert after.count([]) == 2


def test_yaml_alone_decides_passage_only():
    assert classify_motion("wv", "PASSAGE") == ["passage"]
    assert classify_motion("wv", "EFFECT FROM PASSAGE") == []
    assert classify_motion("wv", "HFA HORNBUCKLE 3-11") == []


@pytest.mark.parametrize("text", ["SFA SMITH 2-1", "sfa 5", "HFA 7"])
def test_floor_amendment_class_is_amendment(text):
    assert vote_classification(text) == ["amendment"]


@pytest.mark.parametrize(
    "text", ["", None, "Some text never seen", "PASSAGE AS AMENDED", "HFAX"]
)
def test_unknown_text_gets_no_label(text):
    assert vote_classification(text) == []
