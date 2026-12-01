"""OPEN-1039: New Jersey yields each bill's vote events immediately before the bill.

The Fargate probe (verify-jurisdiction `cap_scrape_output`) holds objects until a bill arrives and
gives up once it holds more than --max-objects. The NJ scraper used to yield every vote event first
and every bill last, so a 100-object cap filled with votes before the first bill and the probe
reported "no objects returned" on 2026-11-29, 11-30 and 12-01. These tests build a small copy of
the legislature's database zip and vote zips in memory, so nothing touches the network.
"""
import io
import os
import zipfile

import pytest
import scrapelib

from nj import NewJersey
from nj.bills import NJBillScraper


def _csv(header, rows):
    return "\n".join([",".join(header)] + [",".join(r) for r in rows]) + "\n"


def _db_zip(n_bills):
    main = [["A", str(n), "", f"Synopsis {n}", ""] for n in range(1, n_bills + 1)]
    tables = {
        "MAINBILL.TXT": _csv(
            ["BillType", "BillNumber", "x", "Synopsis", "IdenticalBillNumber"], main
        ),
        "BILLSPON.TXT": _csv(["BillType", "BillNumber", "Sponsor", "Type"], []),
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
            z.writestr(name, text)
    buf.seek(0)
    return zipfile.ZipFile(buf)


def _vote_zip(path, name, bill_numbers, voters_per_vote):
    """An 'A2026'-style chamber vote zip: one roll call per bill, `voters_per_vote` voters each."""
    rows = []
    for n in bill_numbers:
        for v in range(voters_per_vote):
            rows.append(
                [
                    f"A{n}",
                    f"Member {v}",
                    "02/10/2026",
                    "Third Reading",
                    "Y" if v else "N",
                ]
            )
    text = _csv(
        ["Bill", "Full_Name", "Session_Date", "Action", "Legislator_Vote"], rows
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{name}.txt", text)
    return str(path)


@pytest.fixture
def scraper(tmp_path):
    # 30 bills; the first 12 have a 10-voter roll call each. In the old order those 12 vote
    # events all came before the first bill, more than a 10-object probe cap.
    scr = NJBillScraper(NewJersey(), str(tmp_path / "out"), strict_validation=False)
    os.makedirs(scr.datadir, exist_ok=True)
    scr.zipfile = _db_zip(30)
    scr.initialize_committees(2026)
    calls = {"n": 0}

    def urlretrieve(url, *a, **kw):
        if url.endswith("/A2026.zip"):
            # the scraper deletes the file it is handed
            calls["n"] += 1
            path = tmp_path / f"A2026-{calls['n']}.zip"
            return _vote_zip(path, "A2026", range(1, 13), 10), None
        # next year's files are not published yet (404), as on 2026-12-01
        raise scrapelib.HTTPError(
            type("R", (), {"status_code": 404, "url": url, "text": ""})()
        )

    scr.urlretrieve = urlretrieve
    return scr


def _run(scr):
    return list(scr.scrape_bills("222", 2026))


def test_each_bill_follows_its_own_vote_events(scraper):
    objs = _run(scraper)
    types = [o._type for o in objs]
    assert types.count("bill") == 30
    assert types.count("vote_event") == 12
    # bill A1..A12 each come straight after their one vote event; A13.. have none
    assert types[:24] == ["vote_event", "bill"] * 12
    assert types[24:] == ["bill"] * 18
    for vote, bill in zip(objs[0:24:2], objs[1:24:2]):
        assert vote.bill == bill._id


def test_first_bill_arrives_within_a_few_objects(scraper):
    """The probe's sample cap holds objects until a bill arrives and gives up past --max-objects
    (100 in the probe); here the first bill must be the second object, not the 13th."""
    types = [o._type for o in _run(scraper)]
    assert types.index("bill") <= 1


def test_no_vote_event_is_yielded_twice(scraper):
    ids = [o.dedupe_key for o in _run(scraper) if o._type == "vote_event"]
    assert len(ids) == len(set(ids)) == 12


def test_two_roll_calls_on_one_bill_both_come_right_before_it(scraper, tmp_path):
    """A bill with two vote events gets both, once each, directly before it; a vote row for a bill
    that is not in the database is skipped with a warning, never yielded (the scraper only creates a
    vote event for a bill it holds, so no vote event can be orphaned)."""
    path = tmp_path / "A2026-two.zip"
    rows = []
    for action in ("Third Reading", "Concurrence"):
        for v in range(3):
            rows.append(["A1", f"Member {v}", "02/10/2026", action, "Y"])
    rows.append(["A9999", "Member 0", "02/10/2026", "Third Reading", "Y"])
    text = _csv(
        ["Bill", "Full_Name", "Session_Date", "Action", "Legislator_Vote"], rows
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("A2026.txt", text)
    scraper.urlretrieve = lambda url, *a, **kw: (
        (_copy(path, tmp_path), None)
        if url.endswith("/A2026.zip")
        else (_raise_404(url))
    )
    types = [o._type for o in _run(scraper)]
    assert types[:3] == ["vote_event", "vote_event", "bill"]
    assert types.count("vote_event") == 2
    assert types.count("bill") == 30


def _copy(path, tmp_path):
    import shutil

    dest = tmp_path / "copy.zip"
    shutil.copy(path, dest)
    return str(dest)


def _raise_404(url):
    raise scrapelib.HTTPError(
        type("R", (), {"status_code": 404, "url": url, "text": ""})()
    )
