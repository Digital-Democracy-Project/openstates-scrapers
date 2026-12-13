"""OPEN-1649 follow-up: the real shapes of the Tennessee 114th pages, from the prod agent's read of its six saved pages
(ddp-open-states notes/ops-handoff 692051ac, 2026-12-12). FIXTURES ARE HAND-BUILT from those quoted lines, NOT saved pages:
the page bodies stay on the prod host. What is NOT known and so not pinned: the exact whitespace between a panel's lines
(both <br/> alone and <br/> plus an &nbsp; run are covered), how the Nay list is worded, how a list ends, whether the
Senate's "FLOOR VOTE: Third Consideration" line carries a date, and the committee-vote wording. Nothing touches the network.
"""
import logging
import os
import sys

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from tn.bills import TNBillScraper  # noqa: E402

BASE = "https://wapp.capitol.tn.gov/apps"
NB = "&nbsp;"


def tally(label, n):
    return label + "." * (50 - len(label) - len(str(n))) + str(n)


LISTING = f"""<html><body>
<h1> <small class="block"><span style="color: #FFFFFF;">Legislation </span></small> 114th General Assembly (2025-2026) </h1>
<span id="content"><TABLE><thead><th colspan='2' scope='col'>HB0001 - HB0032</th></thead><TBODY><tr valign='top'>
<TD WIDTH='125'><A style='font-size:1em;' HREF='{BASE}/BillInfo/Default?BillNumber=HB0001&ga=114' TITLE='HB0001 by Lamberth - Education' aria-label='Bill HB0001 by Lamberth, subject: Education'>HB0001</a><br />
<A style='font-size:1em;' HREF='{BASE}/BillInfo/Default?BillNumber=HB0002&ga=114' TITLE='HB0002 by Smith - Taxes' aria-label='Bill HB0002 by Smith, subject: Taxes'>HB0002</a><br /></TD>
</tr></TBODY></TABLE></span></body></html>"""

INDEX = f"""<html><body><h1> 114th General Assembly (2025-2026) </h1><table><tr>
<TD class='webindex'><A HREF='{BASE}/Indexes/BillIndex?startNum=HB0001&endNum=HB0032&ga=114'>HB0001 - HB0032</a></TD>
</tr></table></body></html>"""


def bill_page(votes):
    return f"""<html><body><div>114th General Assembly</div>
<div id="udpBillInfo"><h2><a href="#">Bill</a><a href="http://example.org/HB0020.pdf">HB 0020</a> <small>by <a href="#">*Reedy</a></small></h2></div>
<div class="abstract-container">Taxes - Sets a tax.</div>
<table class="action-table"><tr><td>HB0020 Date</td><td>x</td></tr><tr class="house"><td>Introduced.</td><td>01/05/2025</td></tr></table>
<ul><li id="tabpanel-votes" data-tab="votes">{votes}</li></ul></body></html>"""


def panels(house, senate, sep="<br/>"):
    return (
        f'<asp:Panel ID="pnlHouseVotes" runat="server" aria-label="House Votes">{house}</asp:Panel>'
        f'<asp:Panel ID="pnlSenateVotes" runat="server" aria-label="Senate Votes">{senate}</asp:Panel>'
    ).replace("<br/>", sep)


HOUSE = (
    "<strong>House&nbsp;&nbsp; Floor and Committee Votes</strong><br/>"
    "HB0020 by Reedy - FLOOR VOTE: CONSENT CALENDAR PASSAGE ON THIRD CONSIDERATION 3/31/2025<br/>"
    "Passed<br/>"
    + tally("Ayes", 93)
    + "<br/>"
    + tally("Noes", 1)
    + "<br/>"
    + tally("Present and not voting", 2)
    + "<br/>Representatives voting Aye were: Alexander, Atchley, Baum<br/>"
    "Representatives voting No were: Cole<br/>"
    "Representatives present and not voting were: Zed, Yan<br/>"
    # a second vote in the same panel: a committee's
    "HB0020 by Reedy - COMMITTEE VOTE: Recommended for passage, refer to Calendar and Rules 3/11/2025<br/>"
    "Passed<br/>" + tally("Ayes", 12) + "<br/>" + tally("Noes", 0) + "<br/>"
)
SENATE = (
    "<strong>Senate moved to substitute and conform to <a href='x'>HB0020</a></strong><br/>"
    "HB0020 by Reedy - FLOOR VOTE: Third Consideration 4/15/2025<br/>"
    "Passed<br/>" + tally("Ayes", 31) + "<br/>" + tally("Noes", 0) + "<br/>"
    "Senators voting Aye were: A, B<br/>"
)


class FakeResponse:
    def __init__(self, text):
        self.text = text
        self.content = text.encode()


def scraper_for(monkeypatch, pages):
    s = TNBillScraper.__new__(TNBillScraper)
    s.logger = logging.getLogger("tn-test")
    monkeypatch.setattr(s, "get", lambda url: FakeResponse(pages[url]), raising=False)
    return s


def votes(monkeypatch, html):
    url = f"{BASE}/BillInfo/Default?BillNumber=HB0020&ga=114"
    s = scraper_for(monkeypatch, {url: html})
    out = [
        o.as_dict()
        for o in s.scrape_bill("114", url, require_assembly=True)
        if o.__class__.__name__ == "VoteEvent"
    ]
    return out


def counts(v):
    return {c["option"]: c["value"] for c in v["counts"]}


def names(v, option):
    return [x["voter_name"] for x in v["votes"] if x["option"] == option]


def check_house_and_senate(vs):
    assert len(vs) == 3
    floor, committee, senate = vs
    assert floor["motion_text"].startswith("FLOOR VOTE: CONSENT CALENDAR PASSAGE")
    assert floor["start_date"] == "2025-03-31" and floor["result"] == "pass"
    assert counts(floor) == {"yes": 93, "no": 1, "not voting": 2}
    assert names(floor, "yes") == ["Alexander", "Atchley", "Baum"]
    assert names(floor, "no") == ["Cole"]
    assert names(floor, "not voting") == ["Zed", "Yan"]
    assert committee["motion_text"].startswith("COMMITTEE VOTE")
    assert committee["start_date"] == "2025-03-11"
    assert counts(committee)["yes"] == 12
    assert senate["start_date"] == "2025-04-15" and senate["result"] == "pass"
    assert counts(senate)["yes"] == 31 and names(senate, "yes") == ["A", "B"]


def test_panels_with_br_lines_only_are_read(monkeypatch):
    check_house_and_senate(votes(monkeypatch, bill_page(panels(HOUSE, SENATE))))


def test_panels_with_br_and_nbsp_runs_are_read_the_same(monkeypatch):
    sep = NB * 10 + "<br/>"
    check_house_and_senate(votes(monkeypatch, bill_page(panels(HOUSE, SENATE, sep))))


def test_names_with_the_old_trailing_dash_still_parse(monkeypatch):
    house = HOUSE.replace(
        "Alexander, Atchley, Baum<br/>", "Alexander, Atchley, Baum -<br/>"
    )
    vs = votes(monkeypatch, bill_page(panels(house, SENATE)))
    assert names(vs[0], "yes") == ["Alexander", "Atchley", "Baum"]


def test_nay_worded_list_is_read(monkeypatch):
    house = HOUSE.replace("voting No were", "voting Nay were")
    assert names(votes(monkeypatch, bill_page(panels(house, SENATE)))[0], "no") == [
        "Cole"
    ]


def test_a_failed_vote_is_not_marked_passed(monkeypatch):
    # OPEN-1662: the result follows the tally, so a failed vote is one the tally lost (here 10 aye, 60 no)
    house = (
        HOUSE.replace("Passed<br/>", "Failed<br/>", 1)
        .replace(tally("Ayes", 93), tally("Ayes", 10))
        .replace(tally("Noes", 1), tally("Noes", 60))
    )
    assert votes(monkeypatch, bill_page(panels(house, SENATE)))[0]["result"] == "fail"


def test_floor_and_committee_wordings_are_labelled_by_the_motion_rules():
    floor = "FLOOR VOTE: CONSENT CALENDAR PASSAGE ON THIRD CONSIDERATION 3/31/2025"
    assert "passage" in classify_motion("tn", floor)
    concur = "FLOOR VOTE: Motion to Concur House Amendment # 2 4/17/2025"
    assert "passage" not in classify_motion("tn", concur)


def test_listing_with_the_real_mixed_case_anchors_gives_the_bill_links():
    page = lxml.html.fromstring(LISTING)
    page.make_links_absolute(f"{BASE}/Indexes/BillIndex")
    s = TNBillScraper.__new__(TNBillScraper)
    s.check_listing_assembly("114", "listing", page)
    from tn.bills import PAST_BILL_LINK_XPATH

    assert sorted(page.xpath(PAST_BILL_LINK_XPATH)) == [
        f"{BASE}/BillInfo/Default?BillNumber=HB0001&ga=114",
        f"{BASE}/BillInfo/Default?BillNumber=HB0002&ga=114",
    ]


def test_index_with_the_real_header_and_range_cell_passes_the_assembly_check():
    page = lxml.html.fromstring(INDEX)
    TNBillScraper.__new__(TNBillScraper).check_index_assembly("114", page)


def test_bill_page_marker_and_url_pass_the_page_check(monkeypatch):
    url = f"{BASE}/BillInfo/Default?BillNumber=HB0020&ga=114"
    page = lxml.html.fromstring(bill_page(panels(HOUSE, SENATE)))
    assert TNBillScraper.__new__(TNBillScraper).bill_page_in_assembly("114", url, page)
