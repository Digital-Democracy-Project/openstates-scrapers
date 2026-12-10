"""OPEN-1488: the California scraper must not register the bill's status page as a "version".

tests/fixtures/ca_open1488/trial2_bills.json is real California data from the 12-01 trial-2 sample (four 2025-2026 Senate
bills: identifier, title, each text version's id/date/action and the version PDF url the old code produced). The old code
also added the status page (billNavClient.xhtml) as a text/html version whose note was the bare bill id; that is not bill
text, has no stage, and leginfo answers 403 to the archive. The status page stays as the bill's source.
"""
import datetime
import json
import os
import sys
from types import SimpleNamespace as NS

import pytest
from lxml import etree

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ca.bills import CABillScraper  # noqa: E402

HERE = os.path.dirname(__file__)
with open(os.path.join(HERE, "fixtures", "ca_open1488", "trial2_bills.json")) as fh:
    BILLS = json.load(fh)


DIGEST_XML = (
    '<caml:Bill xmlns:caml="http://lc.ca.gov/legalservices/schemas/caml.1#" '
    'xmlns:xhtml="http://www.w3.org/1999/xhtml"><caml:DigestText>'
    "<xhtml:p>Existing law provides.</xhtml:p></caml:DigestText></caml:Bill>"
)


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows

    def filter_by(self, **kw):
        return self

    def __iter__(self):
        return iter(self.rows)


class FakeSession:
    def __init__(self, rows):
        self.rows = rows

    def query(self, model):
        return FakeQuery(self.rows)

    def expire_all(self):
        pass


def make_db_bill(row):
    session = row["session"]
    versions = []
    for v in row["versions"]:
        versions.append(
            NS(
                bill_xml="<x/>",
                bill_id=session + "0" + row["identifier"],
                bill_version_id=v["version_id"],
                bill_version_action_date=datetime.datetime.strptime(
                    v["date"], "%Y-%m-%d"
                ),
                bill_version_action=v["action"],
                title=row["impact_clause"],
                short_title=row["title"],
                appropriation="No",
                fiscal_committee="No",
                local_program="No",
                urgency="No",
                taxlevy="No",
                subject="",
                authors=[],
                xml=etree.fromstring(DIGEST_XML),
            )
        )
    return NS(
        bill_id=session + "0" + row["identifier"],
        short_bill_id=row["identifier"],
        session_num="0",
        measure_type="SB",
        versions=versions,
        actions=[],
        votes=[],
        analyses=[],
    )


def scrape_one(row):
    scraper = CABillScraper.__new__(CABillScraper)
    scraper.session = FakeSession([make_db_bill(row)])
    scraper.logger = NS(warning=lambda *a, **k: None)
    scraper.warning = lambda *a, **k: None
    # Only the Bill objects matter here (vote events would come from bill.votes, which is empty).
    out = list(scraper.scrape_bill_type("upper", row["session"], "bill", "SB"))
    bills = [o for o in out if o.__class__.__name__ == "Bill"]
    assert len(bills) == 1
    return bills[0].as_dict()


@pytest.mark.parametrize("row", BILLS, ids=[r["identifier"] for r in BILLS])
def test_no_status_page_version_but_real_text_versions_kept(row):
    bill = scrape_one(row)
    urls = [link["url"] for v in bill["versions"] for link in v["links"]]
    assert not [u for u in urls if "billNavClient" in u]
    assert not [v for v in bill["versions"] if v["note"] == row["identifier"]]
    assert urls == row["expected_pdf_urls"]
    assert len(urls) >= 1


@pytest.mark.parametrize("row", BILLS, ids=[r["identifier"] for r in BILLS])
def test_status_page_stays_as_the_bill_source(row):
    bill = scrape_one(row)
    assert [s["url"] for s in bill["sources"]] == [
        "http://leginfo.legislature.ca.gov/faces/billNavClient.xhtml?bill_id="
        + row["session"]
        + "0"
        + row["identifier"]
    ]
