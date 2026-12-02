"""OPEN-986: the Alaska journal reader on the three REAL pages the Fargate probe saved (2026-11-30, run
dev-probe-ak-20261130-v108-journal; prod report 98021d8).

The pages are the legislature's public journal pages, committed by the prod agent to the ddp-open-states
notes/ops-handoff branch (commit 47e8bf1) with only one thing changed: the value of the widget's `apikey:` setting
(a third-party key in the legislature's own script, twice per page) replaced by the placeholder REDACTED-KEY.
The sha-256 below is of the scrubbed files. The key itself is nowhere in this repository.

Expected numbers come from prod's read of the pages (report 98021d8): House 01017 Y34 N6 (an amendment), House 01046
two blocks Y23 N17 and Y31 N9, Senate 02662 Y18 N2, member last names only.
"""
import datetime
import hashlib
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from ak.bills import AKBillScraper, parse_journal_roll_calls  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "ak_open986")
H1017 = "page_basis-Journal-Pages-34-Chamber-H-Bill-HB10-Page-01017.html"
H1046 = "page_basis-Journal-Pages-34-Chamber-H-Bill-HB10-Page-01046.html"
S2662 = "page_basis-Journal-Pages-34-Chamber-S-Bill-HB10-Page-02662.html"

SHA256 = {
    H1017: "e353886a28c8e772cd3fe3cecdcc80b79381578badcd4c99db5dd2b16e9d22ba",
    H1046: "977e1c4e841ab6f00d4d02c9b38e10dd8394b6b887b86773ada63a1e278d0fb6",
    S2662: "584cfc6714b24779637c6a414156cc80cdb144ae59d55fbab4230c8335444987",
}
# (yes, no) of each roll call on the page, in page order
BLOCKS = {H1017: [(34, 6)], H1046: [(23, 17), (31, 9)], S2662: [(18, 2)]}


# The complete yes and no lists of each roll call, in page order, read from the pages' own text (the header number
# of names after each label, split at the commas) and cross-checked against the reader by a second method.
EXPECTED = {
    "01017-34-6": {
        "no": ["Allard", "Coulombe", "Elam", "Johnson", "McCabe", "Ruffridge"],
        "yes": [
            "Burke",
            "Bynum",
            "Carrick",
            "Costello",
            "Dibert",
            "Edgmon",
            "Eischeid",
            "Fields",
            "Foster",
            "Galvin",
            "Gray",
            "Hall",
            "Hannan",
            "Himschoot",
            "Holland",
            "Jimmie",
            "Josephson",
            "Kopp",
            "Mears",
            "Mina",
            "Moore",
            "Nelson",
            "Prax",
            "Rauscher",
            "Saddler",
            "Schrage",
            "Schwanke",
            "Stapp",
            "Story",
            "Stutes",
            "Tilton",
            "Tomaszewski",
            "Underwood",
            "Vance",
        ],
    },
    "01046-23-17": {
        "no": [
            "Allard",
            "Costello",
            "Coulombe",
            "Elam",
            "McCabe",
            "Moore",
            "Nelson",
            "Prax",
            "Rauscher",
            "Ruffridge",
            "Saddler",
            "Schwanke",
            "Stapp",
            "Tilton",
            "Tomaszewski",
            "Underwood",
            "Vance",
        ],
        "yes": [
            "Burke",
            "Bynum",
            "Carrick",
            "Dibert",
            "Edgmon",
            "Eischeid",
            "Fields",
            "Foster",
            "Galvin",
            "Gray",
            "Hall",
            "Hannan",
            "Himschoot",
            "Holland",
            "Jimmie",
            "Johnson",
            "Josephson",
            "Kopp",
            "Mears",
            "Mina",
            "Schrage",
            "Story",
            "Stutes",
        ],
    },
    "01046-31-9": {
        "no": [
            "Allard",
            "Coulombe",
            "McCabe",
            "Moore",
            "Rauscher",
            "Tilton",
            "Tomaszewski",
            "Underwood",
            "Vance",
        ],
        "yes": [
            "Burke",
            "Bynum",
            "Carrick",
            "Costello",
            "Dibert",
            "Edgmon",
            "Eischeid",
            "Elam",
            "Fields",
            "Foster",
            "Galvin",
            "Gray",
            "Hall",
            "Hannan",
            "Himschoot",
            "Holland",
            "Jimmie",
            "Johnson",
            "Josephson",
            "Kopp",
            "Mears",
            "Mina",
            "Nelson",
            "Prax",
            "Ruffridge",
            "Saddler",
            "Schrage",
            "Schwanke",
            "Stapp",
            "Story",
            "Stutes",
        ],
    },
    "02662-18-2": {
        "no": ["Rauscher", "Tilton"],
        "yes": [
            "Bjorkman",
            "Claman",
            "Cronk",
            "Dunbar",
            "Giessel",
            "Gray-Jackson",
            "Hoffman",
            "Kaufman",
            "Kawasaki",
            "Kiehl",
            "Merrick",
            "Myers",
            "Olson",
            "Stedman",
            "Stevens",
            "Tobin",
            "Wielechowski",
            "Yundt",
        ],
    },
}


def read(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("name", BLOCKS)
def test_the_fixture_is_the_saved_page_with_only_the_key_replaced(name):
    with open(os.path.join(FIXTURES, name), "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == SHA256[name]
    # the only key text in the page is the placeholder, twice (the widget's two script blocks)
    assert re.findall(r"apikey:\s*'([^']*)'", read(name)) == ["REDACTED-KEY"] * 2


@pytest.mark.parametrize("name", BLOCKS)
def test_every_roll_call_names_exactly_as_many_voters_as_its_header_counts(name):
    calls = parse_journal_roll_calls(read(name))
    assert [(c["counts"]["yes"], c["counts"]["no"]) for c in calls] == BLOCKS[name]
    for call in calls:
        assert call["voters"] is not None, call["counts"]
        assert len(call["voters"]["yes"]) == call["counts"]["yes"]
        assert len(call["voters"]["no"]) == call["counts"]["no"]
        assert call["counts"]["excused"] == call["counts"]["absent"] == 0
        for names in call["voters"].values():
            assert len(set(names)) == len(names)  # nobody twice in one list
            for name_ in names:
                # one capitalised word: no narrative, no markup, no initials leaked in
                assert re.fullmatch(r"[A-Z][A-Za-z'\-]+", name_), name_


def test_the_names_prod_read_are_there():
    house = parse_journal_roll_calls(read(H1046))[0]["voters"]
    assert house["yes"][:3] == ["Burke", "Bynum", "Carrick"]
    senate = parse_journal_roll_calls(read(S2662))[0]["voters"]
    assert senate["yes"][:3] == ["Bjorkman", "Claman", "Cronk"]
    assert senate["no"] == [
        "Rauscher",
        "Tilton",
    ]  # the last name is followed by the narrative: "Tilton and so, ..."


def test_the_last_name_of_each_list_is_cut_before_the_narrative():
    for name in BLOCKS:
        for call in parse_journal_roll_calls(read(name)):
            for names in call["voters"].values():
                assert "and" not in names and "And" not in names and "so" not in names


def test_each_yes_and_no_list_has_nobody_on_both_sides_of_one_roll_call():
    for name in BLOCKS:
        for call in parse_journal_roll_calls(read(name)):
            assert not set(call["voters"]["yes"]) & set(call["voters"]["no"])


def test_a_bare_nelson_is_printed_on_the_house_pages():
    """The risk this reader carries: members are printed by last name only, and the House has two Nelsons (Garret and
    David Nelson, people/data/ak). The importer resolves a bare name within the chamber by family_name, narrowed to who
    served on the vote's date (Garret Nelson from 2025-12-30, David Nelson from 2025-01-21), and leaves it unresolved
    when several fit; the 2025 votes here fit David only. Pinned so a change in how the journal prints them is seen."""
    names = [
        n
        for name in (H1017, H1046)
        for call in parse_journal_roll_calls(read(name))
        for names in call["voters"].values()
        for n in names
    ]
    assert (
        names.count("Nelson") == 3
    )  # 01017 yes, 01046 no (Y23 N17), 01046 yes (Y31 N9)


class FakeResponse:
    def __init__(self, text):
        self.text = text


def scrape_vote(action, page_name, url_page_number, chamber="lower"):
    scraper = AKBillScraper.__new__(AKBillScraper)
    scraper._journal_pages = {}
    scraper.warnings = []
    scraper.warning = lambda message, *args: scraper.warnings.append(message % args)
    scraper.get = lambda url, *a, **k: FakeResponse(read(page_name))
    url = (
        "https://www.akleg.gov/basis/Journal/Pages/34?Chamber=%s&Bill=HB10&Page=%s#1046"
        % (
            "H" if chamber == "lower" else "S",
            url_page_number,
        )
    )
    bill = Bill("HB 10", legislative_session="34", title="t")
    (vote,) = list(
        scraper.parse_vote(
            bill, "1046", action, chamber, datetime.datetime(2025, 5, 7), url
        )
    )
    return vote, scraper


@pytest.mark.parametrize(
    "action,page,number,chamber,yes,no",
    [
        ("(H) AM NO 1 ADOPTED Y34 N6", H1017, "01017", "lower", 34, 6),
        ("(H) PASSED Y23 N17", H1046, "01046", "lower", 23, 17),
        ("(H) PASSED Y31 N9", H1046, "01046", "lower", 31, 9),
        ("(S) PASSED Y18 N2", S2662, "02662", "upper", 18, 2),
    ],
)
def test_the_scraped_vote_has_named_voters_equal_to_its_counts(
    action, page, number, chamber, yes, no
):
    vote, scraper = scrape_vote(action, page, number, chamber)
    counts = {c["option"]: c["value"] for c in vote.counts}
    assert counts == {"yes": yes, "no": no, "other": 0}
    named = {}
    for v in vote.votes:
        named[v["option"]] = named.get(v["option"], 0) + 1
    assert named == {"yes": yes, "no": no}
    assert scraper.warnings == []


def test_two_blocks_on_one_page_with_different_tallies_give_each_vote_its_own_names():
    first, _ = scrape_vote("(H) PASSED Y23 N17", H1046, "01046")
    second, _ = scrape_vote("(H) PASSED Y31 N9", H1046, "01046")
    first_no = {v["voter_name"] for v in first.votes if v["option"] == "no"}
    second_no = {v["voter_name"] for v in second.votes if v["option"] == "no"}
    assert len(first_no) == 17 and len(second_no) == 9
    assert first_no != second_no  # not the same block twice


@pytest.mark.parametrize("name", BLOCKS)
def test_every_roll_call_names_exactly_the_members_the_page_lists(name):
    page = name.split("Page-")[1][:5]
    for call in parse_journal_roll_calls(read(name)):
        key = "%s-%d-%d" % (page, call["counts"]["yes"], call["counts"]["no"])
        assert call["voters"]["yes"] == EXPECTED[key]["yes"], key
        assert call["voters"]["no"] == EXPECTED[key]["no"], key
