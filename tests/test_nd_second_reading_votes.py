"""OPEN-1474: North Dakota's last passage vote of a chamber is stored even when the site has no roll call for it.

After a conference report or a concurrence, ndlegis.gov publishes the chamber's final vote only as a bill action
with its tally and a journal page ("Second reading, failed to pass, yeas 5 nays 39", HJ/SJ page link), with no vote
modal. The scraper stored only modals, so the chamber's earlier roll call stayed its counted vote: HB 1377 Senate
counted "passed 46-1" when the Senate's last vote failed 5-39, and SB 2225 Senate "passed 35-11" when it failed 20-26.
14 bill-chambers (2025 regular session) were missing such a vote.

The fixtures (tests/fixtures/nd_open1474/), saved from ndlegis.gov on 2026-12-09:

* ba<N>.html: assembly/69-2025/regular/bill-actions/ba<N>.html cut to the "Second reading" rows (modals kept) for the
  14 bills: HB 1377, SB 2225, HB 1013, 1015, 1053, 1139, 1020, 1369, 1440, 1448, SB 2014, 2201 (the 14 bill-chambers'
  bills), SB 2018 (a day whose row and roll call disagree on a tally) and HB 1118 (an earlier House vote);
* bills_69-2025.json: api/assembly/69-2025/data/bills.json cut to the same bills, sponsors/versions/hearings emptied.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import nd.bills as nd_bills  # noqa: E402
from openstates.scrape import VoteEvent  # noqa: E402
from spatula import URL  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "nd_open1474")
PAGES = "https://ndlegis.gov/assembly/69-2025/regular/bill-actions/"


class _Response:
    def __init__(self, content):
        self.content = content

    def json(self):
        return json.loads(self.content)


def votes(monkeypatch):
    def fake_get(url):
        if "/biography/" in url:
            return b"<html><body><h1>Senator A Member</h1></body></html>"
        return open(os.path.join(FIXTURES, url.rsplit("/", 1)[-1]), "rb").read()

    monkeypatch.setattr(nd_bills, "fetch_page", lambda scraper, url: fake_get(url))
    bill_list = nd_bills.BillList(
        {"session": "69", "assembly": "69-2025", "site_session_id": "202501"}
    )
    bill_list.members_cache = {}
    bill_list.source = URL(bill_list.source)
    bill_list.response = _Response(
        open(os.path.join(FIXTURES, "bills_69-2025.json"), "rb").read()
    )
    return [o for o in bill_list.process_page() if isinstance(o, VoteEvent)]


def chamber_of(vote):
    return json.loads(vote.organization.replace("~", "").replace("'", '"'))[
        "classification"
    ]


def late(monkeypatch):
    """The count-only votes: the ones with this rule's key."""
    return [v for v in votes(monkeypatch) if "#second-reading-" in v.dedupe_key]


def last_passage(monkeypatch, bill, chamber):
    """The chamber's counted vote under the broker's rule: the latest passage-labelled one."""
    found = [
        v
        for v in votes(monkeypatch)
        if v.motion_text.endswith(bill)
        and chamber_of(v) == chamber
        and v.motion_classification == ["passage"]
    ]
    return max(found, key=lambda v: str(v.start_date))


def tally(vote):
    return {c["option"]: c["value"] for c in vote.counts}


def test_the_two_flips_now_end_on_the_chambers_real_last_vote(monkeypatch):
    for bill, chamber, result, yes, no in (
        ("HB 1377", "upper", "fail", 5, 39),
        ("SB 2225", "upper", "fail", 20, 26),
    ):
        v = last_passage(monkeypatch, bill, chamber)
        assert (v.result, tally(v)["yes"], tally(v)["no"]) == (result, yes, no)
        assert str(v.start_date) == "2025-05-02"


def test_hb_1377_house_conference_vote_is_stored_as_passed(monkeypatch):
    v = last_passage(monkeypatch, "HB 1377", "lower")
    assert (v.result, tally(v)["yes"], tally(v)["no"]) == ("pass", 64, 25)
    assert v.dedupe_key == PAGES + "ba1377.html#second-reading-lower-2025-05-02-64-25"
    assert [s["url"] for s in v.sources] == [PAGES + "ba1377.html"]


def test_all_14_bill_chambers_end_on_the_journals_last_vote(monkeypatch):
    # (bill, chamber, tally of the journal's last "Second reading" row)
    expected = [
        ("HB 1013", "upper", 46, 0),
        ("HB 1015", "lower", 76, 9),
        ("HB 1015", "upper", 40, 6),
        ("HB 1053", "upper", 45, 2),
        ("HB 1139", "upper", 47, 0),
        ("HB 1020", "upper", 45, 0),
        ("HB 1369", "upper", 44, 2),
        ("HB 1377", "lower", 64, 25),
        ("HB 1377", "upper", 5, 39),
        ("HB 1440", "upper", 39, 8),
        ("HB 1448", "upper", 47, 0),
        ("SB 2014", "lower", 74, 15),
        ("SB 2201", "upper", 47, 0),
        ("SB 2225", "upper", 20, 26),
    ]
    stored = {
        (v.motion_text.split(" on ")[1], chamber_of(v)): v for v in late(monkeypatch)
    }
    for bill, chamber, yes, no in expected:
        v = last_passage(monkeypatch, bill, chamber)
        assert (tally(v)["yes"], tally(v)["no"]) == (yes, no), (bill, chamber)
        assert (bill, chamber) in stored
    # the same rule also stores two earlier votes that had no roll call (HB 1118 House 02/05, SB 2201 House
    # 02/11, the House's only vote on it); neither changes a chamber's last vote except SB 2201 House, which
    # had no vote at all
    assert len(stored) == len(expected) + 2


def test_a_day_with_a_roll_call_is_left_to_it(monkeypatch):
    """SB 2018 House 04/24: the row says 61-31, the roll call 63-29 (and others). Nothing is added there."""
    assert not [
        v
        for v in late(monkeypatch)
        if v.motion_text.endswith("SB 2018") and chamber_of(v) == "lower"
    ]


def test_the_count_only_votes_are_labelled_passage_with_unique_keys(monkeypatch):
    new = late(monkeypatch)
    assert new and all(v.motion_classification == ["passage"] for v in new)
    assert all(v.motion_text.startswith("Motion for Final Passage on ") for v in new)
    keys = [v.dedupe_key for v in votes(monkeypatch)]
    assert len(keys) == len(set(keys))


def test_the_rule_reads_the_row_not_a_bill_number():
    rows = [
        ("Second reading, passed, yeas 64 nays 25", "pass"),
        ("Second reading, passed as amended, yeas 46 nays 0", "pass"),
        ("Second reading, passed, yeas 35 nays 11, Emergency clause carried", "pass"),
        ("Second reading, failed to pass, yeas 5 nays 39", "fail"),
        (
            "Second reading, failed, lacks constitutional majority yeas 40 nays 5",
            "fail",
        ),
        ("Second reading, adopted yeas 30 nays 10", "pass"),
    ]
    for text, result in rows:
        action = {
            "description": text,
            "chamber": "Senate",
            "date": "2026-01-02T23:59:59",
        }
        (v,) = nd_bills.second_reading_votes(
            "SB 9999", "upper", [action], set(), "u", "69"
        )
        assert v.result == result
    other = {
        "description": "Conference committee report adopted",
        "chamber": "Senate",
        "date": "2026-01-02T23:59:59",
    }
    assert not list(
        nd_bills.second_reading_votes("SB 9999", "upper", [other], set(), "u", "69")
    )


def test_the_same_row_twice_is_one_vote():
    row = {
        "description": "Second reading, passed, yeas 64 nays 25",
        "chamber": "House",
        "date": "2025-05-02T23:59:59",
    }
    assert (
        len(
            list(
                nd_bills.second_reading_votes(
                    "HB 1", "lower", [row, dict(row)], set(), "u", "69"
                )
            )
        )
        == 1
    )
