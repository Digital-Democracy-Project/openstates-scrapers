"""OPEN-1007: a South Dakota action takes its chamber from the first-reading wording in either spelling.

South Dakota's actions API does not name the chamber of an action. scrape_action starts every action as the bill's
origin chamber and switches on a bill's first reading in each house. The site words it "First read in House and
referred to" or "First Reading House": the second spelling used to be missed, so every House action after it stayed
under the Senate. The fixtures are the live API's own action lists (the pages OPEN-989 saved on 2026-11-29): five
bills of 2025 and 2026 whose House first reading is "First Reading House", and two controls ("First read in House",
"First Reading Senate"). Each action carries ActionCommittee.Body ("S", "H" or "J"), which the test uses as the
independent witness of an action's house.
"""
import collections
import glob
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from sd.bills import SDBillScraper  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "sd_open1007")
FIRST_READING_HOUSE = sorted(
    glob.glob(os.path.join(FIXTURES, "*first_reading_house*.json"))
)


def load(path):
    with open(path) as fh:
        return json.load(fh)


def scrape(raw, origin="upper"):
    """Run scrape_action on a saved action list; return the stored actions as (raw action, chamber) pairs."""
    scraper = SDBillScraper.__new__(SDBillScraper)
    scraper.seen_votes = set()
    scraper.skipped_votes = collections.Counter()
    scraper.info = scraper.warning = scraper.error = lambda *a, **k: None
    scraper.get = lambda url: types.SimpleNamespace(json=lambda: raw)
    scraper.scrape_vote = lambda *a, **k: iter(
        ()
    )  # the votes have their own tests (OPEN-989, OPEN-1001)
    bill = Bill("SB 1", "2026", "A bill", chamber=origin)
    list(scraper.scrape_action(bill, "https://sdlegislature.gov/api/x", origin))
    assert len(bill.actions) == len(raw)
    return [
        (r, json.loads(a["organization_id"][1:])["classification"])
        for r, a in zip(raw, bill.actions)
    ]


def house_actions(raw):
    return [r for r in raw if (r["ActionCommittee"] or {}).get("Body") == "H"]


def test_the_fixtures_are_what_they_say():
    assert len(FIRST_READING_HOUSE) == 5
    for path in FIRST_READING_HOUSE:
        assert any(r["StatusText"] == "First Reading House" for r in load(path))


@pytest.mark.parametrize("path", FIRST_READING_HOUSE, ids=os.path.basename)
def test_every_action_the_site_files_under_the_house_is_lower(path):
    pairs = scrape(load(path))

    wrong = [
        (r["StatusText"], chamber)
        for r, chamber in pairs
        if (r["ActionCommittee"] or {}).get("Body") == "H" and chamber != "lower"
    ]
    assert wrong == []


@pytest.mark.parametrize("path", FIRST_READING_HOUSE, ids=os.path.basename)
def test_the_senate_side_before_the_house_first_reading_stays_upper(path):
    pairs = scrape(load(path))

    index = next(
        i for i, (r, _) in enumerate(pairs) if r["StatusText"] == "First Reading House"
    )
    assert index > 0
    assert {chamber for _, chamber in pairs[:index]} == {"upper"}


def test_the_other_spelling_is_unchanged():
    raw = load(os.path.join(FIXTURES, "actions_2025_first_read_in_house_1c24bc.json"))

    pairs = scrape(raw)

    assert all(
        chamber == "lower"
        for r, chamber in pairs
        if (r["ActionCommittee"] or {}).get("Body") == "H"
    )
    first_house = next(
        chamber
        for r, chamber in pairs
        if r["StatusText"].startswith("First read in House")
    )
    assert first_house == "lower"


def test_a_senate_bill_that_never_reached_the_house_stays_upper():
    raw = load(os.path.join(FIXTURES, "actions_2025_first_reading_senate_5fbd71.json"))

    assert {chamber for _, chamber in scrape(raw)} == {"upper"}


@pytest.mark.parametrize(
    "wording,chamber",
    [
        ("First Reading House", "lower"),
        ("First read in House and referred to", "lower"),
        (
            "First read in House and referral to committee waived pursuant to JR 6D-1",
            "lower",
        ),
        ("First Reading Senate", "upper"),
        ("First read in Senate and referred to", "upper"),
    ],
)
def test_each_first_reading_wording_switches_the_chamber(wording, chamber):
    # constructed: a real action with the wording replaced; a House-origin bill for the Senate wordings
    template = load(FIRST_READING_HOUSE[0])
    action = dict(next(r for r in template if r["StatusText"] == "First Reading House"))
    follow = dict(next(r for r in template if r["StatusText"] == "Referred to"))
    action["StatusText"] = wording
    # no Body, so the first-reading wording is what decides (OPEN-1010: a Body, when given, outranks it)
    action["ActionCommittee"] = follow["ActionCommittee"] = None
    origin = "lower" if chamber == "upper" else "upper"

    pairs = scrape([action, follow], origin=origin)

    assert [c for _, c in pairs] == [chamber, chamber]


def test_a_text_that_only_mentions_a_house_does_not_switch_the_chamber():
    template = load(FIRST_READING_HOUSE[0])
    follow = dict(next(r for r in template if r["StatusText"] == "Referred to"))
    mention = dict(follow)
    mention["StatusText"] = "Referred to House committee"
    mention["ActionCommittee"] = None

    assert [c for _, c in scrape([mention], origin="upper")] == ["upper"]


def test_a_word_that_only_starts_with_a_chamber_name_does_not_switch_the_chamber():
    # constructed: "First Reading Housekeeping" is not a first reading in the House
    template = load(FIRST_READING_HOUSE[0])
    action = dict(next(r for r in template if r["StatusText"] == "First Reading House"))
    action["StatusText"] = "First Reading Housekeeping"
    action["ActionCommittee"] = None

    assert [c for _, c in scrape([action], origin="upper")] == ["upper"]
