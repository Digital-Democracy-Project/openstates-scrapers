"""OPEN-1015: a Montana item with no bill number is a draft request, labelled so; numbered bills are labelled as before.

api.legmt.gov lists every bill and every legislative draft request in one search (bills/v1/bills/search): a draft that
has no bill number yet comes back with `billNumber` null and only its draft number ("LC0382"); when a legislator
introduces it and a number is assigned the same row comes back as the bill. The scraper stored each such item as a
`bill` with chamber `legislature` (2,235 of the 2,310 items of the 2027 session on the Mac replica, 2026-11-29), so
they were listed, counted and staged as bills. They are kept, but labelled `draft request` (a label api-v3 leaves out of
bill lists, counts, stages, alerts and polls), and the numbered bill that replaces one still links to it.

The numbered rows are real (tests/fixtures/mt_open694, read 2026-11-23). A draft row is constructed from a real row by
removing the bill number and billType, which is what the API gives before introduction; the scraper reads a draft's
draft number, short title and statuses only.
"""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from test_mt_action_outcomes import FIXTURES, OfflineScraper, bill_row  # noqa: E402

NUMBERED = [
    ("mt_open694", "HB228", "HB 228", "bill"),
    ("mt_open694", "SB285", "SB 285", "bill"),
    ("mt_open694", "SR33", "SR 33", "resolution"),
]


class ListScraper(OfflineScraper):
    """OfflineScraper that serves one search page and does no other request."""

    new_api_session_identifier = 3
    session_year = 2027
    legislators = []

    def __init__(self, rows):
        super().__init__()
        self.rows = rows
        self.standing_committees = []

    def post(self, url, params=None, json=None, **kwargs):
        rows = self.rows

        class Response:
            def json(_):
                return {"content": rows, "totalPages": 1}

        return Response()

    def scrape_versions(self, *args, **kwargs):
        pass

    def scrape_fiscal_note(self, *args, **kwargs):
        pass

    def scrape_lc_versions(self, *args, **kwargs):
        pass

    def scrape_votes(self, *args, **kwargs):
        return iter(())

    def scrape_committee_votes(self, *args, **kwargs):
        return iter(())


def draft_row(folder="mt_open694", bill="HB228", draft_number="LC0382"):
    row = copy.deepcopy(bill_row(folder, bill))
    row["billNumber"] = None
    row["billType"] = None
    row["draft"]["draftNumber"] = draft_number
    return row


def scrape(rows):
    return [
        b for b in ListScraper(rows).scrape_list_page("2027", 0) if isinstance(b, Bill)
    ]


@pytest.mark.parametrize("folder,name,identifier,label", NUMBERED)
def test_a_numbered_bill_is_labelled_as_before(folder, name, identifier, label):
    (bill,) = scrape([bill_row(folder, name)])

    assert bill.identifier == identifier
    assert bill.classification == [label]


def test_a_draft_request_is_kept_and_labelled_as_what_it_is():
    (bill,) = scrape([draft_row()])

    assert bill.identifier == "LC 382"  # the scrape object spaces it, as stored
    assert bill.classification == ["draft request"]
    # kept as it was scraped: its chamber, its title and its drafting statuses are unchanged
    assert json.loads(bill.from_organization[1:]) == {"classification": "legislature"}
    assert bill.title == draft_row()["draft"]["shortTitle"]
    assert bill.actions


def test_a_numbered_bill_still_links_to_its_draft():
    (bill,) = scrape([bill_row("mt_open694", "HB228")])

    related = [(r["identifier"], r["relation_type"]) for r in bill.related_bills]
    # the link carries the draft number exactly as the API gives it
    assert related == [
        (bill_row("mt_open694", "HB228")["draft"]["draftNumber"], "replaces")
    ]


def test_a_page_with_both_labels_each_item_by_whether_it_has_a_number():
    rows = [
        bill_row("mt_open694", "HB228"),
        draft_row(draft_number="LC0001"),
        bill_row("mt_open694", "SB285"),
    ]

    labels = [(b.identifier, b.classification) for b in scrape(rows)]

    assert labels == [
        ("HB 228", ["bill"]),
        ("LC 1", ["draft request"]),
        ("SB 285", ["bill"]),
    ]


def test_a_draft_that_got_a_number_is_a_numbered_bill_not_a_draft():
    # the same row before and after the number is assigned: one is a draft request, the other a bill
    before = draft_row()
    after = copy.deepcopy(before)
    after["billNumber"] = 41
    after["billType"] = bill_row("mt_open694", "HB228")["billType"]

    (draft,), (bill,) = scrape([before]), scrape([after])

    assert (draft.identifier, draft.classification) == ("LC 382", ["draft request"])
    assert (bill.identifier, bill.classification) == ("HB 41", ["bill"])
    # the draft the bill replaces is the draft record, named by the number the API gives
    assert bill.related_bills[0]["identifier"] == "LC0382"
