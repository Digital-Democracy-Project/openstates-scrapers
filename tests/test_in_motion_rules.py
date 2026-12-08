"""OPEN-1087: Indiana roll calls are labelled by the "in" block of scrapers/config/motion_classification.yaml, not all "passage".

TEXTS is every distinct motion text of the v111 probe sample (dev-probe-in-20261201-v111, 77 vote events on 30 bills, read from
the saved vote_event_*.json 2026-12-08), with the number of events and how many passed or failed. The four PDFs under
tests/fixtures/in_open1087 are real Indiana roll calls from that probe; nothing here touches the network.
"""
import importlib
import os
import shutil
import sys
import tempfile
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402

in_bills = importlib.import_module("in.bills")  # "in" is a keyword: no import statement

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "in_open1087")

TEXTS = [
    # (motion text, events, pass, fail)
    ("Committee Report - Wesco", 1, 1, 0),
    ("HB 1001 - Garten - 3rd Reading", 1, 1, 0),
    ("HB 1001 - Miller D", 1, 1, 0),
    ("HB 1001 - Miller D - 3rd Reading", 1, 1, 0),
    ("HB 1002 - Koch - 2nd Reading", 8, 0, 8),
    ("HB 1002 - Koch - 3rd Reading", 1, 1, 0),
    ("HB 1002 - Shonkwiler", 2, 2, 0),
    ("HB 1002 - Shonkwiler - 2nd Reading", 11, 0, 11),
    ("HB 1002 - Shonkwiler - 3rd Reading", 1, 1, 0),
    ("HB 1003 - Bartels", 1, 1, 0),
    ("HB 1003 - Bartels - 2nd Reading", 2, 0, 2),
    ("HB 1003 - Bartels - 3rd Reading", 1, 1, 0),
    ("HB 1003 - Maxwell", 1, 1, 0),
    ("HB 1003 - Maxwell - 3rd Reading", 1, 1, 0),
    ("HB 1004 - Behning", 1, 1, 0),
    ("HB 1004 - Behning - 2nd Reading", 1, 0, 1),
    ("HB 1004 - Behning - 3rd Reading", 1, 1, 0),
    ("HB 1004 - Johnson T - 3rd Reading", 1, 1, 0),
    ("HB 1018 - DeVon - 3rd Reading", 1, 1, 0),
    ("HB 1018 - Donato - 3rd Reading", 1, 1, 0),
    ("HB 1019 - Aylesworth", 1, 1, 0),
    ("HB 1019 - Aylesworth - 3rd Reading", 1, 1, 0),
    ("HB 1019 - Koch - 3rd Reading", 1, 1, 0),
    ("HB 1025 - Glick - 3rd Reading", 1, 1, 0),
    ("HB 1025 - Zimmerman - 3rd Reading", 1, 1, 0),
    ("HB 1029 - Charbonneau - 3rd Reading", 1, 1, 0),
    ("HB 1029 - Porter - 3rd Reading", 1, 1, 0),
    ("HB 1031 - Doriot - 3rd Reading", 1, 1, 0),
    ("HB 1031 - Engleman", 1, 1, 0),
    ("HB 1031 - Engleman - 3rd Reading", 1, 1, 0),
    ("HB 1032", 1, 1, 0),
    ("HB 1032 - Gaskill - 3rd Reading", 1, 0, 1),
    ("HB 1032 - Smaltz", 2, 2, 0),
    ("HB 1032 - Smaltz - 2nd Reading", 13, 0, 13),
    ("HB 1032 - Smaltz - 3rd Reading", 1, 1, 0),
    ("HB 1033 - Carrasco - 2nd Reading", 1, 0, 1),
    ("HB 1033 - Carrasco - 3rd Reading", 1, 1, 0),
    ("HB 1033 - Lopez", 1, 1, 0),
    ("HB 1033 - Lopez - 3rd Reading", 1, 1, 0),
    ("HB 1035 - Carrasco - 3rd Reading", 1, 1, 0),
    ("HB 1035 - Teshka - 3rd Reading", 1, 1, 0),
    ("HB 1036 - Garcia Wilburn", 1, 1, 0),
    ("HB 1036 - Garcia Wilburn - 3rd Reading", 1, 1, 0),
    ("HB 1036 - Rogers - 3rd Reading", 1, 1, 0),
    ("Postpone Indefinitely - Johnson B", 1, 0, 1),
]


def intended(text):
    if text.startswith(("Committee Report", "Postpone Indefinitely")):
        return []
    if text.endswith(" - 2nd Reading"):
        return []
    if text.endswith(" - 3rd Reading"):
        return ["passage"]
    return (
        []
    )  # bare "<bill>" / "<bill> - <member>": concurrence, appeal, committee-stage votes


def test_the_sample_is_the_whole_read():
    assert len(TEXTS) == 45
    assert sum(n for _, n, _, _ in TEXTS) == 77
    assert all(n == p + f for _, n, p, f in TEXTS)


@pytest.mark.parametrize("text,n,p,f", TEXTS)
def test_every_real_text_gets_the_intended_class(text, n, p, f):
    assert classify_motion("in", text) == intended(text)


def test_passage_is_only_the_third_reading_vote_and_its_events_count():
    passage = [t for t, *_ in TEXTS if classify_motion("in", t) == ["passage"]]
    assert len(passage) == 26
    assert all(t.endswith(" - 3rd Reading") for t in passage)
    assert sum(n for t, n, _, _ in TEXTS if t in passage) == 26
    # the failed third reading (Senate, HB 1032, 19-31) is still a passage vote
    assert classify_motion("in", "HB 1032 - Gaskill - 3rd Reading") == ["passage"]


def test_every_non_final_text_is_not_passage():
    for text, *_ in TEXTS:
        if not text.endswith(" - 3rd Reading"):
            assert "passage" not in classify_motion("in", text), text


@pytest.mark.parametrize(
    "text",
    [
        "HB 1002 - Koch - 2nd Reading",
        "SB 12 - Someone - 2nd Reading",
        "HCR 3 - Someone - 2nd Reading",
        "HB 1002 - Garcia-Wilburn - 2nd Reading",
    ],
)
def test_second_reading_is_not_passage_by_shape(text):
    assert classify_motion("in", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "SB 12 - Someone - 3rd Reading",
        "HB 1002 - Garcia-Wilburn - 3rd Reading",
    ],
)
def test_third_reading_is_passage_by_shape_for_unseen_bills_and_members(text):
    assert classify_motion("in", text) == ["passage"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        None,
        "HB 1002 - Shonkwiler - Conference Committee Report",
        "HB 1002 - Shonkwiler - Concurrence",
        "SB 7 - Someone - Final Passage",
        "Motion to Concur",
        "HB 1002 - Shonkwiler - 3rd Reading - Amendment #4",
        "Passed",
    ],
)
def test_unseen_text_stays_unclassified_never_passage(text):
    assert classify_motion("in", text) == []


def test_default_is_null_and_nothing_hides_a_second_reading_under_passage():
    cfg = in_cfg()
    assert cfg["default"] is None
    for pattern in cfg["passage"]:
        assert "2nd" not in pattern


def in_cfg():
    from classify_motion import _config

    return _config["jurisdictions"]["in"]


# --- the scraper hook: real roll-call PDFs through _process_votes -------------------------------------------------------

REAL = [
    # file, motion text read from the PDF, result, labels
    ("HB1001-107-H.pdf", "HB 1001 - Miller D - 3rd Reading", "pass", ["passage"]),
    ("HB1002-88-H.pdf", "HB 1002 - Shonkwiler - 2nd Reading", "fail", []),
    ("HB1002-99-H.pdf", "HB 1002 - Shonkwiler", "pass", []),
    ("HB1001-372-H.pdf", "HB 1001 - Miller D", "pass", []),
]


@pytest.mark.parametrize("name,motion,result,labels", REAL)
def test_scraper_labels_real_roll_calls_by_motion_text(name, motion, result, labels):
    scraper = in_bills.INBillScraper.__new__(in_bills.INBillScraper)
    path = os.path.join(FIXTURES, name)
    scraper.warning = lambda *a, **k: None
    client = types.SimpleNamespace(
        identify_redirect_url=lambda link: "https://x/" + name
    )
    n = int(name.split("-")[1])
    rollcall = {"link": f"/2026/rollcalls/{n}", "results": _counts(path)}
    # the scraper deletes the PDF after reading it: work on a copy
    with tempfile.TemporaryDirectory() as d:
        copy = os.path.join(d, name)
        shutil.copy(path, copy)
        scraper.urlretrieve = lambda url, headers=None: (
            copy,
            types.SimpleNamespace(headers={"Content-Type": "application/pdf"}),
        )
        (vote,) = list(
            scraper._process_votes([rollcall], "HB 1", "lower", "2026", client)
        )
    assert vote.motion_text == motion
    assert vote.result == result
    assert vote.motion_classification == labels


def _counts(path):
    from openstates.utils import convert_pdf

    lines = convert_pdf(path, "text").decode("utf-8").split("\n")
    yea = nay = None
    for line in lines[:10]:
        if "Yea " in line:
            yea = int(line.split()[-1])
        elif "Nay" in line:
            nay = int(line.split()[-1])
    return {"yea": yea, "nay": nay}
