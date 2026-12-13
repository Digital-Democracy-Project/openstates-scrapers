"""OPEN-1036: a Tennessee bill page with no sponsor link (or no action table)
raised IndexError in TNBillScraper.scrape_bill and ended the whole run (v106
probe, scrapers/tn/bills.py line 235). Now each is a warning and the bill is
still yielded.

No saved copy of the failing page exists yet, so the page here is a minimal
one built from the selectors scrape_bill reads (div#udpBillInfo h2 a,
div.abstract-container, table.action-table, pnlHouseVotes, pnlSenateVotes).
"""
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from tn.bills import TNBillScraper  # noqa: E402

SPONSOR = '<small>by <a href="#">*Smith</a></small>'
ACTIONS = (
    '<table class="action-table"><tr><td>HB6001 Date</td><td>x</td></tr>'
    '<tr class="house"><td>Introduced.</td><td>01/05/2026</td></tr></table>'
)


def page_html(sponsor=SPONSOR, actions=ACTIONS):
    return f"""<html><body>
<div id="udpBillInfo"><h2><a href="#">Bill</a>
<a href="http://example.org/HB6001.pdf">HB 6001</a> {sponsor}</h2></div>
<div class="abstract-container">Taxes - Sets a tax.</div>
{actions}
<div id="pnlHouseVotes"></div><div id="pnlSenateVotes"></div>
</body></html>"""


class FakeResponse:
    def __init__(self, text):
        self.text = text


def scrape(monkeypatch, html):
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")
    monkeypatch.setattr(scraper, "get", lambda url: FakeResponse(html), raising=False)
    return list(scraper.scrape_bill("114S1", "https://wapp.capitol.tn.gov/b"))


def test_page_with_sponsor_and_actions_is_unchanged(monkeypatch):
    (bill,) = scrape(monkeypatch, page_html())
    assert [s["name"] for s in bill.sponsorships] == ["Smith"]
    assert len(bill.actions) == 1


def test_no_sponsor_link_warns_and_keeps_the_bill(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="tn-test"):
        (bill,) = scrape(monkeypatch, page_html(sponsor=""))
    assert bill.sponsorships == []
    assert len(bill.actions) == 1
    assert "no sponsor link" in caplog.text


def test_no_action_table_warns_and_keeps_the_bill(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="tn-test"):
        (bill,) = scrape(monkeypatch, page_html(actions=""))
    assert bill.actions == []
    assert [s["name"] for s in bill.sponsorships] == ["Smith"]
    assert "no action table" in caplog.text


# OPEN-1661: the real 114S1 HB 6001 header (prod agent note ed10085d, whitespace
# squeezed, trimmed to what was quoted): the prime sponsor is plain text, there
# is no link inside <small>.
REAL_114S1_HEADER = (
    """<html><body>
<div id="udpBillInfo"><h2><a><a href='https://capitol.tn.gov/Bills/114/Bill/HB6001.pdf' target='_blank'>HB 6001</a></a>
<small><div>
 by *Lamberth
</div><div id="divCoPrimeSponsors" class="hidden-info">
 Cochran, Zachary, Todd, Terry, McCalmon, Davis, Warner, Fritts, Littleton, Stevens, Moon, Russell, Howell, Cepicky, Leatherwood, Raper, Martin G, Bulso, Reeves, Grills, Reedy, Moody, Powers
</div></small></h2>
<div class="padded-20"><hr />
<h3>(<a href='https://wapp.capitol.tn.gov/apps/BillInfo/Default?BillNumber=SB6002&GA=114' target='_blank'>SB 6002</a>)
<small>by *Johnson <div id="divCompBillCoPrimeSponsors" class="hidden-info"><span class="FixText">Watson, Yager</span></div></small></h3>
</div></div>
<div class="abstract-container">Taxes - Sets a tax.</div>
"""
    + ACTIONS
    + """
<div id="pnlHouseVotes"></div><div id="pnlSenateVotes"></div></body></html>"""
)


def test_real_114s1_plain_text_sponsor_is_stored(monkeypatch):
    (bill,) = scrape(monkeypatch, REAL_114S1_HEADER)
    assert [(s["name"], s["primary"]) for s in bill.sponsorships] == [
        ("Lamberth", True)
    ]


def test_only_a_co_prime_list_is_not_taken_as_the_sponsor(monkeypatch):
    html = REAL_114S1_HEADER.replace("<div>\n by *Lamberth\n</div>", "")
    (bill,) = scrape(monkeypatch, html)
    assert bill.sponsorships == []


def test_surname_starting_with_by_is_not_truncated(monkeypatch):
    html = REAL_114S1_HEADER.replace("by *Lamberth", "by *Byrd")
    (bill,) = scrape(monkeypatch, html)
    assert [s["name"] for s in bill.sponsorships] == ["Byrd"]
