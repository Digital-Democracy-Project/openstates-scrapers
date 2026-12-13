"""OPEN-1670: a Tennessee 114th floor vote's name lists end with the list's own total ("Mr. Speaker Sexton -- 74."), which
must not stay on the last voter's name, and a lone "Passed"/"Failed" line must stay in the motion text (as on v192).

REAL (quoted from the stored 114S1 rows on the Mac copy, 2026-12-13): the motion line "FLOOR VOTE: REGULAR CALENDAR LAY ON THE
TABLE MOTION TO ADOPT  AMENDMENT # 1 BY MITCHELL PASSAGE ON THIRD CONSIDERATION  1/29/2025", the stored tallies 74 aye / 23 no,
and the glued last names "Mr. Speaker Sexton -- 74." (Aye), "Towns -- 23." (No) and "Warner -- 8." (present and not voting,
another stored event). MADE UP: HB 6004's number on the line, every other voter name, and the order of the lines: the saved
panel's exact markup is not available, so both a <br/> and a <br/> plus &nbsp; run version are covered.
"""
from test_tn_114_shapes import (
    NB,
    bill_page,
    counts,
    names,
    panels,
    tally,
    votes,
)

MOTION = (
    "FLOOR VOTE: REGULAR CALENDAR LAY ON THE TABLE MOTION TO ADOPT  AMENDMENT # 1 "
    "BY MITCHELL PASSAGE ON THIRD CONSIDERATION  1/29/2025"
)
HOUSE = (
    "<strong>House&nbsp;&nbsp; Floor and Committee Votes</strong><br/>"
    f"HB0020 by Reedy - {MOTION}<br/>"
    "Passed<br/>"
    + tally("Ayes", 74)
    + "<br/>"
    + tally("Noes", 23)
    + "<br/>Representatives voting Aye were: Alexander, Atchley, Mr. Speaker Sexton -- 74.<br/>"
    "Representatives voting No were: Cole, Towns -- 23.<br/>"
    "Representatives present and not voting were: Yan, Warner -- 8.<br/>"
)
SENATE = "<strong>Senate</strong><br/>"


def one(monkeypatch, house=HOUSE, sep="<br/>"):
    vs = votes(monkeypatch, bill_page(panels(house, SENATE, sep)))
    assert len(vs) == 1
    return vs[0]


def test_the_lists_total_is_cut_off_the_last_name(monkeypatch):
    v = one(monkeypatch)
    assert names(v, "yes") == ["Alexander", "Atchley", "Mr. Speaker Sexton"]
    assert names(v, "no") == ["Cole", "Towns"]
    assert names(v, "not voting") == ["Yan", "Warner"]
    assert counts(v)["yes"] == 74 and counts(v)["no"] == 23


def test_the_same_with_br_and_nbsp_runs(monkeypatch):
    v = one(monkeypatch, sep=NB * 10 + "<br/>")
    assert names(v, "yes")[-1] == "Mr. Speaker Sexton"
    assert names(v, "no")[-1] == "Towns"


def test_a_single_name_list_with_a_total(monkeypatch):
    house = HOUSE.replace("Cole, Towns -- 23.", "Towns -- 23.")
    assert names(one(monkeypatch, house), "no") == ["Towns"]


def test_the_result_word_stays_in_the_motion_text(monkeypatch):
    v = one(monkeypatch)
    assert v["motion_text"].startswith(MOTION)
    assert v["motion_text"].endswith("Passed")
    failed = one(monkeypatch, HOUSE.replace("Passed<br/>", "Failed<br/>", 1))
    assert failed["motion_text"].endswith("Failed")


def test_the_old_trailing_dash_and_plain_ends_still_parse(monkeypatch):
    house = HOUSE.replace("Mr. Speaker Sexton -- 74.", "Mr. Speaker Sexton -").replace(
        "Cole, Towns -- 23.", "Cole, Towns"
    )
    v = one(monkeypatch, house)
    assert names(v, "yes")[-1] == "Mr. Speaker Sexton"
    assert names(v, "no") == ["Cole", "Towns"]


def test_a_dash_inside_a_name_is_kept(monkeypatch):
    # made up: a hyphenated surname is not a total
    house = HOUSE.replace("Atchley", "Smith-Jones")
    assert "Smith-Jones" in names(one(monkeypatch, house), "yes")


# --- the committee panel (OPEN-1669 follow-up) ---------------------------------------------------------------------
# REAL shape, quoted from the prod agent's read of the saved HB 6001 page (ddp-open-states bf8c57ca, names removed there):
# the date is on the SECOND line, after the <br /> that follows the committee name, and "Passed" is on a THIRD line.
# MADE UP here: the voter names, and HB0020 as the bill (the quoted line is HB6001 by Lamberth).
COMMITTEE_HEAD = (
    "HOUSE FINANCE, WAYS, AND MEANS COMMITTEE OF EXTRAORDINARY SESSION: <br />"
    "Rec. for pass; ref to Calendar & Rules Committee of 1st Extraordinary Session  1/29/2025 <br/> Passed<br/>"
)
COMMITTEE_BODY = (
    NB * 10
    + "Ayes"
    + "." * 43
    + "20<br/>"
    + NB * 10
    + "Noes"
    + "." * 44
    + "5<br/><br/>"
    + NB * 10
    + "Representatives voting Aye were: Alexander, Atchley<br/>"
    + NB * 10
    + "Representatives voting No were: Cole<br/><br/>"
)
REAL_COMMITTEE_MOTION = (
    "HOUSE FINANCE, WAYS, AND MEANS COMMITTEE OF EXTRAORDINARY SESSION: Rec. for pass; "
    "ref to Calendar & Rules Committee of 1st Extraordinary Session"
)


def committee_panel(n=1, bill="HB0020"):
    return "".join(
        f"{bill} by Reedy - " + COMMITTEE_HEAD + COMMITTEE_BODY for _ in range(n)
    )


def test_the_real_committee_panel_is_read_with_the_date_from_its_second_line(
    monkeypatch,
):
    (v,) = votes(monkeypatch, bill_page(panels(committee_panel(), SENATE)))
    assert v["start_date"] == "2025-01-29"
    assert v["result"] == "pass"
    assert v["motion_text"].startswith(REAL_COMMITTEE_MOTION)
    assert v["motion_text"].endswith("1/29/2025  Passed")
    assert counts(v)["yes"] == 20 and counts(v)["no"] == 5
    assert names(v, "yes") == ["Alexander", "Atchley"] and names(v, "no") == ["Cole"]


def test_the_motion_text_matches_the_stored_v192_committee_rows(monkeypatch):
    # stored on the Mac copy (v192 read, no <br/> split): "...1st Extraordinary Session  1/29/2025  Passed"
    (v,) = votes(monkeypatch, bill_page(panels(committee_panel(), SENATE)))
    assert v["motion_text"] == REAL_COMMITTEE_MOTION + "  1/29/2025  Passed"


# the 42 committee roll calls v194 skipped, by bill (prod bf8c57ca): HB 6001 3, 6002 4, 6003 5, 6004 4, 6005 2, 6006 3, 6007 4,
# SB 6001 2, 6002 5, 6003 2, 6004 2, 6005 1, 6006 3, 6007 2. MADE UP: each bill's panel is that many copies of the real shape.
SKIPPED = {
    "HB0001": 3, "HB0002": 4, "HB0003": 5, "HB0004": 4, "HB0005": 2, "HB0006": 3, "HB0007": 4,
    "SB0001": 2, "SB0002": 5, "SB0003": 2, "SB0004": 2, "SB0005": 1, "SB0006": 3, "SB0007": 2,
}  # fmt: skip


def votes_for(monkeypatch, bill_id, panel):
    page = bill_page(panels(panel, SENATE)).replace(
        "HB 0020", bill_id[:2] + " " + bill_id[2:]
    )
    return votes(monkeypatch, page)


def test_all_42_skipped_committee_roll_calls_parse_and_none_is_dropped(monkeypatch):
    assert sum(SKIPPED.values()) == 42
    for bill, n in SKIPPED.items():
        panel = committee_panel(n, bill)
        vs = votes_for(monkeypatch, bill, panel)
        assert len(vs) == n, bill
        assert all(v["start_date"] == "2025-01-29" for v in vs)


def test_a_roll_call_with_no_date_anywhere_is_still_skipped(monkeypatch):
    head = COMMITTEE_HEAD.replace("1/29/2025", "")
    panel = "HB0020 by Reedy - " + head + COMMITTEE_BODY
    assert votes(monkeypatch, bill_page(panels(panel, SENATE))) == []
