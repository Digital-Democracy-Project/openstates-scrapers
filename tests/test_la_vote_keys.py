"""OPEN-966: every Louisiana vote event carries a dedupe_key, the vote document's own address.

Louisiana gives each roll call its own document (ViewDocument.aspx?d=<id>), linked from the bill's
"Votes" list. The id is one counter for the whole site, so the address is unique across sessions,
chambers and bills. Without a key the importer matches a vote on motion text + date + chamber.

Fixtures (la_open583/), real and unchanged: the Votes lists of four 2026 Regular Session bills as
legis.la.gov served them on 2026-11-17 (15 votes in all). The PDF reader is replaced by a fixed
body, as in test_la_vote_types.py; no request leaves the test.
"""
import os
import sys
from unittest import mock

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from la.bills import LABillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "la_open583")
BILLS = ["HB313", "SB149", "HB675", "HCR108"]
PDF_BODY = lxml.html.fromstring(
    "<html><body>Date: 5/29/2026\nYEAS\nSmith\nJones\nNAYS\nDoe\nTotal\n</body></html>"
)


def votes_of(bill_key):
    with open(os.path.join(FIXTURES, bill_key + "_votes.html"), encoding="utf-8") as f:
        text = f.read()
    scraper = LABillScraper(jurisdiction="x", datadir="/tmp")
    scraper.get = mock.Mock(return_value=mock.Mock(text=text))
    scraper.urlretrieve = mock.Mock()
    scraper.pdf_to_lxml = mock.Mock(return_value=PDF_BODY)
    bill = Bill(bill_key, "2026", "x", chamber="lower")
    url = "https://legis.la.gov/legis/BillDocs.aspx?i=1&t=votes"
    return list(scraper.scrape_votes(bill, url))


def test_every_vote_has_a_key_that_is_its_document_address():
    for bill_key in BILLS:
        for vote in votes_of(bill_key):
            assert vote.dedupe_key
            assert vote.dedupe_key == vote.sources[0]["url"]
            assert vote.dedupe_key.startswith(
                "https://legis.la.gov/legis/ViewDocument.aspx?d="
            )


def test_no_key_repeats_across_the_fixtures():
    keys = [v.dedupe_key for b in BILLS for v in votes_of(b)]
    assert len(keys) == 15
    assert len(set(keys)) == 15


def test_same_day_same_chamber_votes_get_distinct_keys_and_parses_are_stable():
    # HB 675's Senate: CO-AUTHORS (#673) and FINAL PASSAGE (#672), same chamber, same PDF date
    senate = [v for v in votes_of("HB675") if v.organization.endswith('"upper"}')]
    assert len(senate) == 2
    assert senate[0].start_date == senate[1].start_date
    assert senate[0].dedupe_key != senate[1].dedupe_key
    again = [v for v in votes_of("HB675") if v.organization.endswith('"upper"}')]
    assert [v.dedupe_key for v in senate] == [v.dedupe_key for v in again]


def test_motion_text_and_rollcall_extras_are_unchanged():
    vote = next(v for v in votes_of("HB313") if "CONCUR" in v.motion_text)
    assert vote.motion_text == "CONCUR IN SENATE AMENDMENTS (#1674)"
    assert vote.extras == {"house-rollcall-num": "1674"}
