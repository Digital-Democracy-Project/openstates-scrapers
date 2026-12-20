"""OPEN-1774 (widening #703): a bill whose latest version is not "Introduced" also links the billText.aspx PDF.

Ramon's answer 2026-12-20: "Yes, with last docket code for the 140". For such a bill the scraper reads the bill's
docket page (the page scrape_versions_from_docket already reads), takes the LAST stage code of its billText links
(HI, HA, HP, SP, SA...) and adds `billText.aspx?sy=&v=<code>&id=<LSR><year>&txtFormat=pdf` FIRST for the latest
version, with the pdf.aspx link kept beside it (the "Latest version" pill reads the first PDF link of the last version).

Real pages: the five docket pages in fixtures/nh_open1774 (HB 1000, HB 1003, HB 1010, HB 1013, HB 111, saved
2026-12-20). The dropdown option NAMES are the replica's real stored notes for the bill's kind; the option ids are
placeholders (no saved billinfo.aspx page with the dropdown exists).
"""
import os
import sys

import lxml.html
import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nh import NewHampshire  # noqa: E402
from nh.bills import NHBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

FX = os.path.join(os.path.dirname(__file__), "fixtures", "nh_open1774")
BASE = "https://gc.nh.gov/bill_status/legacy/bs2016/billText.aspx"


class Resp:
    def __init__(self, content):
        self.content = content


def dropdown(names):
    opts = "".join(
        f'<option value="{100 + i}">{n}</option>' for i, n in enumerate(names)
    )
    return lxml.html.fromstring(
        '<html><body><select name="ctl00$pageBody$ddlBillVersions">'
        f'<option value="Select version...">Select version...</option>{opts}</select></body></html>'
    )


def scraper(fixture=None, error=None, content=None):
    s = NHBillScraper(NewHampshire(), "/tmp/")
    s.versions_by_lsr = {}
    s.calls = []

    def get(url, **kw):
        s.calls.append(url)
        if error:
            raise error
        if content is not None:
            return Resp(content)
        return Resp(open(os.path.join(FX, fixture), "rb").read())

    s.get = get
    return s


def bill(identifier="HB 1000"):
    return Bill(
        identifier=identifier, legislative_session="2026", title="t", chamber="lower"
    )


def build(s, b, names, lsr, session="2026"):
    page = dropdown(names)
    latest = s.latest_billtext_pdf_url(b, lsr, session, page)
    s.scrape_versions_from_web_2026(b, page, None, latest)
    return {v["note"]: [lk["url"] for lk in v["links"]] for v in b.versions}, latest


AMENDED = ["Introduced", "As Amended by the House", "As Amended by the Senate"]
CASES = [
    ("docket_HB1000_lsr2910.html", "HB 1000", "2910", "SP", "29102026", AMENDED),
    ("docket_HB1010_lsr2305.html", "HB 1010", "2305", "SA", "23052026", AMENDED),
    ("docket_HB1013_lsr2323.html", "HB 1013", "2323", "SA", "23232026", AMENDED),
    ("docket_HB111_lsr0070.html", "HB 111", "0070", "HA", "702026", AMENDED[:2]),
    (
        "docket_HB1003_lsr2285.html",
        "HB 1003",
        "2285",
        "SP",
        "22852026",
        ["Introduced", "Version adopted by both bodies", "CHAPTERED FINAL VERSION"],
    ),
]


@pytest.mark.parametrize("fx,ident,lsr,code,fid,names", CASES)
def test_the_latest_version_gets_its_last_docket_code_first_and_keeps_pdf_aspx(
    fx, ident, lsr, code, fid, names
):
    s = scraper(fx)
    out, latest = build(s, bill(ident), names, lsr)
    want = f"{BASE}?sy=2026&v={code}&id={fid}&txtFormat=pdf"
    assert latest == want
    assert out[names[-1]] == [
        want,
        f"https://gc.nh.gov/bill_Status/pdf.aspx?id={100 + len(names) - 1}&q=billVersion",
    ]
    # nothing else changes: every earlier version has only its pdf.aspx link
    for i, n in enumerate(names[:-1]):
        assert out[n] == [
            f"https://gc.nh.gov/bill_Status/pdf.aspx?id={100 + i}&q=billVersion"
        ]
    assert len(s.calls) == 1 and "bill_docket.aspx?lsr=" + lsr in s.calls[0]


def test_a_bill_whose_latest_version_is_introduced_is_not_touched_and_not_fetched():
    s = scraper("docket_HB1000_lsr2910.html")
    out, latest = build(s, bill(), ["Introduced"], "2910")
    assert latest is None and s.calls == []
    assert out == {
        "Introduced": ["https://gc.nh.gov/bill_Status/pdf.aspx?id=100&q=billVersion"]
    }


def test_the_dropdown_with_no_real_version_fetches_nothing():
    s = scraper("docket_HB1000_lsr2910.html")
    _, latest = build(s, bill(), [], "2910")
    assert latest is None and s.calls == []


def test_a_docket_with_no_billtext_links_changes_nothing_and_warns():
    s = scraper(
        content=b"<html><head><title>x</title></head><body><table class='docket-table'><tr><td>none</td></tr></table></body></html>"
    )
    warned = []
    s.warning = warned.append
    out, latest = build(s, bill(), AMENDED, "2910")
    assert latest is None
    assert all(len(u) == 1 and "pdf.aspx" in u[0] for u in out.values())
    assert len(warned) == 1 and "HB 1000" in warned[0]


def test_a_docket_that_only_has_the_introduced_code_adds_nothing_and_warns():
    html = (
        b"<html><head></head><body><table class='docket-table'><tr><td>"
        b'<a href="billText.aspx?sy=2026&v=HI&id=29102026&txtFormat=html">Introduced</a>'
        b"</td></tr></table></body></html>"
    )
    s = scraper(
        content=html.replace(b"<head></head>", b"<head><title>x</title></head>")
    )
    warned = []
    s.warning = warned.append
    out, latest = build(s, bill(), AMENDED, "2910")
    assert latest is None and len(warned) == 1
    assert all("billText" not in u for us in out.values() for u in us)


@pytest.mark.parametrize(
    "err", [requests.exceptions.ConnectionError("dropped"), ValueError("bad page")]
)
def test_a_docket_that_fails_to_load_is_tolerated_with_a_warning(err):
    s = scraper(error=err)
    warned = []
    s.warning = warned.append
    out, latest = build(s, bill(), AMENDED, "2910")
    assert latest is None and len(warned) == 1 and "HB 1000" in warned[0]
    assert len(out) == 3 and all(len(u) == 1 for u in out.values())


def test_the_docket_fetch_and_scrape_versions_from_docket_share_one_reader():
    # the fallback path still reads the same page the same way (no second parser)
    s = scraper("docket_HB1000_lsr2910.html")
    b = bill()
    s.scrape_versions_from_docket(b, "2910", "2026")
    notes = [v["note"] for v in b.versions]
    assert notes and any(
        "billText" in lk["url"] for v in b.versions for lk in v["links"]
    )
