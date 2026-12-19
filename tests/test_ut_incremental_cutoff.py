"""OPEN-1763: the incremental `start=` cutoff must look at a Utah bill's NEWEST action.

le.utah.gov lists actionHistoryList oldest first. HB 55 (2027 general session) is the real shape: staff
assignments on 2026-05-12 and 2026-10-20, then the numbering actions on 2026-12-08. Reading element [0]
(2026-05-12) skipped every such bill on every incremental run: 22 of the site's 220 bills were never stored.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from openstates.scrape.base import Scraper  # noqa: E402,F401
from ut import Utah  # noqa: E402
from ut.bills import UTBillScraper, drain  # noqa: E402

# actionDate values of the 2027 HB 55 JSON, as le.utah.gov returned them on 2026-12-19
HB55_DATES = [
    "2026-05-12 13:21:13.943",
    "2026-05-12 13:21:13.943",
    "2026-10-20 13:08:09.713",
    "2026-12-08 11:33:26.950",
    "2026-12-08 11:33:26.950",
    "2026-12-08 11:33:29.252",
]


class _Response:
    def __init__(self, content):
        self.content = content


def skipped(dates, start):
    scraper = UTBillScraper(Utah(), "/tmp/")
    scraper._start = start
    body = json.dumps(
        {
            "actionHistoryList": [
                {
                    "actionDate": d,
                    "description": "x",
                    "owner": "Legislative Research and General Counsel",
                }
                for d in dates
            ]
        }
    ).encode()
    scraper.get = lambda url, verify=None: _Response(body)
    bill = Bill("HB 55", legislative_session="2027", chamber="lower", title="t")
    _, skip = drain(
        scraper.scrape_bill_details_from_api(
            bill, "https://le.utah.gov/~2027/bills/static/HB0055.html", "2027GS"
        )
    )
    return skip


def test_a_bill_with_a_new_action_is_not_skipped_though_its_first_action_is_old():
    assert not skipped(HB55_DATES, "2026-12-07T12:00:00")


def test_a_bill_whose_newest_action_is_before_the_cutoff_is_still_skipped():
    assert skipped(HB55_DATES, "2026-12-09T12:00:00")


def test_the_order_of_the_list_does_not_matter():
    assert not skipped(list(reversed(HB55_DATES)), "2026-12-07T12:00:00")
