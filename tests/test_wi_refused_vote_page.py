"""OPEN-1189: a Wisconsin vote page the site refuses (429 after scrapelib's retries) is not stored as a roll call
with no voters. The v115 Fargate probe (prod note 10939bf) saw 429 on /document/votes/2025/av0301, av0302, sv0261;
the scraper logged "No House/Senate Votes found" and went on. A 404 (a page the site does not have) keeps that."""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402
import scrapelib  # noqa: E402
from openstates.scrape import VoteEvent  # noqa: E402
from wi.bills import WIBillScraper  # noqa: E402


def refusal(status):
    return scrapelib.HTTPError(
        types.SimpleNamespace(status_code=status, url="u", text="")
    )


def scraper(status):
    s = WIBillScraper.__new__(WIBillScraper)
    s.warnings = []
    s.warning = s.warnings.append

    def get(url, **kwargs):
        raise refusal(status)

    s.get = get
    return s


def vote():
    return VoteEvent(
        chamber="lower",
        start_date="2025-01-01",
        motion_text="m",
        result="pass",
        classification="passage",
        legislative_session="2025",
        bill="AB 1",
    )


URLS = {
    "add_house_votes": "https://docs.legis.wisconsin.gov/document/votes/2025/av0301",
    "add_senate_votes": "https://docs.legis.wisconsin.gov/document/votes/2025/sv0261",
}


@pytest.mark.parametrize("method", ["add_house_votes", "add_senate_votes"])
@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_refused_vote_page_is_raised_not_stored_without_names(method, status):
    s = scraper(status)
    with pytest.raises(ValueError, match="refused") as err:
        getattr(s, method)(vote(), URLS[method])
    assert URLS[method] in str(err.value) and str(status) in str(err.value)
    assert s.warnings == []


@pytest.mark.parametrize("method", ["add_house_votes", "add_senate_votes"])
def test_a_missing_vote_page_keeps_the_warning(method):
    s = scraper(404)
    v = vote()
    getattr(s, method)(v, URLS[method])
    assert len(s.warnings) == 1 and URLS[method] in s.warnings[0]
    assert v.votes == []


def test_an_error_without_a_response_is_raised():
    s = WIBillScraper.__new__(WIBillScraper)
    s.warning = lambda *a: None

    def get(url, **kwargs):
        raise scrapelib.HTTPError(
            types.SimpleNamespace(status_code=None, url="u", text="")
        )

    s.get = get
    with pytest.raises(ValueError):
        s.add_house_votes(vote(), URLS["add_house_votes"])
