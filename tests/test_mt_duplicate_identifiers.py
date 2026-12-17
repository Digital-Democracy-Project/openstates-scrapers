"""OPEN-670: Montana emits one item per (session, identifier), so the load cannot stop on a DuplicateItemError.

The 2026-12-17 Montana run (v218) collected fine and then failed to load: the importer found two scraped items for
`LC 970` ("Stop Expensive Orphan Well Liabilities Act", a draft request) and, since it keeps one bill per session and
identifier, stopped the whole load (one transaction, nothing written). The importer spaces and unpads the identifier
first ("LC0970" -> "LC 970") and never treats two items with different scraped_at as the same item, so even an exact
repeat raises. The scraper now skips a repeat before doing any work for it, names it in an end-of-run warning, and
says whether the repeat's row differed from the first.

The rows are constructed in the real shape (tests/fixtures/mt_open694) with the LC 970 draft number and title.
"""
import copy
import os
import sys
from collections import Counter
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from openstates.utils.transformers import fix_bill_id  # noqa: E402

from test_mt_action_outcomes import bill_row  # noqa: E402
from test_mt_draft_requests import ListScraper, draft_row  # noqa: E402

TITLE = "Stop Expensive Orphan Well Liabilities Act"


class PagedScraper(ListScraper):
    """ListScraper whose search serves one page per call, in order."""

    def __init__(self, pages):
        super().__init__([])
        self.pages = pages
        self.calls = 0

    def post(self, url, params=None, json=None, **kwargs):
        page = self.pages[int(params["offset"])]
        total = len(self.pages)

        class Response:
            def json(_):
                return {"content": page, "totalPages": total}

        return Response()

    def scrape_standing_committees(self):
        pass

    def scrape_non_standing_committees(self):
        pass

    def scrape_requesting_agencies(self):
        pass

    def scrape_legislators(self):
        pass


def lc970(draft_number="LC0970", **changes):
    row = draft_row(draft_number=draft_number)
    row["draft"]["shortTitle"] = TITLE
    row.update(changes)
    return row


def run(pages):
    scraper = PagedScraper(pages)
    scraper.jurisdiction = SimpleNamespace(
        legislative_sessions=[
            {
                "identifier": "2027",
                "_scraped_name": "3",
                "start_date": "2027-01-04",
                "extras": {"legislatureOrdinal": 70, "newAPIIdentifier": 3},
            }
        ]
    )
    bills = [b for b in scraper.scrape("2027") if isinstance(b, Bill)]
    return bills, scraper.warnings


def stored_identifiers(bills):
    """What the importer would key each item on: the identifier after fix_bill_id."""
    return Counter(fix_bill_id(b.identifier) for b in bills)


def test_the_same_draft_listed_on_two_pages_is_emitted_once():
    # a page-boundary repeat (an unstable sort lists one row at the end of page 0 and the start of page 1)
    pages = [[lc970(), draft_row(draft_number="LC0001")], [lc970()]]

    bills, _ = run(pages)

    assert stored_identifiers(bills)["LC 970"] == 1
    assert max(stored_identifiers(bills).values()) == 1
    assert len(bills) == 2
    (kept,) = [b for b in bills if fix_bill_id(b.identifier) == "LC 970"]
    assert kept.title == TITLE and kept.classification == ["draft request"]


def test_two_rows_that_the_importer_would_key_alike_are_emitted_once():
    # "LC0970", "LC970" and "LC 0970" are one identifier once stored ("LC 970")
    rows = [lc970("LC0970"), lc970("LC970"), lc970("LC 0970")]

    bills, _ = run([rows])

    assert [b.identifier for b in bills] == ["LC0970"]


def test_the_log_line_names_the_repeats_and_whether_their_rows_differed():
    same = lc970()
    other = lc970()
    other["draft"]["billStatuses"] = []  # a different row for the same draft
    rows = [
        same,
        copy.deepcopy(same),
        draft_row(draft_number="LC0005"),
        other,
        draft_row(draft_number="LC0005"),
    ]

    _, warnings = run([rows])

    (line,) = warnings
    assert line.startswith("MT: 2 duplicate bill identifiers skipped")
    assert "1 of them had a different row from the first: LC 970" in line
    assert "LC 5, LC 970" in line


def test_no_log_line_when_nothing_repeats():
    bills, warnings = run([[lc970(), draft_row(draft_number="LC0001")]])

    assert len(bills) == 2 and warnings == []


def test_numbered_bills_and_their_drafts_are_not_touched():
    # SB 263 replaces LC 970 and both are listed: different identifiers, both kept, as stored on the replica
    numbered = copy.deepcopy(bill_row("mt_open694", "HB228"))
    numbered["draft"]["draftNumber"] = "LC0970"
    rows = [numbered, lc970(), bill_row("mt_open694", "SB285")]

    bills, warnings = run([rows])

    assert [fix_bill_id(b.identifier) for b in bills] == ["HB 228", "LC 970", "SB 285"]
    assert warnings == []


def test_a_repeated_numbered_bill_is_emitted_once_with_its_votes():
    votes = []

    class Counting(PagedScraper):
        def scrape_votes(self, bill, bill_id):
            votes.append(bill.identifier)
            return iter(())

    rows = [bill_row("mt_open694", "HB228"), bill_row("mt_open694", "HB228")]
    scraper = Counting([rows])
    scraper.jurisdiction = SimpleNamespace(
        legislative_sessions=[
            {
                "identifier": "2027",
                "_scraped_name": "3",
                "start_date": "2027-01-04",
                "extras": {"legislatureOrdinal": 70, "newAPIIdentifier": 3},
            }
        ]
    )
    bills = [b for b in scraper.scrape("2027") if isinstance(b, Bill)]

    assert [b.identifier for b in bills] == ["HB 228"]
    assert votes == ["HB 228"]


def test_each_scrape_starts_with_a_clean_slate():
    scraper_pages = [[lc970()]]
    first, _ = run(scraper_pages)
    second, _ = run(scraper_pages)

    assert len(first) == len(second) == 1
