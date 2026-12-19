"""OPEN-1760: the California scraper counts and logs every vote it drops, and the 19 "missing" govbot votes are not drops.

tests/fixtures/ca_open1760/summary_votes_17_bills.tsv is the bulk source (leginfo's pubinfo dump of 2026-11-30, table
BILL_SUMMARY_VOTE_TBL with its location and motion text) for the 17 bills of the 12-19 data check: 97 vote rows, public data,
no voters. govbot_rows_19.json is the 19 govbot vote rows those bills lack in our copy. Counts and wording only.
"""
import csv
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ca import bills  # noqa: E402
from ca.bills import (  # noqa: E402
    CABillScraper,
    clean_vote_motion,
    skipped_vote_line,
    vote_chamber_of,
)

HERE = os.path.join(os.path.dirname(__file__), "fixtures", "ca_open1760")


def load_source():
    """The 97 source rows as the scraper sees them (`CAVoteSummary` with its location and motion)."""
    out = []
    with open(os.path.join(HERE, "summary_votes_17_bills.tsv")) as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            out.append(
                SimpleNamespace(
                    bill=row["bill"],
                    location=SimpleNamespace(description=row["location"]),
                    motion=SimpleNamespace(motion_text=row["motion_text"]),
                    vote_date_time=__import__("datetime").datetime.strptime(
                        row["vote_date_time"], "%Y-%m-%d %H:%M:%S"
                    ),
                    ayes=int(row["ayes"]),
                    noes=int(row["noes"]),
                    abstain=int(row["abstain"]),
                    vote_result=row["vote_result"],
                )
            )
    return out


SOURCE = load_source()
GOVBOT = json.load(open(os.path.join(HERE, "govbot_rows_19.json")))["rows"]


def scraper():
    """A scraper without its database: only the skip counter and the warning sink are used."""
    s = object.__new__(CABillScraper)
    s.skipped_votes = __import__("collections").Counter()
    s.logged = []
    s.warning = lambda message, *args: s.logged.append(
        message % args if args else message
    )
    return s


def skipped_by_the_loop_rules(vote):
    """What the scraper's vote loop does with one source row, using the same three helpers."""
    if not vote.location:
        return "no location"
    if vote_chamber_of(vote.location.description) is None:
        return "location is not Assembly or Senate"
    if not clean_vote_motion(vote.motion.motion_text if vote.motion else ""):
        return "blank motion"
    return None


# --- the source: nothing in it is dropped, so the 19 are not scraper drops -------------------------------------------------


def test_the_source_has_97_votes_and_the_scraper_drops_none_of_them():
    assert len(SOURCE) == 97
    assert [v for v in SOURCE if skipped_by_the_loop_rules(v)] == []


def test_every_source_vote_is_at_an_assembly_or_senate_location():
    chambers = {vote_chamber_of(v.location.description) for v in SOURCE}
    assert chambers == {"lower", "upper"}


def test_twelve_of_the_19_govbot_rows_are_a_vote_the_source_has_under_other_words():
    """Same bill, same day and the same yes/no count as a source row: the vote is in our copy, govbot holds it twice."""
    same = []
    for row in GOVBOT:
        hits = [
            v
            for v in SOURCE
            if v.bill == row["bill"]
            and str(v.vote_date_time.date()) == row["date"]
            and (v.ayes, v.noes) == (row["yes"], row["no"])
        ]
        if hits:
            same.append(row)
    assert len(GOVBOT) == 19
    assert len(same) == 12
    assert {r["bill"] for r in same} == {
        "AB1685",
        "AB1687",
        "AB1802",
        "SB1070",
        "SB1170",
        "SB1206",
        "SB1444",
        "SB254",
        "SB840",
        "SCA2",
        "SCR136",
        "SJR12",
    }


def test_seven_of_the_19_govbot_rows_are_not_in_the_source_at_all():
    """No source row of the bill on that day with that count (AB 1783 has no vote row at all): only the leginfo vote page
    could carry them, and it answered a Cloudflare 403 to the data check."""
    absent = [
        row
        for row in GOVBOT
        if not [
            v
            for v in SOURCE
            if v.bill == row["bill"]
            and str(v.vote_date_time.date()) == row["date"]
            and (v.ayes, v.noes) == (row["yes"], row["no"])
        ]
    ]
    assert sorted((r["bill"], r["date"]) for r in absent) == [
        ("AB1783", "2026-04-15"),
        ("AB2741", "2026-04-29"),
        ("AB2741", "2026-04-29"),
        ("SB1367", "2026-08-27"),
        ("SB415", "2025-09-11"),
        ("SB716", "2026-08-27"),
        ("SB716", "2026-08-27"),
    ]
    assert not [v for v in SOURCE if v.bill == "AB1783"]


# The expected texts are what the loop's inline cleaning produced before OPEN-1760 (the extraction was checked equal on all
# 107,196 motion texts of the 2026-11-30 dump).
# --- the helpers the vote loop now uses ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "description, chamber",
    [
        ("Asm Public Safety", "lower"),
        ("Assembly Floor", "lower"),
        ("Sen Appropriations", "upper"),
        ("Senate Floor", "upper"),
        ("Joint Rules Committee", None),
        ("Conference Committee", None),
        ("", None),
    ],
)
def test_the_chamber_of_a_location(description, chamber):
    assert vote_chamber_of(description) == chamber


@pytest.mark.parametrize(
    "text, cleaned",
    [
        (
            "AB 1685 Lackey Assembly Third Reading",
            "AB 1685 Lackey Assembly Third Reading",
        ),
        (
            "Assembly 3rd Reading AB1685 Lackey et al. By Archuleta",
            "3rd Reading AB1685 Lackey et al. By Archuleta",
        ),
        (
            "Do pass, but first be re-referred to the Committee on [Appropriations]",
            "Do pass, but first be re-referred to the Committee on [Appropriations]",
        ),
        (
            "W/O REF. TO FILE SB254 Becker Urgency Clause",
            "W/O REF. TO FILE (Urgency Clause)",
        ),
        ("  Do   pass.  ", "Do pass."),
        ("", ""),
        ("   ", ""),
    ],
)
def test_the_motion_cleaning_is_the_one_the_loop_always_had(text, cleaned):
    assert clean_vote_motion(text) == cleaned


def test_the_cleaning_gives_every_real_source_text_a_non_blank_motion():
    assert all(clean_vote_motion(v.motion.motion_text) for v in SOURCE)


# --- counting and logging ----------------------------------------------------------------------------------------------------


def vote(location, motion, ayes=1, noes=2, abstain=3):
    return SimpleNamespace(
        location=SimpleNamespace(description=location)
        if location is not None
        else None,
        motion=SimpleNamespace(motion_text=motion) if motion is not None else None,
        vote_date_time=__import__("datetime").datetime(2026, 4, 29, 0, 0),
        ayes=ayes,
        noes=noes,
        abstain=abstain,
    )


def test_a_skipped_vote_is_logged_with_bill_date_location_motion_counts_and_reason():
    line = skipped_vote_line(
        "AB 2741",
        vote("Joint Rules Committee", "Do pass."),
        "location is not Assembly or Senate",
    )
    assert line == (
        "CA vote skipped (location is not Assembly or Senate): bill=AB 2741 date=2026-04-29 "
        "location='Joint Rules Committee' motion='Do pass.' ayes=1 noes=2 abstain=3"
    )


def test_a_vote_with_no_location_or_no_motion_row_is_still_logged():
    line = skipped_vote_line("SB 1", vote(None, None), "no location")
    assert "location=''" in line and "motion=''" in line and "(no location)" in line


def test_the_scraper_counts_each_reason_and_logs_each_vote():
    s = scraper()
    s._skip_vote(
        "AB 1",
        vote("Joint Rules Committee", "Do pass."),
        "location is not Assembly or Senate",
    )
    s._skip_vote(
        "AB 2",
        vote("Conference Committee", "Do pass."),
        "location is not Assembly or Senate",
    )
    s._skip_vote("AB 3", vote(None, "Do pass."), "no location")
    s._skip_vote("AB 4", vote("Asm Appropriations", " "), "blank motion")
    assert dict(s.skipped_votes) == {
        "location is not Assembly or Senate": 2,
        "no location": 1,
        "blank motion": 1,
    }
    assert len(s.logged) == 4
    assert s.logged[2].startswith("CA vote skipped (no location): bill=AB 3")


def test_the_loop_rules_name_the_reason_for_each_kind_of_drop():
    assert skipped_by_the_loop_rules(vote(None, "Do pass.")) == "no location"
    assert (
        skipped_by_the_loop_rules(vote("Joint Rules Committee", "Do pass."))
        == "location is not Assembly or Senate"
    )
    assert (
        skipped_by_the_loop_rules(vote("Asm Appropriations", "   ")) == "blank motion"
    )
    assert skipped_by_the_loop_rules(vote("Asm Appropriations", None)) == "blank motion"
    assert skipped_by_the_loop_rules(vote("Asm Appropriations", "Do pass.")) is None


def test_the_scraper_source_uses_the_helpers_for_all_three_drops():
    """The vote loop itself (not only these helpers) counts each of its three drops: read from the module source."""
    import inspect

    src = inspect.getsource(bills.CABillScraper.scrape_bill_type)
    assert src.count("self._skip_vote(") >= 3
    for reason in (
        '"no location"',
        '"location is not Assembly or Senate"',
        '"blank motion"',
    ):
        assert reason in src
    assert "clean_vote_motion(motion)" in src and "vote_chamber_of(" in src


def test_the_scrape_ends_with_one_line_saying_how_many_votes_it_skipped():
    import inspect

    src = inspect.getsource(bills.CABillScraper.scrape)
    assert 'self.info("CA votes skipped: %s"' in src and "self.skipped_votes" in src


def test_a_log_line_never_raises_for_a_vote_with_missing_parts():
    """The old code just skipped such a vote; the new log line must not turn that into a failed scrape."""
    bare = SimpleNamespace()
    assert skipped_vote_line("AB 1", bare, "no location") == (
        "CA vote skipped (no location): bill=AB 1 date=None location='' motion='' ayes=None noes=None abstain=None"
    )
    undated = vote("Joint Rules Committee", "Do pass.")
    undated.vote_date_time = None
    undated.ayes = None
    assert "date=None" in skipped_vote_line("AB 1", undated, "x")
    assert "ayes=None" in skipped_vote_line("AB 1", undated, "x")


def test_each_scrape_counts_only_its_own_skips():
    s = scraper()
    s.info = lambda message, *args: s.logged.append(message % args if args else message)
    s.jurisdiction = None

    def one_skip(chamber, session, type_, abbr):
        s._skip_vote(
            "AB 1",
            vote("Joint Rules Committee", "Do pass."),
            "location is not Assembly or Senate",
        )
        return iter(())

    s.scrape_bill_type = one_skip
    list(s.scrape(chamber="lower", session="20252026"))
    first = [m for m in s.logged if m.startswith("CA votes skipped:")]
    list(s.scrape(chamber="lower", session="20252026"))
    second = [m for m in s.logged if m.startswith("CA votes skipped:")]
    # five bill types per chamber ("lower"): the count is 5 in each scrape, not 5 then 10
    assert first == ["CA votes skipped: {'location is not Assembly or Senate': 5}"]
    assert second[-1] == first[0]
