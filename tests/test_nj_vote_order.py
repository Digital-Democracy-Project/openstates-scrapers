"""OPEN-1638: New Jersey roll calls carry the order a chamber must take them in, so a same-day passage and concurrence
are not a tie for the broker's "latest passage vote" rule. Zips are rebuilt in memory; nothing touches the network."""
import os
import sys
import zipfile

import scrapelib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nj import NewJersey  # noqa: E402
from nj.bills import NJBillScraper, VOTE_SEQUENCE, VOTE_SEQUENCE_KEY  # noqa: E402
from test_nj_bill_order import _csv, _db_zip  # noqa: E402


def _scrape(tmp_path, rows):
    scr = NJBillScraper(NewJersey(), str(tmp_path / "out"), strict_validation=False)
    os.makedirs(scr.datadir, exist_ok=True)
    scr.zipfile = _db_zip(6)
    scr.initialize_committees(2026)

    def urlretrieve(url, *a, **kw):
        if url.endswith("/A2026.zip"):
            path = tmp_path / "A2026.zip"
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
    return [o for o in scr.scrape_bills("222", 2026) if o._type == "vote_event"]


def _row(bill, action, day="03/23/2026"):
    return [bill, "Member 1", day, action, "Y"]


def test_same_day_passage_then_concurrence_are_ordered(tmp_path):
    """A 3318-style bill: the Assembly's passage and its concurrence on the same day. The concurrence is the later one."""
    votes = {
        v.motion_text: v
        for v in _scrape(
            tmp_path, [_row("A3", "3RDG FINAL PASSAGE"), _row("A3", "CONCUR IN SA")]
        )
    }
    passage, concur = votes["3RDG FINAL PASSAGE"], votes["CONCUR IN SA"]
    assert (
        passage.start_date == concur.start_date
    )  # the tie the broker cannot break by date
    assert int(concur.extras[VOTE_SEQUENCE_KEY]) > int(
        passage.extras[VOTE_SEQUENCE_KEY]
    )
    # the key the broker reads: it ends in "rollcall-num"
    assert VOTE_SEQUENCE_KEY.endswith("rollcall-num")


def test_override_follows_passage_and_concurrence(tmp_path):
    votes = {
        v.motion_text: v
        for v in _scrape(
            tmp_path,
            [_row("A3", a) for a in ("OVERRIDE", "CONCUR IN SA", "3RDG FINAL PASSAGE")],
        )
    }
    order = sorted(votes, key=lambda t: int(votes[t].extras[VOTE_SEQUENCE_KEY]))
    assert order == ["3RDG FINAL PASSAGE", "CONCUR IN SA", "OVERRIDE"]


def test_other_actions_carry_no_sequence(tmp_path):
    votes = _scrape(
        tmp_path,
        [_row("A3", "AMEND"), _row("A3", "ADOPT GR")],
    )
    assert votes and all(VOTE_SEQUENCE_KEY not in v.extras for v in votes)


def test_senate_concurrence_follows_same_day_passage(tmp_path):
    """S 3412 / S 4162: the Senate's passage and its CONCUR ASMB AMEND on one day; the concurrence is the later one."""
    votes = {
        v.motion_text: v
        for v in _scrape(
            tmp_path,
            [_row("A3", a) for a in ("CONCUR ASMB AMEND", "3RDG FINAL PASSAGE")],
        )
    }
    passage, concur = votes["3RDG FINAL PASSAGE"], votes["CONCUR ASMB AMEND"]
    assert int(concur.extras[VOTE_SEQUENCE_KEY]) > int(
        passage.extras[VOTE_SEQUENCE_KEY]
    )


def test_senate_concurrence_has_the_assembly_concurrences_rank_and_precedes_override():
    """The Senate's concurrence is the same step as the Assembly's (rank 2), after passage (1), before an override (3)."""
    seq = VOTE_SEQUENCE
    assert seq["concur asmb amend"] == seq["concur in sa"] == 2
    assert seq["3rdg final passage"] < seq["concur asmb amend"] < seq["override"]
