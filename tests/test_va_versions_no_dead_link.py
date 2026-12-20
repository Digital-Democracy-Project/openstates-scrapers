"""OPEN-1773: a Virginia version row with only inline DraftText (no PDF/HTML file) must
not get a link to the old site's bill full-text page; that page says the document does
not exist, so the archive stored a blank error document (74 in 2027)."""
import json
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from va import Virginia  # noqa: E402
from va.bills import VaBillScraper  # noqa: E402


def _run(rows):
    from openstates.scrape import Bill

    scraper = VaBillScraper(Virginia(), "/tmp/")
    scraper.session_code = "271"
    scraper.base_url = "https://example.invalid"
    scraper.headers = {}
    scraper.ref_num_map = {}
    bill = Bill("HB127", "2027", "t", chamber="lower", classification="bill")
    resp = mock.Mock(text=json.dumps({"TextsList": rows}))
    resp.json.return_value = {"TextsList": rows}
    with mock.patch.object(scraper, "get", return_value=resp):
        scraper.add_versions(bill, "1")
    return [(v["note"], [lk["url"] for lk in v["links"]]) for v in bill.versions]


def _row(desc, pdf=None, html=None, draft="text"):
    return {
        "Description": desc,
        "PDFFile": [{"FileURL": u} for u in pdf or []],
        "HTMLFile": [{"FileURL": u} for u in html or []],
        "DraftText": draft,
        "ImpactFile": None,
    }


def test_draft_text_only_amendment_gets_no_legacy_link():
    got = _run([_row("Appropriations Amendment")])
    assert got == []


def test_rows_with_files_still_get_their_links():
    got = _run(
        [
            _row(
                "Engrossed",
                pdf=["https://lis.blob.core.windows.net/files/1.PDF"],
                html=["https://lis.blob.core.windows.net/files/1.HTML"],
            ),
            _row("Appropriations Amendment"),
        ]
    )
    assert got == [
        (
            "Engrossed",
            [
                "https://lis.blob.core.windows.net/files/1.PDF",
                "https://lis.blob.core.windows.net/files/1.HTML",
            ],
        )
    ]
