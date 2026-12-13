"""OPEN-1662 (owner's decision 2026-12-13, "tally wins"): a Tennessee roll call's result comes from its tally when a simple
majority decides it. The motion text and tally of the first test are the REAL stored 114S1 row (HB 6004, House, 2025-01-30,
54 aye / 44 no / 1 not voting, stored as fail; the bill passed and was signed, Public Chapter 7). The page layout around
them is hand-built like tests/test_tn_114_shapes.py. Nothing touches the network.
"""
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from tn.bills import TNBillScraper, vote_result  # noqa: E402

BASE = "https://wapp.capitol.tn.gov/apps"
REAL_MOTION = "FLOOR VOTE: REGULAR CALENDAR   AS AMENDED PASSAGE ON THIRD CONSIDERATION  1/30/2025  Failed"


def tally(label, n):
    return label + "." * (50 - len(label) - len(str(n))) + str(n)


def page(number, ident, house, extra_header=""):
    return f"""<html><body><div>114th General Assembly</div>
<div id="udpBillInfo"><h2><a href="#">Bill</a><a href="http://example.org/{ident}.pdf">{ident}</a> <small>by <a href="#">*Reedy</a></small></h2></div>
<div class="abstract-container">{extra_header}</div>
<table class="action-table"><tr><td>{number} Date</td><td>x</td></tr><tr class="house"><td>Introduced.</td><td>01/05/2025</td></tr></table>
<ul><li id="tabpanel-votes"><asp:Panel ID="pnlHouseVotes">{house}</asp:Panel><asp:Panel ID="pnlSenateVotes"></asp:Panel></li></ul></body></html>"""


class FakeResponse:
    def __init__(self, text):
        self.text = text
        self.content = text.encode()


def votes(monkeypatch, number, ident, house, abstract="Taxes - Sets a tax."):
    url = f"{BASE}/BillInfo/Default?BillNumber={number}&ga=114"
    s = TNBillScraper.__new__(TNBillScraper)
    s.logger = logging.getLogger("tn-test")
    monkeypatch.setattr(
        s,
        "get",
        lambda u: FakeResponse(page(number, ident, house, abstract)),
        raising=False,
    )
    return [
        o.as_dict()
        for o in s.scrape_bill("114", url, require_assembly=True)
        if o.__class__.__name__ == "VoteEvent"
    ]


def roll(number, motion, ayes, noes, word=""):
    body = f"{number} by Reedy - {motion}<br/>"
    if word:
        body += f"{word}<br/>"
    return body + tally("Ayes", ayes) + "<br/>" + tally("Noes", noes) + "<br/>"


def test_real_hb6004_house_third_consideration_is_pass(monkeypatch):
    (v,) = votes(monkeypatch, "HB6004", "HB 6004", roll("HB6004", REAL_MOTION, 54, 44))
    assert v["motion_text"] == REAL_MOTION
    assert v["motion_classification"] == ["passage"]
    assert v["result"] == "pass"


def test_page_word_failed_with_losing_tally_stays_fail(monkeypatch):
    (v,) = votes(monkeypatch, "HB6004", "HB 6004", roll("HB6004", REAL_MOTION, 40, 55))
    assert v["result"] == "fail"


def test_page_word_passed_on_a_lost_tally_is_fail(monkeypatch):
    motion = "FLOOR VOTE: REGULAR CALENDAR PASSAGE ON THIRD CONSIDERATION 1/30/2025"
    (v,) = votes(
        monkeypatch, "HB6004", "HB 6004", roll("HB6004", motion, 44, 50, "Passed")
    )
    assert v["result"] == "fail"


def test_tie_is_fail(monkeypatch):
    (v,) = votes(
        monkeypatch, "HB6004", "HB 6004", roll("HB6004", REAL_MOTION, 49, 49, "Passed")
    )
    assert v["result"] == "fail"


def test_ordinary_passed_vote_unchanged(monkeypatch):
    motion = "FLOOR VOTE: CONSENT CALENDAR PASSAGE ON THIRD CONSIDERATION 3/31/2025"
    (v,) = votes(
        monkeypatch, "HB0020", "HB 0020", roll("HB0020", motion, 93, 1, "Passed")
    )
    assert v["result"] == "pass"


# The committee heading below is the REAL wording of a saved HB 6001 House Finance, Ways, and Means panel (ddp-open-states
# bf8c57ca): the committee name, a <br />, "Rec. for pass; ... 1/29/2025", another <br/>, then "Passed" and the tally. The
# bill number and sponsor are the real ones; the names are not in it. Which lines follow is what each test below sets.
COMMITTEE_NAME = "HOUSE FINANCE, WAYS, AND MEANS COMMITTEE OF EXTRAORDINARY SESSION: "
COMMITTEE_REC = "Rec. for pass; ref to Calendar & Rules Committee of 1st Extraordinary Session  1/29/2025 "


def committee_panel(*lines):
    return f"HB6001 by Lamberth - {COMMITTEE_NAME}<br />{COMMITTEE_REC}<br/>" + "".join(
        f"{line}<br/>" for line in lines
    )


def test_committee_roll_call_with_tally_and_passed_word_is_pass(monkeypatch):
    # the real 20-5 tally of that panel (the real "Passed" line); a committee roll call WITH a tally is read like any other
    body = committee_panel("Passed", tally("Ayes", 20), tally("Noes", 5))
    (v,) = votes(monkeypatch, "HB6001", "HB 6001", body)
    assert v["start_date"] == "2025-01-29"
    assert v["result"] == "pass"
    assert (v["counts"][0]["value"], v["counts"][1]["value"]) == (20, 5)


def test_made_up_one_line_committee_heading_with_passed_and_no_tally_keeps_page_word(
    monkeypatch,
):
    # MADE UP shape (no real page has it: the real date sits on the line after the committee name): the date on the first
    # line and a "Passed" line, no tally. This is vote_result's no-tally branch (0 yes, 0 no keeps the page's word).
    motion = (
        "HOUSE CALENDAR & RULES COMMITTEE OF EXTRAORDINARY SESSION: Rec. for pass; "
        "ref to Calendar & Rules Committee of Extraordinary Session 1/29/2025"
    )
    body = f"HB6001 by Reedy - {motion}<br/>Passed<br/>"
    (v,) = votes(monkeypatch, "HB6001", "HB 6001", body)
    assert v["result"] == "pass"


def test_real_shape_committee_stub_with_no_tally_and_no_passed_yields_no_vote(
    monkeypatch, caplog
):
    # OPEN-1026 / v195: the 114S1 committee stubs the page lists with the heading and nothing after it (0 yes, 0 no, no
    # voters, no "Passed" line). v192 stored these as "pass"; v195 emits no vote event for them (the warning lines the prod
    # agent counted). Pinned here so a change that stores them again fails.
    body = committee_panel()
    with caplog.at_level(logging.WARNING, logger="tn-test"):
        vs = votes(monkeypatch, "HB6001", "HB 6001", body)
    assert vs == []
    assert "no date in its motion line" in caplog.text


def test_higher_bar_motion_keeps_page_word(monkeypatch):
    motion = "FLOOR VOTE: OVERRIDE OF GOVERNOR'S VETO 3/1/2025 Failed"
    (v,) = votes(monkeypatch, "HB0020", "HB 0020", roll("HB0020", motion, 60, 30))
    assert v["result"] == "fail"


def test_three_fifths_numeric_form_keeps_page_word(monkeypatch):
    motion = (
        "FLOOR VOTE: PASSAGE ON THIRD CONSIDERATION, 3/5 VOTE REQUIRED 3/1/2025 Failed"
    )
    (v,) = votes(monkeypatch, "HB0020", "HB 0020", roll("HB0020", motion, 60, 30))
    assert v["result"] == "fail"


def test_vote_result_unit():
    class B:
        classification = ["bill"]
        subject = []

    class J:  # an ordinary joint resolution: simple majority
        classification = ["joint resolution"]
        subject = ["Education"]

    class CA:  # a constitutional amendment: needs more, keeps the page word
        classification = ["joint resolution"]
        subject = ["Constitutional Amendments"]

    assert vote_result(False, 54, 44, REAL_MOTION, B(), "lower") == "pass"
    assert vote_result(True, 44, 54, "x", B(), "lower") == "fail"
    assert vote_result(True, 0, 0, "x", B(), "lower") == "pass"
    assert vote_result(False, 0, 0, "x", B(), "lower") == "fail"
    assert vote_result(False, 60, 30, "x", J(), "lower") == "pass"
    assert vote_result(False, 60, 30, "x", CA(), "lower") == "fail"
    assert vote_result(True, 60, 30, "x", CA(), "lower") == "pass"


# OPEN-1666: a bill's third-consideration passage needs a majority of ALL members (House 50, Senate 17). The 54-44 row above is
# real; the rows below are MADE-UP tallies on the real motion wording, labelled as such.
def test_made_up_house_40_20_third_consideration_is_fail(monkeypatch):
    (v,) = votes(monkeypatch, "HB6004", "HB 6004", roll("HB6004", REAL_MOTION, 40, 20))
    assert v["result"] == "fail"


def test_made_up_house_50_3_is_pass_and_49_3_is_fail(monkeypatch):
    (a,) = votes(monkeypatch, "HB6004", "HB 6004", roll("HB6004", REAL_MOTION, 50, 3))
    (b,) = votes(monkeypatch, "HB6004", "HB 6004", roll("HB6004", REAL_MOTION, 49, 3))
    assert (a["result"], b["result"]) == ("pass", "fail")


def test_made_up_senate_17_3_pass_16_3_fail(monkeypatch):
    senate = lambda n: roll("SB0020", REAL_MOTION, n, 3)  # noqa: E731
    page_for = lambda body: page(
        "SB0020", "SB 0020", "", "Taxes - Sets a tax."
    ).replace(  # noqa: E731
        '<asp:Panel ID="pnlSenateVotes"></asp:Panel>',
        f'<asp:Panel ID="pnlSenateVotes">{body}</asp:Panel>',
    )
    out = []
    for n in (17, 16):
        url = f"{BASE}/BillInfo/Default?BillNumber=SB0020&ga=114"
        s = TNBillScraper.__new__(TNBillScraper)
        s.logger = logging.getLogger("tn-test")
        monkeypatch.setattr(
            s, "get", lambda u, n=n: FakeResponse(page_for(senate(n))), raising=False
        )
        (v,) = [
            o.as_dict()
            for o in s.scrape_bill("114", url, require_assembly=True)
            if o.__class__.__name__ == "VoteEvent"
        ]
        out.append((v["result"], v["organization"]))
    assert [r for r, _ in out] == ["pass", "fail"]


def test_made_up_second_consideration_and_resolution_keep_plain_tally(monkeypatch):
    second = "FLOOR VOTE: REGULAR CALENDAR PASSAGE ON SECOND CONSIDERATION 1/30/2025"
    (v,) = votes(monkeypatch, "HB6004", "HB 6004", roll("HB6004", second, 40, 20))
    assert v["result"] == "pass"
    resolution = type(
        "R", (), {"classification": ["resolution"], "subject": ["Education"]}
    )()
    assert vote_result(False, 40, 20, REAL_MOTION, resolution, "lower") == "pass"


def test_made_up_higher_bar_and_no_tally_keep_rules():
    class B:
        classification = ["bill"]
        subject = []

    assert (
        vote_result(True, 30, 2, "PASSAGE ON THIRD CONSIDERATION 2/3", B(), "lower")
        == "pass"
    )
    assert (
        vote_result(True, 0, 0, "PASSAGE ON THIRD CONSIDERATION", B(), "lower")
        == "pass"
    )
    assert vote_result(True, 49, 3, REAL_MOTION, B(), "lower") == "fail"
    assert vote_result(True, 50, 3, REAL_MOTION, B(), "lower") == "pass"


def test_made_up_constitutional_amendment_third_consideration_below_50_keeps_page_word():
    class CA:
        classification = ["joint resolution"]
        subject = ["Constitutional Amendments"]

    assert vote_result(True, 49, 3, REAL_MOTION, CA(), "lower") == "pass"


# OPEN-1678: the Senate words its bill passage vote "Third Consideration" (no "passage on"). REAL row, govbot 114th: SB 1585,
# Senate, 2026-04-22, 16 yes / 14 no, page word Failed, the action line says "Failed to pass Senate" (CAMS replay sheet,
# 2026-12-13). The 17-yea floor must apply to it. The 17-yea and 16-yea rows with the other real Senate wordings are made up.
SENATE_MOTION = "FLOOR VOTE: as Amended Third Consideration  4/22/2026  Failed"


def test_real_sb1585_senate_16_14_third_consideration_is_fail():
    class B:
        classification = ["bill"]
        subject = []

    assert vote_result(False, 16, 14, SENATE_MOTION, B(), "upper") == "fail"


def test_made_up_senate_wording_17_yeas_passes_and_16_fails_for_both_wordings():
    class B:
        classification = ["bill"]
        subject = []

    plain = "FLOOR VOTE: Third Consideration  4/7/2025  Passed"
    for motion in (SENATE_MOTION, plain):
        assert vote_result(True, 17, 3, motion, B(), "upper") == "pass", motion
        assert vote_result(True, 16, 3, motion, B(), "upper") == "fail", motion


def test_senate_wording_on_a_resolution_and_a_second_reading_keep_the_plain_tally():
    class R:
        classification = ["resolution"]
        subject = []

    class B:
        classification = ["bill"]
        subject = []

    assert vote_result(False, 16, 14, SENATE_MOTION, R(), "upper") == "pass"
    assert (
        vote_result(True, 16, 14, "FLOOR VOTE: Second Consideration", B(), "upper")
        == "pass"
    )


# OPEN-1669: v193 ended the 114S1 run on a roll call whose motion line has no date (start_date None, core validation error).
# The undated line below is hand-built (where the date lives on the real failing panel is not known); HB 6004's real
# dated motion beside it must still be read.
UNDATED_MOTION = "FLOOR VOTE: Third Consideration"


def test_undated_roll_call_is_skipped_not_emitted_with_no_date(monkeypatch, caplog):
    house = roll("HB6004", UNDATED_MOTION, 60, 10, "Passed") + roll(
        "HB6004", REAL_MOTION, 54, 44
    )
    with caplog.at_level(logging.WARNING, logger="tn-test"):
        vs = votes(monkeypatch, "HB6004", "HB 6004", house)
    assert [v["start_date"] for v in vs] == ["2025-01-30"]
    assert all(v["start_date"] for v in vs)
    assert vs[0]["result"] == "pass" and vs[0]["motion_text"] == REAL_MOTION.strip()
    assert "no date in its motion line" in caplog.text


def test_only_undated_roll_call_still_yields_the_bill(monkeypatch):
    url = f"{BASE}/BillInfo/Default?BillNumber=HB6001&ga=114"
    s = TNBillScraper.__new__(TNBillScraper)
    s.logger = logging.getLogger("tn-test")
    html = page(
        "HB6001",
        "HB 6001",
        roll("HB6001", UNDATED_MOTION, 60, 10, "Passed"),
        "Taxes - Sets a tax.",
    )
    html = html.replace(
        '<small>by <a href="#">*Reedy</a></small>',
        '<small><div>by *Lamberth</div><div id="divCoPrimeSponsors">Cochran, Zachary</div></small>',
    )
    monkeypatch.setattr(s, "get", lambda u: FakeResponse(html), raising=False)
    out = list(s.scrape_bill("114S1", url))
    kinds = [o.__class__.__name__ for o in out]
    assert kinds == ["Bill"]
    sponsors = [(x["name"], x["primary"]) for x in out[0].as_dict()["sponsorships"]]
    assert sponsors == [("Lamberth", True)]
