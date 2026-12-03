"""OPEN-1260: a South Dakota roll call that is on several bills becomes a vote event on EACH of them.

sdlegislature.gov/api/Votes/83094 (the House floor vote of 2026-01-29, 65-0) lists three bills in its "Bill" array: HB 1126,
SB 56 and SB 84, and each bill's own action log points at the same VoteId. The scraper kept one run-wide "seen" key per vote
page, so the first bill scraped (SB 56) got the vote and HB 1126 kept only its two committee votes: 127 of 607 floor passage
actions in the first full load had no floor vote event (Mac replica, 2026-12-03). Fixtures are the live API's own pages (read
2026-12-03; the action logs are cut to the one floor action and the roll call to six names).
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

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "sd_open1260")
VOTE_URL = "https://sdlegislature.gov/api/Votes/83094"


def load(name):
    with open(os.path.join(FIXTURES, name + ".json")) as fh:
        return json.load(fh)


def scraper(actions_by_bill):
    s = SDBillScraper.__new__(SDBillScraper)
    s.seen_votes = set()
    s.skipped_votes = collections.Counter()
    s.info = s.warning = s.error = lambda *a, **k: None
    page = load("vote_83094_house_floor_three_bills")

    def get(url):
        if url == VOTE_URL:
            return types.SimpleNamespace(json=lambda: page)
        return types.SimpleNamespace(json=lambda: actions_by_bill[url])

    s.get = get
    return s


def votes_of(s, identifier, actions):
    bill = Bill(identifier, legislative_session="2026", title="t")
    out = list(s.scrape_action(bill, identifier, "lower"))
    return [o for o in out if hasattr(o, "motion_text")]


def test_every_bill_the_vote_page_names_gets_its_own_vote_event():
    sb = load("sb56_floor_action")
    hb = load("hb1126_floor_action")
    s = scraper({"SB 56": sb, "HB 1126": hb})
    # SB 56 is scraped first, as in the run (upper chamber before lower)
    first = votes_of(s, "SB 56", sb)
    second = votes_of(s, "HB 1126", hb)
    assert len(first) == 1 and len(second) == 1
    assert first[0].start_date == second[0].start_date == datetime.date(2026, 1, 29)
    assert (
        first[0].dedupe_key != second[0].dedupe_key
    )  # the import finds a vote event by this key alone
    assert first[0].dedupe_key == VOTE_URL + "#SB 56"
    assert second[0].dedupe_key == VOTE_URL + "#HB 1126"


def test_one_bill_pointing_at_a_vote_twice_still_gets_it_once():
    hb = load("hb1126_floor_action")
    s = scraper({"HB 1126": hb + hb})
    assert len(votes_of(s, "HB 1126", hb + hb)) == 1


def test_a_vote_page_that_names_only_its_own_bill_keeps_the_plain_url_key():
    page = load("vote_83094_house_floor_three_bills")
    page["Bill"] = page["Bill"][:1]
    hb = load("hb1126_floor_action")
    s = scraper({"HB 1126": hb})
    s.get = lambda url: types.SimpleNamespace(
        json=lambda: page if url == VOTE_URL else hb
    )
    (vote,) = votes_of(s, "HB 1126", hb)
    assert vote.dedupe_key == VOTE_URL
