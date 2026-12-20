"""OPEN-1029: a sponsor the legislature marks withdrawn (BILLSPON.TXT Status "W", WithDate set)
is not stored. Rows are real, trimmed from the 2026 database zip; builds a small zip in memory,
nothing touches the network."""
import csv
import io
import os
import zipfile

import scrapelib

from nj import NewJersey
from nj.bills import NJBillScraper

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "nj", "BILLSPON_withdrawn.csv"
)


def _csv(header, rows):
    return "\n".join([",".join(header)] + [",".join(r) for r in rows]) + "\n"


def _db_zip(main, billspon_text):
    tables = {
        "MAINBILL.TXT": _csv(
            ["BillType", "BillNumber", "x", "Synopsis", "IdenticalBillNumber"], main
        ),
        "BILLSPON.TXT": billspon_text,
        "BILLWP.TXT": _csv(
            ["BillType", "BillNumber", "Document", "DocType", "Comment"], []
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
            z.writestr(name, text.encode("cp1252"))
    buf.seek(0)
    return zipfile.ZipFile(buf)


def _run(tmp_path, billspon_text):
    main = [[t, str(n), "", "An act", ""] for t, n in BILLS]
    scr = NJBillScraper(NewJersey(), str(tmp_path / "out"), strict_validation=False)
    os.makedirs(scr.datadir, exist_ok=True)
    scr.zipfile = _db_zip(main, billspon_text)
    scr.initialize_committees(2026)

    def urlretrieve(url, *a, **kw):
        raise scrapelib.HTTPError(
            type("R", (), {"status_code": 404, "url": url, "text": ""})()
        )

    scr.urlretrieve = urlretrieve
    return {o.identifier: o for o in scr.scrape_bills("222", 2026) if o._type == "bill"}


BILLS = [("A", 101), ("A", 158), ("A", 1281), ("S", 5013)]


def _fixture():
    with open(FIXTURE, encoding="utf-8") as f:
        return f.read()


def _names(bill, role):
    return sorted(s["name"] for s in bill.sponsorships if s["classification"] == role)


def test_withdrawn_primary_row_is_dropped(tmp_path):
    # S 5013: McKnight has a withdrawn P row (seq 3) and an active C row (seq 4).
    # The legislature's API lists primaries Burzichelli + Moriarty and cosponsor McKnight.
    bill = _run(tmp_path, _fixture())["S5013"]
    assert _names(bill, "primary") == ["Burzichelli, John J.", "Moriarty, Paul D."]
    assert _names(bill, "cosponsor") == ["McKnight, Angela V."]


def test_withdrawn_cosponsor_row_is_dropped(tmp_path):
    # A 1281: Miller has an active P row and a withdrawn C row; API: no cosponsors.
    bill = _run(tmp_path, _fixture())["A1281"]
    assert _names(bill, "primary") == ["Inganamort, Michael", "Miller, Cody D."]
    assert _names(bill, "cosponsor") == []


def test_sponsor_with_only_a_withdrawn_row_is_not_stored(tmp_path):
    bill = _run(tmp_path, _fixture())["A158"]
    assert "Peterson, Erik" not in [s["name"] for s in bill.sponsorships]
    assert _names(bill, "cosponsor") == ["Scharfenberger, Gerry"]
    assert len(_names(bill, "primary")) == 3


def test_plain_bill_is_unchanged(tmp_path):
    bill = _run(tmp_path, _fixture())["A101"]
    assert _names(bill, "primary") == ["Barlas, Al"]
    assert _names(bill, "cosponsor") == ["Dunn, Aura K."]


def test_missing_or_blank_status_keeps_the_row(tmp_path):
    # Only an explicit "W" withdraws: a file without a Status column, or a blank one, is as before.
    rows = [
        ["A", "101", '"Barlas, Al"', "P", ""],
        ["A", "101", '"Dunn, Aura K."', "C", "A"],
    ]
    with_blank = _csv(["BillType", "BillNumber", "Sponsor", "Type", "Status"], rows)
    bill = _run(tmp_path, with_blank)["A101"]
    assert _names(bill, "primary") == ["Barlas, Al"]
    assert _names(bill, "cosponsor") == ["Dunn, Aura K."]
    no_col = _csv(
        ["BillType", "BillNumber", "Sponsor", "Type"],
        [r[:4] for r in rows],
    )
    bill = _run(tmp_path, no_col)["A101"]
    assert len(bill.sponsorships) == 2


def test_fixture_is_the_real_file_shape():
    with open(FIXTURE, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert {r["Status"] for r in rows} == {"A", "W"}
    assert all(bool(r["WithDate"]) == (r["Status"] == "W") for r in rows)
