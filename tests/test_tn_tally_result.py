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


def test_committee_line_without_tally_keeps_page_word(monkeypatch):
    # the 9 stored House committee lines: "Rec. for pass", no tally, stored pass
    motion = (
        "HOUSE CALENDAR & RULES COMMITTEE OF EXTRAORDINARY SESSION: Rec. for pass; "
        "ref to Calendar & Rules Committee of Extraordinary Session 1/29/2025"
    )
    body = f"HB6001 by Reedy - {motion}<br/>Passed<br/>"
    (v,) = votes(monkeypatch, "HB6001", "HB 6001", body)
    assert v["result"] == "pass"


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

    assert vote_result(False, 54, 44, REAL_MOTION, B()) == "pass"
    assert vote_result(True, 44, 54, "x", B()) == "fail"
    assert vote_result(True, 0, 0, "x", B()) == "pass"
    assert vote_result(False, 0, 0, "x", B()) == "fail"
    assert vote_result(False, 60, 30, "x", J()) == "pass"
    assert vote_result(False, 60, 30, "x", CA()) == "fail"
    assert vote_result(True, 60, 30, "x", CA()) == "pass"
