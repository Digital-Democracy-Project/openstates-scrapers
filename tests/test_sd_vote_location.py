"""OPEN-989: a South Dakota vote whose location is a conference committee is skipped for a counted reason.

sdlegislature.gov/api/Votes/<id> names where a vote was taken in actionLog.FullName: "Senate", "House of Representatives",
"House Commerce and Energy" (a standing committee) or, for a conference committee, its number ("3 A") with
actionLog.ConferenceCommitteeId set. The scraper used to log "Bad Vote chamber: '3 A', skipping" for those. Measured
2026-11-29 on 38 votes of 10 2026 bills and 38 votes of 10 2025 bills: the only two skipped were 2026 SB 3's conference
committee votes (6-0 "Motion to amend", 6-0 "Conference Committee Report adopted"); the floor votes adopting that report
(House 67-0, Senate 34-0) are kept. Fixtures are the live API's own pages (tests/fixtures/sd_open989), read 2026-11-29.
"""
import collections
import datetime
import json
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from sd.bills import SDBillScraper  # noqa: E402

from openstates.scrape import Bill  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "sd_open989")
DATE = datetime.date(2026, 3, 2)


def load(name):
    with open(os.path.join(FIXTURES, name + ".json")) as fh:
        return json.load(fh)


def chamber(vote):
    # a vote's organization is the string "~{\"classification\": \"lower\"}"
    return json.loads(vote.organization[1:])["classification"]


def run(page):
    """Run scrape_vote on a saved vote page; return (votes, scraper)."""
    scraper = SDBillScraper.__new__(SDBillScraper)
    scraper.seen_votes = set()
    scraper.skipped_votes = collections.Counter()
    scraper.info = lambda *a, **k: None
    scraper.warning = lambda *a, **k: None
    scraper.get = lambda url: types.SimpleNamespace(json=lambda: page)
    bill = Bill("SB 3", legislative_session="2026", title="t")
    votes = list(
        scraper.scrape_vote(bill, DATE, "https://sdlegislature.gov/api/Votes/1")
    )
    return votes, scraper


def test_conference_committee_votes_skipped_and_counted():
    for name in (
        "vote_84456_conference_motion_to_amend",
        "vote_84458_conference_report_adopted",
    ):
        votes, scraper = run(load(name))
        assert votes == []
        assert scraper.skipped_votes == {"conference committee": 1}


def test_house_floor_vote_kept_as_lower():
    votes, scraper = run(load("vote_83102_house_floor_do_pass_amended"))
    assert [(chamber(v), v.motion_text) for v in votes] == [
        ("lower", "Do Pass Amended")
    ]
    assert not scraper.skipped_votes


def test_standing_committee_vote_still_kept():
    votes, scraper = run(load("vote_83029_house_committee_do_pass"))
    assert len(votes) == 1
    assert chamber(votes[0]) == "lower"
    assert not scraper.skipped_votes


def test_location_with_no_chamber_counted_separately():
    # the same real page with the conference-committee id removed: nothing else names a chamber
    page = load("vote_84456_conference_motion_to_amend")
    page["actionLog"]["ConferenceCommitteeId"] = None
    votes, scraper = run(page)
    assert votes == []
    assert scraper.skipped_votes == {"location names no chamber": 1}


def test_floor_vote_carrying_a_conference_id_kept():
    # 2025 SB 8: a House floor vote (52-18) the API tags with ConferenceCommitteeId 331
    page = load("vote_82049_house_floor_with_conference_id")
    assert page["actionLog"]["ConferenceCommitteeId"]
    votes, scraper = run(page)
    assert [(chamber(v), v.motion_text) for v in votes] == [
        ("lower", "Do Pass Amended")
    ]
    assert not scraper.skipped_votes
