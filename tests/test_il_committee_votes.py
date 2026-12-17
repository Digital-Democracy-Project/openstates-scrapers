"""OPEN-1608: Illinois committee votes recorded as COUNTS ONLY (Ramon, 2026-12-17: "tally-only committee votes").

The real SB 2111 status file (byte-exact, fixtures/il_open1138) carries 8 committee tally lines and 1 motion to suspend a rule beside its
4 floor votes. A committee vote is stored under the committee's chamber, labelled committee-passage (never passage, so the broker's
Illinois rule, which counts only "passage", never scores it), with no voters, and a key no floor vote can share.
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


def sb2111(xml=None):
    files = {"10400SB2111.xml": xml or REAL["10400SB2111.xml"]}
    objects, scraper = run(Net(listing(row("10400SB2111.xml")), files))
    events = [o for o in objects if o._type == "vote_event"]
    return (
        [e for e in events if e.motion_classification == ["committee-passage"]],
        [e for e in events if e.motion_classification != ["committee-passage"]],
        scraper,
    )


def test_sb2111_committee_votes_are_recorded_with_counts_and_no_names():
    committee, floor, scraper = sb2111()
    got = [
        (
            e.start_date,
            e.extras["ddp_committee"],
            e.result,
            {c["option"]: c["value"] for c in e.counts},
        )
        for e in committee
    ]
    assert got == [
        ("2025-03-19", "Transportation", "pass", {"yes": 13, "no": 4, "other": 0}),
        ("2025-04-08", "Transportation", "pass", {"yes": 18, "no": 1, "other": 0}),
        ("2025-05-27", "Executive", "pass", {"yes": 7, "no": 1, "other": 0}),
        ("2025-05-29", "Executive", "pass", {"yes": 8, "no": 4, "other": 0}),
        ("2025-10-14", "Rules", "pass", {"yes": 3, "no": 2, "other": 0}),
        ("2025-10-29", "Executive", "pass", {"yes": 8, "no": 4, "other": 0}),
        ("2025-10-30", "Rules", "pass", {"yes": 3, "no": 2, "other": 0}),
        ("2025-10-30", "Rules", "pass", {"yes": 3, "no": 2, "other": 0}),
    ]
    assert len(floor) == 4  # the floor votes are exactly what they were
    for e in committee:
        assert e.votes == []  # counts only: no voter rows
        assert e.motion_classification == ["committee-passage"]
        assert "passage" not in e.motion_classification  # never a scorecard vote
        e.validate()
    chambers = [
        re.search(r'"classification": "(\w+)"', e.organization).group(1)
        for e in committee
    ]
    assert (
        chambers == ["upper", "upper"] + ["lower"] * 6
    )  # the status line's chamber, never "committee"
    assert (
        scraper.not_recorded == 1
    )  # only the motion to suspend Rule 21 stays unrecorded


def test_committee_events_are_not_handed_to_the_legiscan_layer(monkeypatch, tmp_path):
    seen = []

    class Spy:
        def attach(self, identifier, built, warn=None):
            seen.extend(v for v, _ in built)

        def finish(self):
            return []

    from il.repository_bills import IlRepositoryBillScraper

    monkeypatch.setattr(IlRepositoryBillScraper, "open_legiscan", lambda *a, **k: Spy())
    objects, _ = run(
        Net(
            listing(row("10400SB2111.xml")),
            {"10400SB2111.xml": REAL["10400SB2111.xml"]},
        ),
        legiscan_dataset=str(tmp_path),
        people_dir=str(tmp_path),
    )
    assert len(seen) == 4 and all(
        v.motion_classification != ["committee-passage"] for v in seen
    )
    assert any(
        o.motion_classification == ["committee-passage"]
        for o in objects
        if o._type == "vote_event"
    )


def test_keys_are_stable_unique_and_never_a_floor_key():
    committee, floor, _ = sb2111()
    again, _, _ = sb2111()
    keys = [e.dedupe_key for e in committee]
    assert keys == [e.dedupe_key for e in again]  # a re-run replaces the same votes
    assert len(set(keys)) == len(keys) == 8
    assert all(
        k.startswith("il-committee|104th|SB 2111|") and k.endswith("|1") for k in keys
    )
    assert not any(
        getattr(e, "dedupe_key", None) for e in floor
    )  # floor events carry none, so no collision


def test_a_repeated_identical_line_gets_its_own_occurrence_number():
    line = b"Approved for Consideration Rules Committee;  003-002-000"
    xml = REAL["10400SB2111.xml"]
    block = re.search(
        rb"<statusdate>10/14/2025</statusdate><chamber>House</chamber><action>"
        + re.escape(line)
        + rb"</action>",
        xml,
    ).group(0)
    twice = xml.replace(block, block + block, 1)
    committee, _, _ = sb2111(twice)
    rules = [e.dedupe_key for e in committee if e.start_date == "2025-10-14"]
    assert [k.rsplit("|", 1)[1] for k in rules] == ["1", "2"]


@pytest.mark.parametrize(
    "text,name,result",
    [
        (
            "Do Pass / Short Debate Executive Committee; 012-000-000",
            "Executive",
            "pass",
        ),
        ("Do Pass Transportation;  013-004-000", "Transportation", "pass"),
        ("Do Pass as Amended Executive; 008-004-000", "Executive", "pass"),
        (
            "Do Pass as Amended / Short Debate Judiciary - Civil Committee; 009-000-000",
            "Judiciary - Civil",
            "pass",
        ),
        (
            "Do Pass / Standard Debate Judiciary - Criminal Committee; 009-000-000",
            "Judiciary - Criminal",
            "pass",
        ),
        (
            "Recommends Be Adopted as Amended Gun Violence Prevention Committee; 009-001-000",
            "Gun Violence Prevention",
            "pass",
        ),
        (
            "Recommends Do Pass Subcommittee/ Revenue & Finance; 004-000-000",
            "Subcommittee/ Revenue & Finance",
            "pass",
        ),
        (
            "Senate Floor Amendment No. 2 Recommend Do Adopt Transportation; 018-001-000",
            "Transportation",
            "pass",
        ),
        (
            "House Floor Amendment No. 1 Recommends Be Adopted Rules Committee; 003-002-000",
            "Rules",
            "pass",
        ),
        ("Be Adopted Public Health; 017-000-000", "Public Health", "pass"),
        ("Reported Back To Executive; 011-000-000", "Executive", "pass"),
        ("Approved for Consideration Rules Committee; 005-000-000", "Rules", "pass"),
        (
            "Motion Do Pass - Lost Judiciary - Civil Committee; 003-014-001",
            "Judiciary - Civil",
            "fail",
        ),
    ],
)
def test_the_real_committee_shapes_are_read(text, name, result):
    assert repo.committee_vote(text) == (name, result)
    assert classify_motion("il", text) == ["committee-passage"]


@pytest.mark.parametrize(
    "text",
    [
        "Third Reading - Passed; 048-004-000",
        "House Floor Amendment No. 3 Senate Concurs 036-021-000",
        "Senate Committee Amendment No. 1 Motion to Concur Recommends Be Adopted Executive; 008-004-000",
        "Motion to Suspend Rule 21 - Prevailed 075-039-000",
        "Motion Prevailed 075-039-000",
        "House Committee Amendment No. 1 Adopted in State Government Administration Committee; 009-000-000",
    ],
)
def test_floor_procedural_and_other_texts_are_not_committee_votes(text):
    assert repo.committee_vote(text) is None
    assert classify_motion("il", text) != [
        "committee-passage"
    ]  # the shared yaml rule does not reach them either
    assert repo.committee_vote("Do Pass Executive") is None  # no counts: not a vote


@pytest.mark.parametrize("label", [[], ["passage"], ["committee-passage", "passage"]])
def test_a_committee_text_the_yaml_no_longer_labels_exactly_committee_passage_is_not_recorded(
    monkeypatch, label
):
    """The guard in build_committee_vote: a yaml edit that relabels a committee text must never store it as anything else (a "passage"
    label would make it a scorecard vote). Only committee-shaped texts are forced; floor texts keep their real label."""
    from il import repository_bills

    def relabelled(jurisdiction, text, **kw):
        if repo.committee_vote(text) is not None:
            return label
        return classify_motion(jurisdiction, text, **kw)

    monkeypatch.setattr(repository_bills, "classify_motion", relabelled)
    committee, floor, scraper = sb2111()
    assert committee == []
    assert [e.motion_classification for e in floor] == [
        ["passage"],
        ["passage"],
        [],
        [],
    ]
    assert (
        scraper.not_recorded == 1 + 8
    )  # the suspend line and the 8 committee lines, counted and reported
    assert sum("not labelled committee-passage" in w for w in scraper.warnings) == 8
