"""OPEN-1010: a South Dakota action is filed under the house its own ActionCommittee.Body names.

The scraper kept one sticky actor: it switched to the House on a bill's House first reading and never back, so the
Senate's own later actions ("Signed by the President", "Delivered to the Governor", "Concurred in amendments") stayed
under the House. Each action carries ActionCommittee.Body ("S", "H", or "J" for a joint committee); that is the
witness here, read from the raw API pages (fixtures/sd_open1007, the lists OPEN-989 saved on 2026-11-29: five bills
whose House first reading is "First Reading House", one with "First read in House", one that never left the Senate).
"""
import glob
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from test_sd_action_chamber import FIXTURES, load, scrape  # noqa: E402

ALL = sorted(glob.glob(os.path.join(FIXTURES, "*.json")))
HOUSE = {"S": "upper", "H": "lower"}


def body(raw):
    return (raw["ActionCommittee"] or {}).get("Body")


@pytest.mark.parametrize("path", ALL, ids=os.path.basename)
def test_every_house_or_senate_action_is_filed_under_its_own_body(path):
    wrong = [
        (r["ActionDate"][:10], r["StatusText"], chamber)
        for r, chamber in scrape(load(path))
        if body(r) in HOUSE
        and not re.match(r"Signed by (?:the\s)*Governor", r["StatusText"] or "", re.I)
        and chamber != HOUSE[body(r)]
    ]
    assert wrong == []


def test_the_senates_own_actions_after_the_house_has_acted_are_upper():
    pairs = scrape(
        load(os.path.join(FIXTURES, "actions_2025_first_reading_house_3f4e66.json"))
    )

    after_house = {
        r["StatusText"]: chamber
        for r, chamber in pairs
        if r["StatusText"]
        in (
            "Signed by the President",
            "Signed by the Speaker",
            "Delivered to the Governor",
        )
    }
    assert after_house == {
        "Signed by the President": "upper",
        "Signed by the Speaker": "lower",
        "Delivered to the Governor": "upper",
    }


def test_the_governors_signature_stays_the_executives():
    for path in ALL:
        for r, chamber in scrape(load(path)):
            if (r["StatusText"] or "").startswith("Signed by the Governor"):
                assert chamber == "executive", path


def test_a_joint_committee_action_keeps_the_chamber_the_bill_is_in():
    # 1c24bc (2025): the joint Appropriations committee acts while the bill is still in the Senate
    pairs = scrape(
        load(os.path.join(FIXTURES, "actions_2025_first_read_in_house_1c24bc.json"))
    )

    joint = [chamber for r, chamber in pairs if body(r) == "J"]
    assert joint and set(joint) == {"upper"}


def _constructed(first_body, text="Referred to"):
    template = load(
        os.path.join(FIXTURES, "actions_2026_first_reading_house_55ce9b.json")
    )
    action = dict(next(r for r in template if r["StatusText"] == text))
    committee = dict(action["ActionCommittee"]) if action["ActionCommittee"] else {}
    committee["Body"] = first_body
    action["ActionCommittee"] = committee if first_body is not None else None
    return action


@pytest.mark.parametrize(
    "body_value,origin,expected",
    [
        ("H", "upper", "lower"),
        ("S", "lower", "upper"),
        (None, "upper", "upper"),  # no Body: the sticky first-reading actor, as before
        (None, "lower", "lower"),
        ("J", "upper", "upper"),
        ("J", "lower", "lower"),
    ],
)
def test_constructed_bodies(body_value, origin, expected):
    # constructed: a real action with its Body replaced
    action = _constructed(body_value)

    assert [c for _, c in scrape([action], origin=origin)] == [expected]


def test_the_passage_actions_reach_the_stage_rule_in_the_senate_then_house_order():
    # 604aaf (2026): a Senate bill. What the broker's stage rule reads is the chamber of each passage action in
    # order: the Senate's floor Do Pass, the House's, then the two signatures (the President's, the Speaker's).
    pairs = scrape(
        load(os.path.join(FIXTURES, "actions_2026_first_reading_house_604aaf.json"))
    )

    passage = [chamber for r, chamber in pairs if _is_passage(r)]
    assert passage == ["upper", "lower", "upper", "lower"]


def _is_passage(raw):
    text = raw["StatusText"] or ""
    committee = (raw["ActionCommittee"] or {}).get("Name") or ""
    floor = bool(re.match(r"(Senate|House of Representatives)", committee))
    return (text == "Do Pass" and floor and raw["Result"] == "P") or re.match(
        r"Signed by the (President|Speaker)", text
    )
