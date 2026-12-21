"""OPEN-1795 (Ramon, 2026-12-21, "Refusals stop counting"; reverses OPEN-920, makes OPEN-926 unneeded).

A refusal to concur is not a vote on the whole bill: it sends the bill to a conference committee. In NC that is the
House's "M11 Not Concur" (also "R2/R3 Ruled Mat'l ...") and a Senate "Motion 9 To Concur" that FAILED. An accepted
concurrence stays exactly as it was.

The fixture is every distinct (motion text, result) of the 1,517 NC vote events on the Mac replica (2026-12-21) with the
classification stored then (230 combinations). No test makes a live call."""
import json
import os

import pytest

from classify_motion import classify_motion
from nc.bills import vote_classification

with open(
    os.path.join(
        os.path.dirname(__file__),
        "fixtures",
        "nc_votes",
        "motion_texts_replica_20261221.json",
    )
) as f:
    REPLICA = json.load(f)

REFUSALS = {
    ("M11 Not Concur", "pass"),
    ("R2 Ruled Mat'l M11 Not Concur", "pass"),
    ("Motion 9 To Concur", "fail"),
}


def stored(row):
    return [] if row["stored"] in (None, "{}") else [row["stored"].strip("{}")]


def alone(text, result):
    return vote_classification(text, "[H]-1", [(text, "[H]-1")], result)


# a bare "Second Reading" is decided from the bill's other roll calls (OPEN-572), so one text says nothing alone
CONTEXT_DEPENDENT = {"Second Reading", "Second Reading with unengrossed H Amends"}


def test_replica_fixture_has_the_refusals_and_the_accepted_concurrences():
    texts = {(r["text"], r["result"]) for r in REPLICA}
    assert REFUSALS <= texts
    assert ("M11 Concur", "pass") in texts and ("Motion 9 To Concur", "pass") in texts
    assert sum(r["n"] for r in REPLICA if (r["text"], r["result"]) in REFUSALS) == 42


@pytest.mark.parametrize(
    "row",
    [r for r in REPLICA if r["text"] not in CONTEXT_DEPENDENT],
    ids=lambda r: f"{r['text']}|{r['result']}",
)
def test_every_stored_nc_text_is_classified_as_before_except_the_refusals(row):
    want = [] if (row["text"], row["result"]) in REFUSALS else stored(row)
    assert alone(row["text"], row["result"]) == want


def test_a_refusal_is_not_passage_whatever_the_tally():
    for text in ("M11 Not Concur", "R3 Ruled Mat'l M11 Not Concur"):
        assert alone(text, "pass") == [] and alone(text, "fail") == []
    # Senate: failed concurrence on any reading
    for text in ("Motion 9 To Concur", "Third Reading Motion 9 To Concur"):
        assert alone(text, "fail") == []


def test_accepted_concurrences_stay_passage():
    assert alone("M11 Concur", "pass") == ["passage"]
    assert alone("M11 Concur Sen. Amd. 1", "pass") == ["passage"]
    assert alone("R3 Ruled Mat'l M11 Concur", "pass") == ["passage"]
    assert alone("Motion 9 To Concur", "pass") == ["passage"]
    assert alone("Motion 9 To Concur House Amend", "pass") == ["passage"]
    assert alone("Third Reading Motion 9 To Concur", "pass") == ["passage"]


def test_the_refusal_rule_lives_in_the_nc_block_only():
    """The yaml rule is the nc block's. Another state's classification of the same text is whatever it was; asserted on the
    states that have a passage rule matching a bare '^m11'-free text (none): the text stays unclassified there."""
    for state in ("ut", "va", "al", "sc", "la"):
        assert classify_motion(state, "M11 Not Concur") == []


def test_other_failed_votes_still_count():
    """Only a failed concurrence is no vote: a failed veto override, resolution adoption, third reading or conference report
    adoption is the chamber's vote on the bill and stays passage (a prefix match on 'motion' alone would drop them)."""
    for text in (
        "Motion 8 To Adopt",
        "Motion 11 Veto Override",
        "Veto Override",
        "Third Reading",
        "Conference Report Motion 8 To Adopt",
        "C RPT Adoption",
    ):
        assert alone(text, "fail") == ["passage"], text
