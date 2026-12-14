"""OPEN-1679: a Tennessee House panel with a hyphenated sponsor ("HB0466 by Helton-Haynes - ...") was not split, so the
companion bill's committee roll calls stayed inside the Senate bill's floor roll call and the last one overwrote it
(SB 1385 House 4/7/2025 stored 8-0 'fail' against the legislature's 95-0). FIXTURE: the real SB 1385 House panel, read
on the live page by the Research Questions session on 2026-12-14 (ddp-agents notes-for-ramon
tn-sb1385-votes-panel-and-sb202-assemblies-20261214.md): the names, tallies, headings and the <br> / &nbsp; structure are
from that read; the exact whitespace of the page is rebuilt from its outerHTML sketch. Nothing touches the network."""
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from tn.bills import TNBillScraper  # noqa: E402

BASE = "https://wapp.capitol.tn.gov/apps"
NB = "&nbsp;"

FLOOR_NAMES = (
    "Alexander, Atchley, Barrett, Baum, Behn, Boyd, Bricken, Brooks, Bulso, Burkhart, Butler, Camper, Carringer, Cepicky, "
    "Chism, Clemmons, Cochran, Crawford, Darby, Davis, Doggett, Eldridge, Faison, Farmer, Freeman, Fritts, Gant, Garrett, "
    "Gillespie, Grills, Hakeem, Hale, Hardaway, Harris, Haston, Hawk, Helton-Haynes, Hemmer, Hicks G, Hicks T, Hill, "
    "Howell, Hulsey, Hurt, Johnson, Jones J, Jones R, Keisling, Kumar, Lafferty, Lamberth, Leatherwood, Littleton, Love, "
    "Lynn, Maberry, Marsh, Martin B, Martin G, McCalmon, McKenzie, Mitchell, Moody, Moon, Parkinson, Pearson, Powell, "
    "Powers, Raper, Reedy, Reeves, Reneau, Rudd, Rudder, Russell, Salinas, Scarbrough, Shaw, Sherrell, Slater, Sparks, "
    "Stevens, Stinnett, Terry, Todd, Towns, Travis, Vaughan, Vital, Warner, White, Williams, Wright, Zachary, "
    "Mr. Speaker Sexton"
)
HEALTH_NAMES = (
    "Brooks, Capley, Carringer, Clemmons, Farmer, Gant, Helton-Haynes, Hemmer, Hicks G, Hicks T, Hill, Kumar, "
    "Leatherwood, Lynn, Martin B, McKenzie, Mitchell, Rudder, Sherrell, Terry, White, Williams"
)
SUB_NAMES = "Gant, Hill, Leatherwood, Martin B, McKenzie, Mitchell, Terry, Williams"


def tally(label, n):
    return NB * 10 + label + "." * (50 - len(label) - len(str(n))) + str(n) + "<br>"


def roll_call(heading, result, ayes, names, sponsor_line):
    return (
        f"{sponsor_line} - {heading}<br>{result}<br>"
        + tally("Ayes", ayes)
        + tally("Noes", 0)
        + f"<br>Representatives voting Aye were: {names} -- {ayes}.<br><br>"
    )


def house_panel(sponsor_of_companion="Helton-Haynes"):
    s = sponsor_of_companion
    return (
        "<h3>House Floor and Committee Votes</h3>"
        "<strong>House moved to substitute and conform to <a href='x'>SB1385</a></strong><br><br>"
        + roll_call(
            "FLOOR VOTE: REGULAR CALENDAR    PASSAGE ON THIRD CONSIDERATION  4/7/2025",
            "Passed",
            95,
            FLOOR_NAMES,
            "SB1385 by Watson",
        )
        + f"HB0466 by {s} - HOUSE CALENDAR &amp; RULES COMMITTEE: <br>"
        "H. Placed on Regular Calendar for 4/7/2025 4/3/2025<br>Voice Vote - Ayes Prevail<br><br>"
        + roll_call(
            "HOUSE HEALTH COMMITTEE: <br>Rec. for pass. if am., ref. to  Calendar & Rules Committee  4/1/2025",
            "Passed",
            22,
            HEALTH_NAMES,
            f"HB0466 by {s}",
        )
        + roll_call(
            "HOUSE HEALTH SUBCOMMITTEE: <br>Rec for pass if am by s/c ref. to  Health Committee  3/19/2025",
            "Passed",
            8,
            SUB_NAMES,
            f"HB0466 by {s}",
        )
    )


def page(house):
    return f"""<html><body><div>114th General Assembly</div>
<div id="udpBillInfo"><h2><a href="#">Bill</a><a href="http://example.org/SB1385.pdf">SB 1385</a>
<small>by <a href="#">*Watson</a></small></h2></div>
<div class="abstract-container">Taxes - Sets a tax.</div>
<table class="action-table"><tr><td>SB1385 Date</td><td>x</td></tr><tr class="house"><td>Introduced.</td><td>01/05/2025</td></tr></table>
<asp:Panel ID="pnlHouseVotes" runat="server"><p>{house}</p></asp:Panel>
<asp:Panel ID="pnlSenateVotes" runat="server"><p></p></asp:Panel>
</body></html>"""


class FakeResponse:
    def __init__(self, text):
        self.text = text
        self.content = text.encode()


def votes(monkeypatch, html, number="SB1385"):
    url = f"{BASE}/BillInfo/Default?BillNumber={number}&ga=114"
    s = TNBillScraper.__new__(TNBillScraper)
    s.logger = logging.getLogger("tn-test")
    monkeypatch.setattr(s, "get", lambda u: FakeResponse(html), raising=False)
    return [
        o.as_dict()
        for o in s.scrape_bill("114", url, require_assembly=True)
        if o.__class__.__name__ == "VoteEvent"
    ]


def counts(v):
    return {c["option"]: c["value"] for c in v["counts"]}


def yes_names(v):
    return [x["voter_name"] for x in v["votes"] if x["option"] == "yes"]


def test_sb1385_house_floor_roll_call_is_95_0_pass_with_95_names(monkeypatch):
    vs = votes(monkeypatch, page(house_panel()))
    assert (
        len(vs) == 1
    )  # the HB0466 committee roll calls belong to HB 466, not this bill
    v = vs[0]
    assert v["motion_text"].startswith("FLOOR VOTE: REGULAR CALENDAR")
    assert v["start_date"] == "2025-04-07" and v["result"] == "pass"
    assert counts(v)["yes"] == 95 and counts(v)["no"] == 0
    assert len(yes_names(v)) == 95
    assert yes_names(v)[-1] == "Mr. Speaker Sexton"
    assert "Helton-Haynes" in yes_names(v)
    assert "Gant" in yes_names(v) and len(set(yes_names(v))) == 95


def test_a_plain_sponsor_gives_the_same_result(monkeypatch):
    v = votes(monkeypatch, page(house_panel("Haynes")))[0]
    assert counts(v)["yes"] == 95 and v["result"] == "pass" and len(yes_names(v)) == 95


@pytest.mark.parametrize("sponsor", ["O'Neill", "Jones-Smith-Lee", "Hicks T"])
def test_other_sponsor_spellings_split_too(monkeypatch, sponsor):
    v = votes(monkeypatch, page(house_panel(sponsor)))[0]
    assert counts(v)["yes"] == 95 and v["result"] == "pass"


def test_hyphenated_sponsor_of_the_bill_itself_keeps_its_own_roll_calls(monkeypatch):
    # HB 466's own House panel: every segment is "HB0466 by Helton-Haynes - ..." (before the fix none of them split,
    # so the bill had no House votes at all).
    html = page(house_panel()).replace("SB1385", "HB0466").replace("SB 1385", "HB 0466")
    vs = votes(monkeypatch, html, number="HB0466")
    assert sorted(counts(v)["yes"] for v in vs) == [8, 22, 95]


def test_names_with_hyphen_space_or_apostrophe_in_lists_do_not_split(monkeypatch):
    house = house_panel().replace(
        "Alexander, Atchley", "O'Neill, Smith-Jones, Van Dyke"
    )
    v = votes(monkeypatch, page(house))[0]
    assert yes_names(v)[:3] == ["O'Neill", "Smith-Jones", "Van Dyke"]
    assert counts(v)["yes"] == 95
