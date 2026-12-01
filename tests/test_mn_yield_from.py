"""OPEN-1038: Minnesota's bill scraper yields the objects themselves, not one generator per bill.

get_bill_info() is a generator (it yields a bill's votes, then the bill). scrape() used `yield self.get_bill_info(...)`, so it
handed out a generator object per bill. openstates-core's do_scrape() unpacks nested iterables, so a real scrape was fine, but
the onboarding probe's sample limiter (verify-jurisdiction cap_scrape_output) only releases a group when it sees a bill: it
counted generators, hit its 200-object cap, wrote nothing and Minnesota's probe read "0 bills" on every run (v106, v112).
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mn.bills import MNBillScraper  # noqa: E402
from openstates.scrape import Bill, VoteEvent  # noqa: E402


class _Obj:
    def __init__(self, _type):
        self._type = _type


def _scraper():
    scraper = MNBillScraper.__new__(MNBillScraper)
    rows = [{"bill_url": f"u{i}", "version_url": f"v{i}"} for i in range(3)]

    def bill_info(chamber, session, bill_url, version_url):
        yield _Obj("vote_event")
        yield _Obj("bill")

    scraper.get_full_bill_list = mock.Mock(return_value=rows)
    scraper.get_bill_topics = mock.Mock()
    scraper.get_bill_info = bill_info
    return scraper


def test_scrape_yields_objects_not_generators():
    out = list(_scraper().scrape(session="2025-2026", chamber="upper"))
    assert [o._type for o in out] == ["vote_event", "bill"] * 3


def test_testing_branch_yields_objects_not_generators():
    scraper = _scraper()
    scraper.testing = True
    scraper.debug = mock.Mock()
    scraper.testing_bills = ["SR83"]
    out = list(scraper.scrape(session="2025-2026", chamber="upper"))
    assert [o._type for o in out] == ["vote_event", "bill"]
