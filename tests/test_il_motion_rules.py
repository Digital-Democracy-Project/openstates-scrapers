"""OPEN-1587: Illinois's vote labels come from the "il" block of scrapers/config/motion_classification.yaml, not a hard-coded
"passage" on every text that starts "Third Reading".

Ramon's approved counted-vote list (BROKER-735 comment 31432, 2026-12-11): a chamber's Third Reading vote counts, a failed one too;
concurrence does not; a resolution's adoption does not, except a constitutional amendment's; a whole-bill veto override counts.

fixtures/il_open1587/motion_texts.json is every distinct (motion text, bill class, result) stored for the 104th General Assembly
(Mac replica, 2026-12-11: 2,882 vote events), with the label stored before this change. Counts only; no member names.
"""
import collections
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import KNOWN_JURISDICTIONS, classify_motion  # noqa: E402

with open(
    os.path.join(
        os.path.dirname(__file__), "fixtures", "il_open1587", "motion_texts.json"
    )
) as fh:
    SAMPLE = json.load(fh)

PASSAGE = ["passage"]


def label(text, bill_class="bill"):
    return classify_motion("il", text, bill_action=bill_class)


def kind(text):
    """What the vote is, read from the words the legislature prints (not from the rule under test)."""
    t = text.lower()
    if "concur" in t:
        return "concurrence"
    if t.startswith("third reading"):
        return "third reading"
    if t.startswith("resolution adopted"):
        return "resolution adopted"
    return "other"


def test_il_is_a_known_jurisdiction_and_the_sample_is_the_whole_read():
    assert "il" in KNOWN_JURISDICTIONS
    assert sum(r["events"] for r in SAMPLE) == 2882


def test_every_stored_text_gets_the_label_the_approved_list_names():
    wrong = [
        r
        for r in SAMPLE
        if label(r["motion_text"], r["bill_class"])
        != (PASSAGE if kind(r["motion_text"]) == "third reading" else [])
    ]
    assert wrong == []


def test_the_sample_holds_every_kind_the_list_speaks_of():
    n = collections.Counter()
    for r in SAMPLE:
        n[
            (kind(r["motion_text"]), tuple(label(r["motion_text"], r["bill_class"])))
        ] += r["events"]
    assert n == {
        ("third reading", ("passage",)): 2097,
        ("concurrence", ()): 653,
        ("resolution adopted", ()): 132,
    }


@pytest.mark.parametrize(
    "text, bill_class, expected",
    [
        ("Third Reading - Short Debate - Passed 072-032-000", "bill", PASSAGE),
        ("Third Reading - Passed; 048-004-000", "bill", PASSAGE),
        ("Third Reading - Standard Debate - Passed 060-050-000", "bill", PASSAGE),
        ("Third Reading - Unlimited Debate - Passed 060-050-000", "bill", PASSAGE),
        # a failed third reading counts (HB 3332, House 49-51-2)
        ("Third Reading - Short Debate - Lost 049-051-002", "bill", PASSAGE),
        # a constitutional amendment's floor vote is a bill's (HJRCA 28)
        ("Third Reading - Passed 075-040-000", "constitutional amendment", PASSAGE),
        # concurrence never counts, passed or lost, floor or committee
        ("Senate Floor Amendment No. 1 House Concurs 070-040-000", "bill", []),
        ("Senate Committee Amendment No. 2 House Concurs 070-040-000", "bill", []),
        ("House Floor Amendment No. 1 Senate Concurs 036-021-000", "bill", []),
        ("Senate Floor Amendment No. 1 Motion to Concur Lost 040-070-000", "bill", []),
        (
            "Senate Floor Amendment No. 1 Motion to Concur Recommends Be Adopted Rules Committee; 003-002-000",
            "bill",
            [],
        ),
        ("Senate Concurs 036-021-000", "joint resolution", []),
        # a resolution's adoption does not count, except a constitutional amendment's
        ("Resolution Adopted 075-040-000", "resolution", []),
        ("Resolution Adopted; 036-021-000", "joint resolution", []),
        ("Resolution Adopted 075-040-000", "constitutional amendment", PASSAGE),
        # a whole-bill override counts (wording NOT seen in stored data: shape rule), an item or reduction veto never
        ("Override Total Veto - House Passed 075-040-000", "bill", PASSAGE),
        ("Total Veto Override - Senate Lost 030-020-000", "bill", PASSAGE),
        ("Override Item Veto - House Passed 075-040-000", "bill", []),
        ("Override Reduction Veto - Senate Passed 040-010-000", "bill", []),
        # not a vote on the bill
        ("Accept Amendatory Veto - Senate Passed 036-021-000", "bill", []),
        ("Motion to Suspend Rule 21 - Prevailed 075-039-000", "bill", []),
        ("House Floor Amendment No. 3 Adopted 060-050-000", "bill", []),
        ("Do Pass Transportation; 013-004-000", "bill", ["committee-passage"]),
        ("", "bill", []),
    ],
)
def test_real_illinois_texts(text, bill_class, expected):
    assert label(text, bill_class) == expected


# ── the reader passes the labels through: the real saved HR 1 file with its adoption action given a tally ──────────────────


def _votes_of(raw_xml, bill_class_title):
    sys.path.insert(0, os.path.dirname(__file__))
    import test_il_repository as t

    raw = raw_xml.replace(b"Bill Status for HR 1", bill_class_title)
    net = t.Net(
        t.listing(t.row("10400HR0001.xml")),
        {"10400HR0001.xml": raw},
    )
    objects, _ = t.run(net)
    return [o for o in objects if o._type == "vote_event"]


def _hr_with_adoption_tally():
    import test_il_repository as t

    raw = t.REAL["10400HR0001.xml"]
    assert raw.count(b"<action>Resolution Adopted</action>") == 2
    return raw.replace(
        b"<action>Resolution Adopted</action>",
        b"<action>Resolution Adopted 075-040-000</action>",
    )


def test_the_reader_labels_a_resolution_adoption_with_no_passage_label():
    votes = _votes_of(_hr_with_adoption_tally(), b"Bill Status for HR 1")
    assert [v.motion_classification for v in votes] == [[]] * len(votes) != []


def test_the_reader_labels_a_constitutional_amendment_adoption_passage():
    votes = _votes_of(_hr_with_adoption_tally(), b"Bill Status for HJRCA 1")
    assert [v.motion_classification for v in votes] == [["passage"]] * len(votes) != []
