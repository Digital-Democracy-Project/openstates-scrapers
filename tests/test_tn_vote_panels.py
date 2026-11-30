"""OPEN-1115: a Tennessee bill page with no pnlHouseVotes (or no
pnlSenateVotes) panel raised IndexError in TNBillScraper.scrape_vote_events
and ended the whole run. Now each missing panel is a warning, that chamber
records no votes, and the bill is still yielded (follow-up to OPEN-1036).

Same synthetic page style as test_tn_bill_page.py: a minimal page built from
the selectors scrape_bill reads.
"""
import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from tn.bills import TNBillScraper  # noqa: E402

SEP = "\xa0" * 10
ACTIONS = (
    '<table class="action-table"><tr><td>HB6001 Date</td><td>x</td></tr>'
    '<tr class="house"><td>Introduced.</td><td>01/05/2026</td></tr></table>'
)


def panel(element_id, text):
    return f'<div id="{element_id}">{text}</div>'


def roll_call(who):
    return (
        f"HB6001 by Smith - Passed on Third Consideration 01/10/2026{SEP}"
        f"Ayes...1{SEP}Noes...0{SEP}Senators voting aye were: {who} -"
    )


HOUSE = panel("pnlHouseVotes", roll_call("Jones"))
SENATE = panel("pnlSenateVotes", roll_call("Brown"))


def page_html(panels):
    return f"""<html><body>
<div id="udpBillInfo"><h2><a href="#">Bill</a>
<a href="http://example.org/HB6001.pdf">HB 6001</a>
<small>by <a href="#">*Smith</a></small></h2></div>
<div class="abstract-container">Taxes - Sets a tax.</div>
{ACTIONS}
{panels}
</body></html>"""


class FakeResponse:
    def __init__(self, text):
        self.text = text


def scrape(monkeypatch, html):
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")
    monkeypatch.setattr(scraper, "get", lambda url: FakeResponse(html), raising=False)
    return list(scraper.scrape_bill("114S1", "https://wapp.capitol.tn.gov/b"))


def pseudo_chamber(vote):
    return json.loads(vote.organization[1:])["classification"]


def votes_by_chamber(results):
    return sorted(
        pseudo_chamber(r) for r in results if r.__class__.__name__ == "VoteEvent"
    ), [r for r in results if r.__class__.__name__ == "Bill"]


def test_page_with_both_panels_is_unchanged(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="tn-test"):
        results = scrape(monkeypatch, page_html(HOUSE + SENATE))
    chambers, bills = votes_by_chamber(results)
    assert len(bills) == 1
    assert chambers == ["lower", "upper"]
    assert "vote panel" not in caplog.text


def test_no_house_panel_warns_and_keeps_senate_votes(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="tn-test"):
        results = scrape(monkeypatch, page_html(SENATE))
    chambers, bills = votes_by_chamber(results)
    assert len(bills) == 1
    assert chambers == ["upper"]
    assert "HB 6001 detail page has no pnlHouseVotes vote panel" in caplog.text
    assert "pnlSenateVotes" not in caplog.text


def test_no_senate_panel_warns_and_keeps_house_votes(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="tn-test"):
        results = scrape(monkeypatch, page_html(HOUSE))
    chambers, bills = votes_by_chamber(results)
    assert len(bills) == 1
    assert chambers == ["lower"]
    assert "HB 6001 detail page has no pnlSenateVotes vote panel" in caplog.text
    assert "pnlHouseVotes" not in caplog.text
