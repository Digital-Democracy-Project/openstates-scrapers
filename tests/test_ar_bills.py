"""OPEN-1289: Arkansas versions had the bare bill id ("HB 1004") as their note, which
openstates-core note_stage() reads as STAGE_UNKNOWN, so every Arkansas version had no stage
(Stage 3 gate: 21/21 without one). The base version's note is now "Introduced"; amendment notes
("Amendment N") are unchanged. These tests run the real scrape_bill() and scrape_bill_page() on
the real Arkansas row and page shapes and ask openstates-core's own note_stage() for each version.
Not covered on purpose: the enacted version's "Act N" note, which note_stage() still reads as
unknown (it exists only after enactment; a separate fix, see the OPEN-1289 PR).
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ar import Arkansas  # noqa: E402
from ar.bills import ARBillScraper  # noqa: E402
from openstates.utils.version_ordering import (  # noqa: E402
    STAGE_AMENDMENT,
    STAGE_INTRODUCED,
    STAGE_UNKNOWN,
    note_stage,
)

# LegislativeMeasures.txt: chamber|type|number|title|... ; the last column is the session slug.
MEASURES = "H|B|1004|An act to test|x|2027R\nH|B|1005|Another act|x|2027R"

AMENDMENT_PAGE = """
<div>
  <div><div><h3>Amendments</h3></div></div>
  <div><div>
    <div class="row tableRow">
      <div></div>
      <div><span>Amendment Number:</span> 2</div>
      <div></div>
      <div>3/4/2027 10:15:00 AM</div>
      <div><a href="/amend/H1004-2.pdf">pdf</a></div>
    </div>
  </div></div>
</div>
"""


def make_scraper():
    scraper = ARBillScraper(Arkansas(), "/tmp/")
    scraper.slug = "2027R"
    scraper.session_name = "2027 Regular Session"
    scraper.biennium = "2027"
    scraper.votes = []
    scraper.bills = {}
    return scraper


def scrape_with(page_html):
    scraper = make_scraper()
    response = mock.Mock(text=page_html)
    with mock.patch.object(
        scraper, "get_utf_16_ftp_content", return_value=MEASURES
    ), mock.patch.object(scraper, "get", return_value=response):
        scraper.scrape_bill("lower", "2027")
    return scraper.bills


def stages(bill):
    return {v["note"]: note_stage(v["note"])[0] for v in bill.versions}


def test_base_version_is_introduced_not_the_bill_id():
    bills = scrape_with("<div></div>")
    for bill_id, bill in bills.items():
        assert [v["note"] for v in bill.versions] == ["Introduced"]
        assert note_stage(bill.versions[0]["note"])[0] == STAGE_INTRODUCED
        assert bill_id not in stages(bill)
    assert set(bills) == {"HB 1004", "HB 1005"}


def test_every_version_of_a_bill_with_an_amendment_has_a_stage():
    bill = scrape_with(AMENDMENT_PAGE)["HB 1004"]
    assert stages(bill) == {
        "Introduced": STAGE_INTRODUCED,
        "Amendment 2": STAGE_AMENDMENT,
    }
    assert STAGE_UNKNOWN not in stages(bill).values()


def test_the_old_bill_id_note_was_unknown():
    # the shape that failed the Stage 3 gate
    assert note_stage("HB 1004")[0] == STAGE_UNKNOWN
