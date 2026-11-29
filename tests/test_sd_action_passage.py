"""OPEN-1012: South Dakota passage tags on actions: a floor "Do Pass Amended" is a passage, a signature is not.

The scraper tagged an action `passage` only when its text was exactly "Do Pass" on the floor, and tagged "Signed by the
President" / "Signed by the Speaker" `passage`. A floor "Do Pass Amended" (the vote that passes a bill as amended) got no
tag, so for those bills the signatures were the only passage actions the broker's stage rule saw. Now a floor "Do Pass"
or "Do Pass Amended" is `passage` (`failure` when it lost), a committee's is `committee-passage` (`committee-failure`),
and a signature carries no passage. The witness is the raw API page itself: ActionCommittee.Name tells a floor ("Senate",
"House of Representatives") from a committee, and Result says P or F. Fixtures: the live API's own action lists (the
pages OPEN-989 saved on 2026-11-29): 11 bills of 2025 and 2026 (tests/fixtures/sd_open1007 and sd_open1012).
"""
import collections
import glob
import json
import os
import re
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from sd.bills import SDBillScraper  # noqa: E402

HERE = os.path.dirname(__file__)
ALL = sorted(
    glob.glob(os.path.join(HERE, "fixtures", "sd_open1007", "*.json"))
    + glob.glob(os.path.join(HERE, "fixtures", "sd_open1012", "*.json"))
)


def load(path):
    with open(path) as fh:
        return json.load(fh)


def scrape(raw):
    scraper = SDBillScraper.__new__(SDBillScraper)
    scraper.seen_votes = set()
    scraper.skipped_votes = collections.Counter()
    scraper.info = scraper.warning = scraper.error = lambda *a, **k: None
    scraper.get = lambda url: types.SimpleNamespace(json=lambda: raw)
    scraper.scrape_vote = lambda *a, **k: iter(())  # the votes have their own tests
    bill = Bill("SB 1", "2026", "A bill", chamber="upper")
    list(scraper.scrape_action(bill, "https://sdlegislature.gov/api/x", "upper"))
    return list(zip(raw, bill.actions))


def is_floor(raw):
    name = (raw["ActionCommittee"] or {}).get("Name") or ""
    return bool(re.match(r"(Senate|House of Representatives)", name))


def expected_vote_tag(raw):
    """What a "Do Pass" or "Do Pass Amended" action must be tagged, from the raw page alone."""
    prefix = "" if is_floor(raw) else "committee-"
    return prefix + ("passage" if raw["Result"] == "P" else "failure")


def vote_actions(path):
    return [
        (r, a)
        for r, a in scrape(load(path))
        if r["StatusText"] in ("Do Pass", "Do Pass Amended")
    ]


def test_the_fixtures_cover_every_case():
    seen = collections.Counter()
    for path in ALL:
        for raw, _ in vote_actions(path):
            seen[(raw["StatusText"], is_floor(raw), raw["Result"])] += 1
    for text in ("Do Pass", "Do Pass Amended"):
        for floor in (True, False):
            for result in ("P", "F"):
                assert seen[(text, floor, result)], (text, floor, result)


@pytest.mark.parametrize("path", ALL, ids=os.path.basename)
def test_a_do_pass_action_is_tagged_from_where_and_how_it_voted(path):
    for raw, action in vote_actions(path):
        tag = expected_vote_tag(raw)
        assert tag in action["classification"], (
            raw["ActionDate"],
            raw["StatusText"],
            tag,
        )
        others = {"passage", "failure", "committee-passage", "committee-failure"} - {
            tag
        }
        assert not others & set(action["classification"]), (
            raw["ActionDate"],
            raw["StatusText"],
        )


@pytest.mark.parametrize("path", ALL, ids=os.path.basename)
def test_a_signature_is_not_a_passage(path):
    signed = [
        a
        for r, a in scrape(load(path))
        if re.match(r"Signed by the (President|Speaker)", r["StatusText"] or "")
    ]
    assert all("passage" not in a["classification"] for a in signed)


def test_the_fixtures_include_signed_bills():
    signed = [
        r
        for path in ALL
        for r, _ in scrape(load(path))
        if re.match(r"Signed by the (President|Speaker)", r["StatusText"] or "")
    ]
    assert len(signed) >= 10


@pytest.mark.parametrize("path", ALL, ids=os.path.basename)
def test_the_only_passage_actions_are_floor_votes_that_won(path):
    for raw, action in scrape(load(path)):
        if "passage" in action["classification"]:
            assert raw["StatusText"] in ("Do Pass", "Do Pass Amended"), raw[
                "StatusText"
            ]
            assert is_floor(raw) and raw["Result"] == "P"


def test_a_floor_do_pass_amended_that_passed_is_the_senates_passage():
    # 1c24bc (2025): the Senate passes the bill as amended on 3 March
    raw = load(
        os.path.join(
            HERE,
            "fixtures",
            "sd_open1007",
            "actions_2025_first_read_in_house_1c24bc.json",
        )
    )

    tagged = [
        (r["ActionDate"][:10], r["StatusText"])
        for r, a in scrape(raw)
        if "passage" in a["classification"]
    ]
    assert ("2025-03-03", "Do Pass Amended") in tagged


def test_the_text_decides_only_for_do_pass_and_do_pass_amended():
    # constructed: a real floor action with other wording gets no vote tag
    raw = load(
        os.path.join(
            HERE,
            "fixtures",
            "sd_open1007",
            "actions_2025_first_read_in_house_1c24bc.json",
        )
    )
    template = dict(
        next(r for r in raw if r["StatusText"] == "Do Pass Amended" and is_floor(r))
    )
    other = dict(template, StatusText="Do Pass Amended and rereferred")

    ((_, action),) = scrape([other])

    assert not {"passage", "failure", "committee-passage", "committee-failure"} & set(
        action["classification"]
    )
