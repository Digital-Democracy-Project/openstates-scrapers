"""OPEN-1639: only bills and joint resolutions get a passage label in New Jersey; concurrent and simple resolutions
(ACR, SCR, AR, SR) keep their votes but never carry "passage". Zips are rebuilt in memory; nothing touches the network."""
import io
import os
import sys
import zipfile

import pytest
import scrapelib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nj import NewJersey  # noqa: E402
from nj.bills import NJBillScraper, vote_classification  # noqa: E402
from test_nj_bill_order import _csv, _db_zip  # noqa: E402

TYPES = ["A", "S", "AJR", "SJR", "ACR", "SCR", "AR", "SR"]


def _typed_db_zip():
    """The shared fixture's tables, but with one bill of each type (BillType is the prefix)."""
    shared = _db_zip(1)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name in shared.namelist():
            text = shared.read(name).decode()
            if name == "MAINBILL.TXT":
                rows = [[t, "1", "", f"Synopsis {t}", ""] for t in TYPES]
                text = _csv(
                    ["BillType", "BillNumber", "x", "Synopsis", "IdenticalBillNumber"],
                    rows,
                )
            z.writestr(name, text)
    buf.seek(0)
    return zipfile.ZipFile(buf)


def _scrape(tmp_path):
    scr = NJBillScraper(NewJersey(), str(tmp_path / "out"), strict_validation=False)
    os.makedirs(scr.datadir, exist_ok=True)
    scr.zipfile = _typed_db_zip()
    scr.initialize_committees(2026)

    def urlretrieve(url, *a, **kw):
        if url.endswith("/A2026.zip"):
            path = tmp_path / "A2026.zip"
            rows = [
                [f"{t}1", "Member 1", "03/23/2026", "3RDG FINAL PASSAGE", "Y"]
                for t in TYPES
            ]
            text = _csv(
                ["Bill", "Full_Name", "Session_Date", "Action", "Legislator_Vote"], rows
            )
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("A2026.txt", text)
            return str(path), None
        raise scrapelib.HTTPError(
            type("R", (), {"status_code": 404, "url": url, "text": ""})()
        )

    scr.urlretrieve = urlretrieve
    bills = {}
    votes = []
    for o in scr.scrape_bills("222", 2026):
        if o._type == "bill":
            bills[o._id] = o.identifier
        elif o._type == "vote_event":
            votes.append(o)
    return bills, votes


def test_only_bills_and_joint_resolutions_are_passage_through_the_scraper(tmp_path):
    bills, votes = _scrape(tmp_path)
    assert len(votes) == len(TYPES)
    labelled = {bills[v.bill]: v.motion_classification for v in votes}
    assert {k for k, v in labelled.items() if v == ["passage"]} == {
        "A1",
        "S1",
        "AJR1",
        "SJR1",
    }
    assert {k for k, v in labelled.items() if v == []} == {
        "ACR1",
        "SCR1",
        "AR1",
        "SR1",
    }
    # the vote itself is kept, with its result
    assert all(v.result == "pass" for v in votes)


@pytest.mark.parametrize(
    "bill_classification,expected",
    [
        (["bill"], ["passage"]),
        (["joint resolution"], ["passage"]),
        (["concurrent resolution"], []),
        (["resolution"], []),
    ],
)
def test_gate_by_bill_classification(bill_classification, expected):
    assert vote_classification("3RDG FINAL PASSAGE", bill_classification) == expected


def test_gate_only_removes_passage():
    # a committee report on a resolution stays committee-passage; an unlabelled text stays unlabelled
    assert vote_classification(
        "Reported favorably out of committee", ["resolution"]
    ) == ["committee-passage"]
    assert vote_classification("AMEND", ["resolution"]) == []
