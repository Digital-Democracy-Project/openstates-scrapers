"""OPEN-984: Kansas votes must point at their bill under the bill's own chamber.

The pages under tests/fixtures/ks_open984/ are real kslegislature.gov replies saved on
2026-11-29 (list page 1 of the 2025-2026 vote listing, the House roll call on SB 430 and the
Senate roll call on HB 2535). No test makes a live call.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ks import Kansas  # noqa: E402
from ks.votes import KSVoteScraper  # noqa: E402
from openstates.scrape.vote_event import _make_pseudo_id  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "ks_open984")
SESSION = "2025-2026"


def load(name):
    with open(os.path.join(FIXTURES, name)) as f:
        return f.read()


class FakeResponse:
    def __init__(self, text):
        self.text = text


def make_scraper(pages):
    scraper = KSVoteScraper(Kansas(), "/tmp/")
    scraper.get = lambda url, **kw: FakeResponse(pages[url])
    return scraper


def bill_ref(identifier, chamber):
    return _make_pseudo_id(
        identifier=identifier,
        from_organization__classification=chamber,
        legislative_session__identifier=SESSION,
    )


@pytest.mark.parametrize(
    "fixture, bill, vote_chamber, bill_chamber",
    [
        ("vote_00.html", "SB 430", "lower", "upper"),
        ("vote_04.html", "HB 2535", "upper", "lower"),
    ],
)
def test_vote_points_at_bill_under_its_own_chamber(
    fixture, bill, vote_chamber, bill_chamber
):
    scraper = make_scraper({"u": load(fixture)})
    (vote,) = list(scraper.parse_vote(bill, "u", SESSION))
    # The chamber that voted is not the bill's chamber: the bill is found by its own.
    assert vote.organization == _make_pseudo_id(classification=vote_chamber)
    assert vote.bill == bill_ref(bill, bill_chamber)
    assert vote.bill != bill_ref(bill, "legislature")


@pytest.mark.parametrize(
    "bill, chamber",
    [
        ("SCR 1616", "upper"),
        ("HCR 5008", "lower"),
        ("SB 82", "upper"),
        ("HB 2029", "lower"),
    ],
)
def test_chamber_comes_from_bill_prefix_not_a_list(bill, chamber):
    scraper = make_scraper({"u": load("vote_00.html")})
    (vote,) = list(scraper.parse_vote(bill, "u", SESSION))
    assert vote.bill == bill_ref(bill, chamber)


def test_full_scrape_attaches_every_listed_vote():
    list_html = load("list_page1.html")
    base = KSVoteScraper.BASE_URL
    list_url = f"{base}/b2025_26/votes/fragment/?page=1&per_page=20"
    pages = {list_url: list_html}
    scraper = make_scraper(pages)
    # Every vote link on the real list page opens the saved real vote page.
    scraper.get = lambda url, **kw: FakeResponse(
        list_html if url == list_url else load("vote_00.html")
    )
    votes = list(scraper.scrape(SESSION))
    assert len(votes) == 20
    for v in votes:
        expected = "upper" if v.bill_identifier.startswith("S") else "lower"
        assert v.bill == bill_ref(v.bill_identifier, expected)
