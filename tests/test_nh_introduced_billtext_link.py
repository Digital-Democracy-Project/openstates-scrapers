"""OPEN-1774: New Hampshire's Introduced version also links the billText.aspx address that serves the PDF.

The main path (bill page -> version dropdown) linked every version to gc.nh.gov/bill_Status/pdf.aspx?id=..&q=billVersion,
which answers an empty 577-byte page (Website Upgrades' public-site probe, 12-20: HB 1050, HB 1000, HB 1542), so the
"Latest version" pill (first application/pdf link of the latest version) opened an empty page. The docket page's
billText.aspx?sy=&v=HI|SI&id=<LSR><year>&txtFormat=pdf serves the document.

Real values only: the option ids and names are the replica's stored rows for HB 1542 (version ids 23894, 26935, 30159,
32253); the docket pages in fixtures/nh_open1734 give the billText shape (HB 54 lsr 0010 -> id 102026). No saved
billinfo.aspx page with the dropdown exists, so the dropdown markup is the page's own select name around those options.
"""
import os
import sys

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nh import NewHampshire  # noqa: E402
from nh.bills import NHBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

DOCKET_BASE = "https://gc.nh.gov/bill_status/legacy/bs2016/billText.aspx"
DROPDOWN = """<html><body><select name="ctl00$pageBody$ddlBillVersions">
<option value="Select version...">Select version...</option>
<option value="23894">Introduced</option>
<option value="26935">As Amended by the House</option>
<option value="30159">As Amended by the House (2nd)</option>
<option value="32253">As Amended by the Senate</option>
</select></body></html>"""


def scraper(versions_by_lsr):
    s = NHBillScraper(NewHampshire(), "/tmp/")
    s.versions_by_lsr = versions_by_lsr
    return s


def bill(chamber="lower", identifier="HB 1542"):
    return Bill(
        identifier=identifier, legislative_session="2026", title="t", chamber=chamber
    )


def links(b):
    return [
        (v["note"], lk["url"], lk["media_type"])
        for v in b.versions
        for lk in v["links"]
    ]


def run(s, b, lsr="2766", session="2026"):
    page = lxml.html.fromstring(DROPDOWN)
    s.scrape_versions_from_web_2026(
        b, page, s.billtext_introduced_pdf_url(b, lsr, session)
    )
    return links(b)


def test_the_introduced_version_gets_the_billtext_pdf_first_and_keeps_its_pdf_aspx_link():
    out = run(scraper({"2766": "27662026"}), bill())
    intro = [lk for lk in out if lk[0] == "Introduced"]
    assert intro == [
        (
            "Introduced",
            f"{DOCKET_BASE}?sy=2026&v=HI&id=27662026&txtFormat=pdf",
            "application/pdf",
        ),
        (
            "Introduced",
            "https://gc.nh.gov/bill_Status/pdf.aspx?id=23894&q=billVersion",
            "application/pdf",
        ),
    ]


def test_the_senate_gets_SI_and_a_later_version_is_left_with_its_pdf_aspx_link_only():
    out = run(scraper({"1122": "11222026"}), bill("upper", "SB 134"), lsr="1122")
    assert out[0][1] == f"{DOCKET_BASE}?sy=2026&v=SI&id=11222026&txtFormat=pdf"
    later = [lk for lk in out if lk[0] != "Introduced"]
    assert len(later) == 3 and all("pdf.aspx" in lk[1] for lk in later)


def test_every_version_keeps_its_pdf_aspx_link_so_no_stored_document_is_orphaned():
    out = run(scraper({"2766": "27662026"}), bill())
    ids = sorted(
        lk[1].split("id=")[1].split("&")[0] for lk in out if "pdf.aspx" in lk[1]
    )
    assert ids == ["23894", "26935", "30159", "32253"]
    assert len({lk[1] for lk in out}) == len(out)


def test_a_bulk_id_that_is_not_the_lsr_plus_year_adds_nothing():
    # the ten 2027 docket links whose id is not LSR+year: the shape is unverified, so no billText link
    out = run(
        scraper({"0339": "359"}), bill("upper", "SR 5"), lsr="0339", session="2027"
    )
    assert not any("billText" in lk[1] for lk in out)
    assert len(out) == 4


def test_a_bill_missing_from_the_bulk_data_adds_nothing():
    out = run(scraper({}), bill())
    assert not any("billText" in lk[1] for lk in out) and len(out) == 4


def test_the_id_matches_the_docket_pages_own_links():
    # real docket pages: HB 54 lsr 0010 and HB 561 lsr 0001 carry billText ids built the same way
    for fx, lsr, want in (
        ("live_HB54_lsr0010.html", "0010", "102026"),
        ("live_HB561_lsr0001.html", "0001", "12026"),
    ):
        html = open(
            os.path.join(os.path.dirname(__file__), "fixtures", "nh_open1734", fx),
            encoding="utf-8",
        ).read()
        assert f"v=HI&amp;id={want}&amp;txtFormat=html" in html
        s = scraper({lsr: want})
        b = bill()
        assert (
            s.billtext_introduced_pdf_url(b, lsr, "2026")
            == f"{DOCKET_BASE}?sy=2026&v=HI&id={want}&txtFormat=pdf"
        )


def test_only_the_option_named_introduced_gets_it_whatever_the_dropdown_order():
    s = scraper({"2766": "27662026"})
    b = bill()
    page = lxml.html.fromstring(
        DROPDOWN.replace(
            '<option value="23894">Introduced</option>\n<option value="26935">As Amended by the House</option>',
            '<option value="26935">As Amended by the House</option>\n<option value="23894">Introduced</option>',
        )
    )
    s.scrape_versions_from_web_2026(
        b, page, s.billtext_introduced_pdf_url(b, "2766", "2026")
    )
    by_note = {}
    for note, url, _ in links(b):
        by_note.setdefault(note, []).append(url)
    assert [u for u in by_note["Introduced"] if "billText" in u] == [
        f"{DOCKET_BASE}?sy=2026&v=HI&id=27662026&txtFormat=pdf"
    ]
    assert not any(
        "billText" in u for n, us in by_note.items() if n != "Introduced" for u in us
    )


def test_a_bill_whose_chamber_cannot_be_read_adds_nothing():
    b = bill()
    b.from_organization = ""
    assert (
        scraper({"2766": "27662026"}).billtext_introduced_pdf_url(b, "2766", "2026")
        is None
    )
