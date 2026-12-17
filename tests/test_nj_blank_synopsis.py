"""OPEN-1029 (Ramon 2026-12-16: "store bills that have text"): a New Jersey bill with a blank
Synopsis but a text version is stored under a placeholder title; one with no text is still skipped.
Builds a small copy of the legislature's database zip in memory; nothing touches the network."""
import io
import os
import zipfile

import scrapelib

from nj import NewJersey
from nj.bills import NJBillScraper


def _csv(header, rows):
    return "\n".join([",".join(header)] + [",".join(r) for r in rows]) + "\n"


def _db_zip(main, docs):
    tables = {
        "MAINBILL.TXT": _csv(
            ["BillType", "BillNumber", "x", "Synopsis", "IdenticalBillNumber"], main
        ),
        "BILLSPON.TXT": _csv(["BillType", "BillNumber", "Sponsor", "Type"], []),
        "BILLWP.TXT": _csv(
            ["BillType", "BillNumber", "Document", "DocType", "Comment"], docs
        ),
        "BILLHIST.TXT": _csv(
            ["BillType", "BillNumber", "Action", "DateAction", "House", "Comment"], []
        ),
        "BILLSUBJ.TXT": _csv(["BillType", "BillNumber", "SubjectKey"], []),
        "COMMITTEE.TXT": _csv(["Code", "House", "Description"], []),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in tables.items():
            z.writestr(name, text)
    buf.seek(0)
    return zipfile.ZipFile(buf)


def _run(tmp_path, main, docs):
    scr = NJBillScraper(NewJersey(), str(tmp_path / "out"), strict_validation=False)
    os.makedirs(scr.datadir, exist_ok=True)
    scr.zipfile = _db_zip(main, docs)
    scr.initialize_committees(2026)

    def urlretrieve(url, *a, **kw):
        raise scrapelib.HTTPError(
            type("R", (), {"status_code": 404, "url": url, "text": ""})()
        )

    scr.urlretrieve = urlretrieve
    return {o.identifier: o for o in scr.scrape_bills("222", 2026) if o._type == "bill"}


MAIN = [
    ["A", "5490", "", "", ""],  # blank synopsis, has text
    ["A", "5491", "", "", ""],  # blank synopsis, no text
    ["A", "5492", "", "An act concerning roads", ""],  # synopsis, has text
]
DOCS = [
    ["A", "5490", "A5000\\A5490_I1.DOC", "I", ""],
    ["A", "5492", "A5000\\A5492_I1.DOC", "I", ""],
]


def test_blank_synopsis_with_text_is_stored_with_placeholder_and_version(tmp_path):
    bills = _run(tmp_path, MAIN, DOCS)
    bill = bills["A5490"]
    assert bill.title == "A5490 - Introduced Version (title not yet published)"
    assert [v["note"] for v in bill.versions] == ["Introduced Version"]
    assert {link["media_type"] for v in bill.versions for link in v["links"]} == {
        "text/html",
        "application/pdf",
    }


def test_blank_synopsis_without_text_is_still_skipped(tmp_path):
    assert "A5491" not in _run(tmp_path, MAIN, DOCS)


def test_bill_with_synopsis_is_unchanged(tmp_path):
    bill = _run(tmp_path, MAIN, DOCS)["A5492"]
    assert bill.title == "An act concerning roads"


def test_blank_synopsis_with_only_a_non_text_document_is_skipped(tmp_path):
    docs = [
        ["A", "5491", "A5000\\A5491_FN1.DOC", "FN", ""]
    ]  # fiscal note: not a version
    assert "A5491" not in _run(tmp_path, MAIN, docs)


def test_placeholder_names_the_first_text_version_only(tmp_path):
    docs = DOCS + [["A", "5490", "A5000\\A5490_R1.DOC", "R", ""]]
    bill = _run(tmp_path, MAIN, docs)["A5490"]
    assert bill.title == "A5490 - Introduced Version (title not yet published)"
    assert len(bill.versions) == 2
