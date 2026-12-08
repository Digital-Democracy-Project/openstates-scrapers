"""
OPEN-1353: the Senate's roll call for "Senate concurred in House amendments and passed bill (Roll No. N)" and
"Adopted by Senate (Roll No. N)" is linked from the action row exactly like "Passed Senate", but only that one
was read, so 74 such votes had no vote event.
Pages: real wvlegislature.gov bill pages saved 2026-12-07 (SB 947, 2026: Passed Senate roll 278, concurrence roll 651;
SJR 9, 2026: Adopted by Senate roll 310, then roll 638 after the House amended it) and the `pdftotext -layout`
text of the roll calls 03-14-0651 and 03-14-0638. No request is made.
Run directly: `python3 -m pytest scrapers/wv/tests/test_senate_concurrence_votes.py`
"""
import tempfile
from pathlib import Path
from types import SimpleNamespace

import scrapelib

from openstates.scrape import VoteEvent

from .. import bills as wv_bills
from ..bills import WVBillScraper

DATA = Path(__file__).parent / "testdata"
VOTE_TEXT = {
    "03-14-0651.pdf": "senate_vote_2026_03-14-0651.txt",
    "03-14-0638.pdf": "senate_vote_2026_03-14-0638.txt",
}


def _votes(page, bill_id, vote_text=VOTE_TEXT):
    scraper = WVBillScraper(
        {"name": "West Virginia"}, tempfile.mkdtemp(), strict_validation=False
    )
    scraper.get = lambda url, **kw: SimpleNamespace(text=(DATA / page).read_text())
    scraper.senate_president = None  # set by scrape(); the roll lists "MR PRESIDENT"
    scraper.scrape_versions = lambda *a, **kw: iter(())
    scraper.scrape_amendments = lambda *a, **kw: None

    fetched = []

    def urlretrieve(url, **kw):
        fetched.append(url)
        if "votes/senate" not in url or url.rsplit("/", 1)[1] not in vote_text:
            raise scrapelib.HTTPError(
                SimpleNamespace(status_code=404, url=url, text="")
            )
        return tempfile.mkstemp()[1], None

    scraper.urlretrieve = urlretrieve
    real_convert = wv_bills.convert_pdf
    wv_bills.convert_pdf = lambda filename, kind: (
        DATA / vote_text[fetched[-1].rsplit("/", 1)[1]]
    ).read_bytes()
    try:
        out = list(
            scraper.scrape_bill(
                "2026", "upper", bill_id, "title", "https://example.invalid/b"
            )
        )
    finally:
        wv_bills.convert_pdf = real_convert
    return [o for o in out if isinstance(o, VoteEvent)]


def _counts(vote):
    return {c["option"]: c["value"] for c in vote.counts}


def test_senate_concurrence_is_a_passage_vote():
    (vote,) = _votes("bill_2026_SB947_senate_concurrence.html", "SB 947")
    assert vote.motion_text == "Concurrence in House amendments"
    assert vote.motion_classification == ["passage"]
    assert vote.start_date == "2026-03-14"
    assert vote.result == "pass"
    assert _counts(vote) == {"yes": 33, "no": 0, "absent": 1}
    assert len(vote.votes) == 34
    assert vote.sources[0]["url"].endswith("/votes/senate/03-14-0651.pdf")


def test_senate_adoption_is_read_and_labelled():
    # SJR 9 has two Senate adoptions; the saved text exists for roll 638 only, roll 310's PDF is "missing"
    (vote,) = _votes("bill_2026_SJR9_senate_adoption.html", "SJR 9")
    assert vote.motion_text == "Adoption"
    assert vote.motion_classification == ["passage"]
    assert vote.start_date == "2026-03-14"
    assert _counts(vote) == {"yes": 34, "no": 0, "absent": 0}


def test_passed_senate_vote_is_still_passage():
    # "Passed Senate" keeps the motion "Passage" (the default); the 431 existing events stay labelled passage
    assert wv_bills.vote_classification("Passage") == ["passage"]
    assert wv_bills.vote_classification("Concurrence in House amendments") == [
        "passage"
    ]
    assert wv_bills.vote_classification("Adoption") == ["passage"]
    # and a Senate text no rule names stays unlabelled
    assert wv_bills.vote_classification("Senate amended House amendment") == []
