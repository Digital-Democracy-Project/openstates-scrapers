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


# OPEN-1063, 2026-12-03: the 15 distinct (motion text, chamber) rows of the real 500-bill West Virginia probe on image v128 (prod read
# ops-handoff 371fc19: 500 bills, 210 vote events, every one stored "passage" before this change). (text, events in the sample, label now)
PROBE_500 = [
    ("PASSAGE", 84, ["passage"]),
    ("Passage", 68, ["passage"]),  # the Senate scraper's fixed text
    ("EFFECT FROM PASSAGE", 24, []),
    ("EFFECT Jul 01, 2026", 10, []),
    (
        "BUDGET BILL",
        4,
        ["passage"],
    ),  # SB 250, the budget bill: both saved vote PDFs read 2026-12-03 (see below)
    ("DISPENSE 2ND REFERENCE", 2, []),
    ("EFFECT Jan 01, 2027", 2, []),
    ("HFA CRISS #1 2-25", 2, ["amendment"]),
    ("HFA FLANIGAN & MASTERS 3-5 #1", 2, ["amendment"]),
    ("HFA HORNBUCKLE 3-11", 2, ["amendment"]),
    ("HFA HORNBUCKLE 3-12 #1", 2, ["amendment"]),
    ("HFA HORST. ANDERS & DILLON 2-23 #2", 2, ["amendment"]),
    ("POSTPONE ACTION 1 DAY", 2, []),
    ("PREVIOUS QUESTION", 2, []),
    ("SUSPEND RULE", 2, []),
]


@pytest.mark.parametrize("text,n,expected", PROBE_500)
def test_each_real_probe_motion_text_gets_its_label(text, n, expected):
    assert vote_classification(text) == expected


def test_of_the_210_real_probe_vote_events_only_the_two_passage_texts_stay_passage():
    assert sum(n for _, n, _ in PROBE_500) == 210
    counts = {}
    for text, n, _ in PROBE_500:
        label = (vote_classification(text) or ["unlabelled"])[0]
        counts[label] = counts.get(label, 0) + n
    # before: 210 passage; now: PASSAGE 84 + Passage 68 + BUDGET BILL 4 passage, 10 floor amendments, 44 unlabelled (EFFECT, procedural)
    assert counts == {"passage": 156, "amendment": 10, "unlabelled": 44}


# ── the call site (Review Tickets, #362 review): scrape_house_vote must use vote_classification(), not a hard-coded label ──


def _house_vote_pdf_text(motion):
    """What convert_pdf gives for a House roll-call PDF (bytes, one line each): a date line, the motion line two lines above the
    'Yeas: Nays: Absent:' line, and a 'PASSED' ending."""
    lines = [
        b"HOUSE OF DELEGATES",
        b"3/11/2026",
        motion.encode(),
        b"",
        b"    Yeas: 90 Nays: 8 Absent: 2   PASSED",
        b"YEAS: 2",
        b"Abbott   Baker",
    ]
    return b"\n".join(lines)


def _run_scrape_house_vote(monkeypatch, tmp_path, motion):
    import types

    from openstates.scrape import Bill
    from wv import bills as wv_bills

    pdf = tmp_path / "vote.pdf"
    pdf.write_bytes(b"%PDF stub")
    monkeypatch.setattr(
        wv_bills, "convert_pdf", lambda filename, mode: _house_vote_pdf_text(motion)
    )
    fake_self = types.SimpleNamespace(
        urlretrieve=lambda url, timeout=0: (str(pdf), None),
        warning=lambda *a, **k: None,
    )
    bill = Bill("HB 1", "2026", "A bill")
    return list(
        wv_bills.WVBillScraper.scrape_house_vote(
            fake_self, bill, "https://example.org/votes/house/x.pdf"
        )
    )


@pytest.mark.parametrize(
    "motion,expected",
    [
        ("PASSAGE", ["passage"]),
        ("HFA HORNBUCKLE 3-11", ["amendment"]),
        ("EFFECT FROM PASSAGE", []),
        ("PREVIOUS QUESTION", []),
    ],
)
def test_scrape_house_vote_labels_the_vote_through_vote_classification(
    monkeypatch, tmp_path, motion, expected
):
    (vote,) = _run_scrape_house_vote(monkeypatch, tmp_path, motion)
    assert vote.motion_text == motion
    assert vote.motion_classification == expected


def test_a_roll_call_with_a_blank_motion_line_is_never_labelled_passage(
    monkeypatch, tmp_path
):
    # the scraper still stores the old default text "PASSAGE" for a blank motion line, but that default is not evidence
    # of a passage vote: the label stays empty (an unknown motion is never passage)
    (vote,) = _run_scrape_house_vote(monkeypatch, tmp_path, "")
    assert vote.motion_text == "PASSAGE"
    assert vote.motion_classification == []


# The two real SB 250 House vote PDFs (prod read of the saved PDFs, ops-handoff 1d983f7): header lines, then the motion line
# "BUDGET BILL", then the tally line that ends PASSED, one roll call each. (RCS number, date line, tally line, yes, no)
SB250 = [
    (
        "RCS# 178",
        "2/25/2026 1:59 PM",
        "    Yeas: 83  Nays: 14  Absent: 3  Exc: 0  PASSED",
        83,
        14,
    ),
    (
        "RCS# 354",
        "3/5/2026 6:07 PM",
        "    Yeas: 68  Nays: 15  Absent: 16  Exc: 0  PASSED",
        68,
        15,
    ),
]


@pytest.mark.parametrize("rcs,date_line,tally,yes,no", SB250)
def test_the_budget_bill_vote_on_sb_250_is_labelled_passage_through_the_scraper(
    monkeypatch, tmp_path, rcs, date_line, tally, yes, no
):
    import types

    from openstates.scrape import Bill
    from wv import bills as wv_bills

    text = "\n".join(
        [
            "West Virginia House of Delegates",
            "87TH LEGISLATURE - Regular Session",
            f"SB 250    Budget Bill    {rcs}",
            date_line,
            "BUDGET BILL",
            "",  # the PDF text has a blank line between the motion line and the tally line (prod lists only non-blank lines)
            tally,
            f"YEAS: {yes}",
            "Adkins   Akers",
        ]
    ).encode()
    pdf = tmp_path / "vote.pdf"
    pdf.write_bytes(b"%PDF stub")
    monkeypatch.setattr(wv_bills, "convert_pdf", lambda filename, mode: text)
    fake_self = types.SimpleNamespace(
        urlretrieve=lambda url, timeout=0: (str(pdf), None),
        warning=lambda *a, **k: None,
    )
    (vote,) = list(
        wv_bills.WVBillScraper.scrape_house_vote(
            fake_self,
            Bill("SB 250", "2026", "Budget Bill"),
            "https://example.org/votes/house/x.pdf",
        )
    )
    assert vote.motion_text == "BUDGET BILL"
    assert vote.motion_classification == ["passage"]
    assert vote.result == "pass"
    counted = {c["option"]: c["value"] for c in vote.counts}
    assert counted["yes"] == yes and counted["no"] == no


@pytest.mark.parametrize(
    "text",
    [
        "BUDGET BILL AMENDMENT",
        "HFA BUDGET BILL 2-25",
        "BUDGET BILL EFFECT FROM PASSAGE",
        "THE BUDGET BILL",
    ],
)
def test_the_budget_bill_rule_is_anchored_to_the_exact_text(text):
    # a text that only CONTAINS "budget bill" is not the bill's passage vote (an amendment to it stays what it is)
    assert "passage" not in vote_classification(text)


# ── OPEN-1350 (2026-12-07): the full first scrape of 2026, every distinct motion text on the Mac replica, with the stored
# result counts (pass, fail) and the label each had before this change (read-only query of the 1,146 vote events) ──
# (text, pass, fail, label now)
FULL_2026 = [
    ("PASSAGE", 372, 1, ["passage"]),
    ("Passage", 430, 1, ["passage"]),  # the Senate scraper's fixed text
    ("BUDGET BILL", 2, 0, ["passage"]),
    ("PASSAGE-SENATE AMENDED HB", 87, 0, ["passage"]),
    ("PASSAGE-SUPPLEMENTAL APPROPRIATION", 45, 0, ["passage"]),
    ("ADOPTION", 4, 0, ["passage"]),
    ("ADOPTION JOINT RESOLUTION", 2, 0, ["passage"]),
    ("EFFECT FROM PASSAGE", 103, 0, []),
    ("EFFECT Jan 01, 2027", 2, 0, []),
    ("EFFECT Jul 01, 2026", 26, 1, []),
    ("EFFECT Jul 01, 2027", 2, 1, []),
    ("EFFECT Mar 17, 2026", 1, 0, []),
    ("PREVIOUS QUESTION", 8, 3, []),
    ("SUSPEND CONSTITUTIONAL RULE", 4, 2, []),
    ("SUSPEND RULE", 3, 2, []),
    ("DISPENSE 2ND REFERENCE", 2, 0, []),
    ("REFUSE TO CONCUR IN SENATE AMENDMENT", 2, 0, []),
    ("BILL", 0, 1, []),
    ("CONSIDERATION", 0, 1, []),
    ("POSTPONE ACTION 1 DAY", 0, 1, []),
    ("SECONDS", 0, 1, []),
    ("TAKE FROM TABLE", 0, 1, []),
    ("TABLE DISCHARGE JUDICIARY", 1, 0, []),
    ("TABLE HFA KIMBLE 3-14 #1", 0, 1, []),
    ("5 MIN DEBATE EACH ON AMENDMENT", 1, 0, []),
    ("DEBATE LIMIT TO 5 MIN", 1, 0, []),
    ("H GO AM #1", 1, 0, []),
    ("MCGHEEHAN 2-9 #1 REVISED", 1, 0, []),
    ("PUSHKIN 3-3", 0, 1, []),
    ("HFA KIMBLE 3-14 #1", 0, 1, ["amendment"]),
    ("HFA CRISS #1 2-25", 1, 0, ["amendment"]),
]


@pytest.mark.parametrize("text,n_pass,n_fail,expected", FULL_2026)
def test_each_motion_text_of_the_full_2026_scrape(text, n_pass, n_fail, expected):
    assert vote_classification(text) == expected


def test_new_passage_texts_are_passage_in_any_case_and_only_exact_forms():
    for text in [
        "PASSAGE-SENATE AMENDED HB",
        "Passage-Senate Amended HB",
        "PASSAGE-SUPPLEMENTAL APPROPRIATION",
        "ADOPTION",
        "ADOPTION JOINT RESOLUTION",
    ]:
        assert vote_classification(text) == ["passage"], text
    for text in [
        "TABLE PASSAGE-SENATE AMENDED HB",
        "PASSAGE-SENATE AMENDED HB EFFECT",
        "PASSAGE-SUPPLEMENTAL APPROPRIATION EFFECT",
        "ADOPTION OF AMENDMENT",
        "RECONSIDER ADOPTION",
        "HFA ADOPTION 3-1",
    ]:
        assert "passage" not in vote_classification(text), text


def test_relabel_count_of_the_first_scrape_house_final_votes():
    # before this change the three new texts and the adoption texts were unlabelled; after it they are passage
    relabelled = sum(
        p + f
        for t, p, f, _ in FULL_2026
        if t
        in {
            "PASSAGE-SENATE AMENDED HB",
            "PASSAGE-SUPPLEMENTAL APPROPRIATION",
            "ADOPTION",
            "ADOPTION JOINT RESOLUTION",
        }
    )
    assert relabelled == 138
    # nothing that was labelled changes: PASSAGE / Passage / BUDGET BILL stay passage, amendments stay amendment
    assert (
        sum(p + f for t, p, f, e in FULL_2026 if e == ["passage"])
        == 372 + 1 + 430 + 1 + 2 + 138
    )


@pytest.mark.parametrize(
    "motion,expected",
    [
        ("PASSAGE-SENATE AMENDED HB", ["passage"]),
        ("PASSAGE-SUPPLEMENTAL APPROPRIATION", ["passage"]),
        ("ADOPTION JOINT RESOLUTION", ["passage"]),
        ("PREVIOUS QUESTION", []),
    ],
)
def test_scrape_house_vote_labels_the_new_texts(
    monkeypatch, tmp_path, motion, expected
):
    (vote,) = _run_scrape_house_vote(monkeypatch, tmp_path, motion)
    assert vote.motion_classification == expected
