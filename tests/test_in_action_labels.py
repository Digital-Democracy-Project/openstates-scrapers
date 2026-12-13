"""OPEN-1599: Indiana's bare vote texts are labelled from the bill action the roll call belongs to.

PAIRS are real (bill action, vote text) pairs from the 2026 session (Mac replica, 689 vote events, read 2026-12-11): the action
is the bill's same-chamber, same-day action with the same "Roll Call N" and the same yeas and nays. The scraper tests run the
four real roll-call PDFs of tests/fixtures/in_open1087 through _process_votes with real action lines; nothing touches the network.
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

PASSAGE = ["passage"]

PAIRS = [
    # (bill action, vote text, intended labels)
    # a conference committee report adopted by a chamber is passage, with or without "Rules Suspended."
    (
        "Rules Suspended. Conference Committee Report 1: adopted by the Senate; Roll Call 323: yeas 50, nays 0",
        "SB 271 - Koch",
        PASSAGE,
    ),
    (
        "Rules Suspended. Conference Committee Report 1: adopted by the House; Roll Call 405: yeas 56, nays 37",
        "HB 1038 - Snow",
        PASSAGE,
    ),
    (
        "Conference Committee Report 1: adopted by the Senate; Roll Call 304: yeas 46, nays 4",
        "HB 1052 - Alting",
        PASSAGE,
    ),
    (
        "Conference Committee Report 1: adopted by the House; Roll Call 398: yeas 68, nays 21",
        "HB 1052 - Manning",
        PASSAGE,
    ),
    # OPEN-1599 follow-up: a resolution adopted by roll call is NOT passage (bills and constitutional amendments only)
    (
        "Second reading: adopted Roll Call 35: yeas 93, nays 0",
        "HCR 1 - Aylesworth",
        [],
    ),
    ("First reading: adopted Roll Call 2: yeas 29, nays 19", "SCR 1 - Bray", []),
    (
        "Second reading: adopted Roll Call 273: yeas 91, nays 0",
        "HR 28 - O'Brien",
        [],
    ),
    # concurrence is a vote on the other chamber's amendments, never passage (and never keyed on the word)
    (
        "House concurred with Senate amendments; Roll Call 377: yeas 96, nays 0",
        "HB 1303 - McNamara",
        [],
    ),
    (
        "Senate concurred with House amendments; Roll Call 273: yeas 38, nays 10",
        "SB 91 - Crider",
        [],
    ),
    (
        "Rules Suspended. Senate concurred with House amendments; Roll Call 313: yeas 45, nays 4",
        "SB 224 - Glick",
        [],
    ),
    ("Concurrence defeated; Roll Call 399: yeas 48, nays 42", "HB 1368 - Soliday", []),
    # amendment votes, committee and procedural votes
    (
        "Amendment #1 (Qaddoura) failed; Roll Call 162: yeas 16, nays 31",
        "HB 1002 - Koch - 2nd Reading",
        [],
    ),
    (
        "Amendment #1 (Moseley) prevailed; Roll Call 50: yeas 85, nays 0",
        "HB 1226 - Lindauer - 2nd Reading",
        [],
    ),
    (
        "Appeal the ruling of the chair (Jackson C); ruling of the chair sustained Roll Call 7: yeas 64, nays 24",
        "HB 1032",
        [],
    ),
    (
        "Rules Suspended. Committee report, adopted; Roll Call 419: yeas 63, nays 29",
        "Committee Report - Smaltz",
        [],
    ),
    (
        "Motion to postpone indefinitely, failed Roll Call 27: yeas 28, nays 65",
        "Postpone Indefinitely - Johnson B",
        [],
    ),
    (
        "Recommitted to Committee on Veterans Affairs and Public Safety pursuant to House Rule 126.4; Failed, Roll Call 214: yeas 29, nays 67",
        "Committee",
        [],
    ),
    # third reading: unchanged (the text already says it), a failed one included
    (
        "Third reading: passed; Roll Call 181: yeas 93, nays 0",
        "HB 1286 - Lauer - 3rd Reading",
        PASSAGE,
    ),
    (
        "Third reading: failed for lack of constitutional majority; Roll Call 142: yeas 48, nays 47",
        "HB 1119 - Lucas - 3rd Reading",
        PASSAGE,
    ),
    (
        "Third reading: defeated; Roll Call 235: yeas 17, nays 31",
        "HB 1122 - Niemeyer - 3rd Reading",
        PASSAGE,
    ),
]


@pytest.mark.parametrize("action,text,labels", PAIRS)
def test_real_pair_gets_the_intended_label(action, text, labels):
    assert classify_motion("in", text, bill_action=action) == labels


@pytest.mark.parametrize("action,text,labels", PAIRS)
def test_without_the_action_a_bare_text_is_never_passage(action, text, labels):
    # fail closed: no single paired action, no new label
    expected = PASSAGE if text.endswith("3rd Reading") else []
    assert classify_motion("in", text) == expected


def test_only_conference_reports_are_new_passage_labels():
    new = [
        (a, t)
        for a, t, labels in PAIRS
        if labels == PASSAGE and classify_motion("in", t) == []
    ]
    assert len(new) == 4
    assert all("onference Committee Report" in a for a, _ in new)


def test_the_word_concur_alone_never_makes_passage():
    for action in (
        "House concurred with Senate amendments; Roll Call 1: yeas 90, nays 0",
        "Concurrence in conference report adopted; Roll Call 1: yeas 90, nays 0",
    ):
        assert classify_motion("in", "HB 1 - Someone", bill_action=action) == []


@pytest.mark.parametrize(
    "action",
    [
        # an amendment vote that mentions adoption or a conference report is still an amendment vote
        "Amendment #3 (Smith) prevailed; Conference Committee Report 1: adopted; Roll Call 5: yeas 60, nays 30",
        "Amendment #3 (Smith) failed; Roll Call 5: yeas 20, nays 70",
    ],
)
def test_an_amendment_action_is_never_passage(action):
    assert classify_motion("in", "HB 1 - Smith", bill_action=action) == []


@pytest.mark.parametrize(
    "action",
    [
        "Second reading: adopted amendment #1 (Smith); Roll Call 35: yeas 93, nays 0",
        "Second reading: adopted; amendment #1 prevailed Roll Call 35: yeas 93, nays 0",
        "Second reading: adopted voice vote",
    ],
)
def test_a_resolution_text_with_an_amendment_or_voice_action_is_not_passage(action):
    assert classify_motion("in", "HCR 1 - Aylesworth", bill_action=action) == []


def test_a_resolution_rule_needs_a_resolution_text():
    # "Second reading: adopted" on a bill's own vote text is not a resolution adoption
    action = "Second reading: adopted Roll Call 35: yeas 93, nays 0"
    assert classify_motion("in", "HB 1 - Aylesworth", bill_action=action) == []
    assert classify_motion("in", "HJR 1 - Aylesworth", bill_action=action) == []


def test_a_refused_conference_report_is_passage_by_shape_not_verified():
    # no refused report is stored for 2026: this wording is a SHAPE, not a real text
    action = "Conference Committee Report 1: rejected by the House; Roll Call 9: yeas 40, nays 50"
    assert classify_motion("in", "HB 1 - Someone", bill_action=action) == PASSAGE


# --- pairing by chamber and roll call number -----------------------------------------------------------------------------


def _action(chamber, desc):
    return {"chamber": {"name": chamber}, "description": desc}


def test_roll_call_actions_key_is_chamber_and_number():
    found = in_bills.INBillScraper._roll_call_actions(
        [
            _action("House", "Third reading: passed; Roll Call 7: yeas 90, nays 1"),
            _action("Senate", "Third reading: passed; Roll Call 7: yeas 40, nays 1"),
            _action("House", "Motion to concur filed"),
            {"chamber": {"name": "House"}},
        ]
    )
    assert sorted(found) == [("lower", 7), ("upper", 7)]
    assert found[("lower", 7)] == [
        "Third reading: passed; Roll Call 7: yeas 90, nays 1"
    ]


def test_an_action_of_another_chamber_name_is_not_paired():
    found = in_bills.INBillScraper._roll_call_actions(
        [
            _action("Governor", "Third reading: passed; Roll Call 7: yeas 90, nays 1"),
            {"chamber": None, "description": "Roll Call 8: yeas 1, nays 0"},
        ]
    )
    assert found == {}


CONF = "Rules Suspended. Conference Committee Report 1: adopted by the House; Roll Call {n}: yeas 56, nays 37"
CONCUR = "House concurred with Senate amendments; Roll Call {n}: yeas 72, nays 21"


def _scrape_one(name, actions, bill_id="HB 1"):
    scraper = in_bills.INBillScraper.__new__(in_bills.INBillScraper)
    path = os.path.join(FIXTURES, name)
    scraper.warning = lambda *a, **k: None
    client = types.SimpleNamespace(
        identify_redirect_url=lambda link: "https://x/" + name
    )
    n = int(name.split("-")[1])
    rollcall = {"link": f"/2026/rollcalls/{n}", "results": _counts(path)}
    with tempfile.TemporaryDirectory() as d:  # the scraper deletes the PDF it reads
        copy = os.path.join(d, name)
        shutil.copy(path, copy)
        scraper.urlretrieve = lambda url, headers=None: (
            copy,
            types.SimpleNamespace(headers={"Content-Type": "application/pdf"}),
        )
        (vote,) = list(
            scraper._process_votes(
                [rollcall], bill_id, "lower", "2026", client, actions
            )
        )
    return vote


# HB1001-372-H.pdf is the House roll call 372 on HB 1001, whose vote text is the bare "HB 1001 - Miller D" and whose
# real bill action is "House concurred with Senate amendments; Roll Call 372: yeas 72, nays 21".
@pytest.mark.parametrize(
    "actions,labels",
    [
        ([_action("House", CONCUR.format(n=372))], []),
        # the same bare text paired with a conference action is passage: the label really comes from the action
        ([_action("House", CONF.format(n=372))], PASSAGE),
        # not exactly one action for this chamber and number: unlabelled
        ([], []),
        ([_action("House", CONF.format(n=371))], []),
        ([_action("Senate", CONF.format(n=372))], []),
        (
            [
                _action("House", CONF.format(n=372)),
                _action("House", CONCUR.format(n=372)),
            ],
            [],
        ),
    ],
)
def test_scraper_pairs_the_roll_call_with_exactly_one_action(actions, labels):
    vote = _scrape_one("HB1001-372-H.pdf", actions)
    assert vote.motion_text == "HB 1001 - Miller D"
    assert vote.motion_classification == labels


@pytest.mark.parametrize(
    "name,action,labels",
    [
        (
            "HB1001-107-H.pdf",
            "Third reading: passed; Roll Call 107: yeas 76, nays 15",
            PASSAGE,
        ),
        (
            "HB1002-88-H.pdf",
            "Amendment #15 (Andrade) failed; Roll Call 88: yeas 33, nays 62",
            [],
        ),
        (
            "HB1002-99-H.pdf",
            "Appeal the ruling of the chair (Pierce M); ruling of the chair sustained Roll Call 99: yeas 63, nays 30",
            [],
        ),
    ],
)
def test_real_pdfs_with_their_real_actions_keep_their_labels(name, action, labels):
    n = int(name.split("-")[1])
    assert f"Roll Call {n}:" in action
    assert _scrape_one(name, [_action("House", action)]).motion_classification == labels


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


# --- OPEN-1599 follow-up: passage only on a bill or a constitutional-amendment joint resolution --------------------------


@pytest.mark.parametrize(
    "bill_id,expected",
    [
        ("HB 1002", True),
        ("SB 76", True),
        ("HJR 3", True),
        ("SJR 1", True),
        ("sjr 1", True),
        ("HCR 1", False),
        ("SCR 4", False),
        ("HR 28", False),
        ("SR 9", False),
        ("HC 1", False),
        ("", False),
        (None, False),
    ],
)
def test_passage_only_on_a_bill_or_a_joint_resolution(bill_id, expected):
    assert in_bills.counts_for_passage(bill_id) is expected


@pytest.mark.parametrize("bill_id", ["HCR 1", "SCR 1", "HR 28", "SR 9", "XX 1"])
def test_a_third_reading_text_on_a_resolution_is_not_passage(bill_id):
    text = f"{bill_id} - Someone - 3rd Reading"
    assert classify_motion("in", text) == PASSAGE  # the text alone says passage
    assert in_bills.classify_in_vote(text, bill_id) == []


@pytest.mark.parametrize("bill_id", ["HCR 1", "SCR 1", "HR 28", "SR 9"])
def test_a_resolution_adoption_action_is_not_passage(bill_id):
    action = "Second reading: adopted Roll Call 35: yeas 93, nays 0"
    assert in_bills.classify_in_vote(f"{bill_id} - Someone", bill_id, action) == []


@pytest.mark.parametrize("bill_id", ["HB 1002", "SB 76", "HJR 3", "SJR 1"])
def test_a_third_reading_on_a_bill_or_joint_resolution_stays_passage(bill_id):
    text = f"{bill_id} - Someone - 3rd Reading"
    assert in_bills.classify_in_vote(text, bill_id) == PASSAGE


@pytest.mark.parametrize("bill_id", ["HB 1303", "SB 91", "SJR 1", "HCR 1"])
def test_a_concurrence_is_unlabelled_on_every_prefix(bill_id):
    for action in (
        "House concurred with Senate amendments; Roll Call 377: yeas 96, nays 0",
        "Concurrence defeated; Roll Call 399: yeas 48, nays 42",
    ):
        assert in_bills.classify_in_vote(f"{bill_id} - X", bill_id, action) == []


def test_a_conference_report_on_a_bill_stays_passage_and_on_a_resolution_does_not():
    action = CONF.format(n=1)
    assert in_bills.classify_in_vote("HB 1 - X", "HB 1", action) == PASSAGE
    assert in_bills.classify_in_vote("HCR 1 - X", "HCR 1", action) == []


@pytest.mark.parametrize(
    "bill_id,labels",
    [("HB 1001", PASSAGE), ("SJR 1", PASSAGE), ("HCR 1", []), ("SR 2", [])],
)
def test_scraper_drops_passage_for_a_resolution_vote(bill_id, labels):
    vote = _scrape_one(
        "HB1001-107-H.pdf",
        [_action("House", "Third reading: passed; Roll Call 107: yeas 76, nays 15")],
        bill_id,
    )
    assert vote.motion_classification == labels


# --- OPEN-1660: the bill's actions are read twice (action loop, then the roll-call pairing) ---------------------------------


def test_scrape_gives_the_pairing_the_actions_the_loop_already_read(monkeypatch):
    """Drives INBillScraper.scrape with a fake API: the real ApiClient.unpaginate generator feeds the action loop and then
    _process_votes. On the v192 code the generator was used up by the loop, so the conference adoption got no label."""
    name = "HB1001-372-H.pdf"
    path = os.path.join(FIXTURES, name)
    action = {
        "chamber": {"name": "House"},
        "description": CONF.format(n=372),
        "date": "2026-02-20T10:00:00",
        "sequence": 1,
    }
    bill_json = {
        "description": "A bill",
        "originChamber": "House",
        "latestVersion": {"subjects": [], "digest": None},
        "actions": {"link": "/actions"},
        "all_rollcalls": [{"link": "/2026/rollcalls/372", "results": _counts(path)}],
        "versions": [],
    }

    real_unpaginate = in_bills.ApiClient.unpaginate

    class FakeClient:
        root = "https://x/"

        def __init__(self, scraper):
            pass

        def get_session_no(self, session):
            return 1

        def get(self, resource, **kwargs):
            if resource == "bills":
                return {
                    "items": [
                        {
                            "billName": "HB1001",
                            "displayName": "HB 1001",
                            "link": "/b",
                            "type": "BILL",
                        }
                    ]
                }
            if resource == "bill":
                return bill_json
            return {"items": [action]}  # bill_actions: one page, no nextLink

        def unpaginate(self, result):
            return real_unpaginate(self, result)  # the real generator

        def identify_redirect_url(self, link):
            return "https://x/" + name

    monkeypatch.setattr(in_bills, "ApiClient", FakeClient)
    scraper = in_bills.INBillScraper.__new__(in_bills.INBillScraper)
    scraper.warning = lambda *a, **k: None
    scraper.logger = types.SimpleNamespace(warning=lambda *a, **k: None)
    with tempfile.TemporaryDirectory() as d:
        copy = os.path.join(d, name)
        shutil.copy(path, copy)
        scraper.urlretrieve = lambda url, headers=None: (
            copy,
            types.SimpleNamespace(headers={"Content-Type": "application/pdf"}),
        )
        vote = next(
            o for o in scraper.scrape("2026") if isinstance(o, in_bills.VoteEvent)
        )
    assert vote.motion_text == "HB 1001 - Miller D"
    assert vote.motion_classification == PASSAGE
