"""OPEN-670: a Montana legislator record without `chamber` must not stop the run.

The 2026-12-17 nightly died with KeyError 'chamber' (scrape_legislators) while reading
api.legmt.gov/legislators/v1/legislators, one record after the 12-16 'startDate' one. The records below are constructed
(the offending record was not seen): the field names are those scrape_legislators reads; the bare records are the full
one with keys removed or set to null, the shapes a not-yet-seated member could plausibly have.
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from test_mt_legislators_start_date import FULL, run  # noqa: E402


def bare(record_id, **changes):
    rec = copy.deepcopy(FULL)
    rec["id"] = record_id
    for key, value in changes.items():
        if value == "DROP":
            del rec[key]
        else:
            rec[key] = value
    return rec


def test_full_record_unchanged_and_no_warning(monkeypatch):
    s = run(monkeypatch, [FULL])
    assert s.legislators[0]["chamber"] == "lower"
    assert s.legislators[0]["party"] == "Democratic"
    assert s.legislators[0]["district"] == 12
    assert s.warned == []


def test_senate_still_upper(monkeypatch):
    s = run(monkeypatch, [bare(7, chamber="SENATE")])
    assert s.legislators[0]["chamber"] == "upper"


def test_record_without_chamber_is_kept_and_warned(monkeypatch):
    s = run(monkeypatch, [FULL, bare(102, chamber="DROP")])
    assert [x["id"] for x in s.legislators] == [101, 102]
    assert s.legislators[1]["chamber"] is None
    assert s.legislators_by_id["102"] == "Rep. Ada Example"
    assert s.warned == [
        "MT legislators feed: 1 record(s) without chamber, left empty (name kept): ids [102]"
    ]


def test_null_chamber_is_treated_like_missing(monkeypatch):
    s = run(monkeypatch, [bare(103, chamber=None)])
    assert s.legislators[0]["chamber"] is None


def test_not_yet_seated_record_survives_every_direct_index(monkeypatch):
    seated_later = bare(
        104,
        chamber="DROP",
        politicalParty=None,
        district=None,
        emailAddress="DROP",
        middleName="DROP",
        namePrefix="DROP",
        nameSuffix="DROP",
        position="DROP",
        startDate="DROP",
    )
    s = run(monkeypatch, [FULL, seated_later])
    rec = s.legislators[1]
    assert (rec["chamber"], rec["party"], rec["district"], rec["email"]) == (
        None,
        None,
        None,
        None,
    )
    assert rec["legislative_position"] is None
    assert s.legislators_by_id["104"] == "Ada Example"
    assert len(s.warned) == 5  # startDate, chamber, party, district, email
    assert all("[104]" in w for w in s.warned)
