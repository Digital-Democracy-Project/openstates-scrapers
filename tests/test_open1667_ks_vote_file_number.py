"""OPEN-1667: a Kansas vote's file number is its roll-call number, so same-day votes can be ordered.

Ramon decided (2026-12-13) that SB 339's Senate counts only the later of its two 2026-03-10 passage votes (24-15). The
only stable order is the number the roll-call file's name starts with: vote_136_SB339.odt (17-23, fail) comes before
vote_151_SB339.odt (24-15, pass). The broker (OPEN-685) orders same-day votes by an extras key ending "rollcall-num", the
higher number being the later vote, so the scraper writes that key.

tests/fixtures/ks_open1667/stored_vote_source_paths.txt is the source URL path (after "?apn=") of every one of the 1,436
Kansas votes stored on the Mac replica on 2026-12-13, so the extraction is proved on every real file-name shape. The vote
pages are the saved real replies of tests/fixtures/ks_open984. No test makes a live call.
"""
import os
import re
import sys
from collections import Counter
from urllib.parse import quote

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ks.votes import KSVoteScraper, vote_file_number  # noqa: E402
from test_ks_votes import SESSION, load, make_scraper  # noqa: E402

PATHS_FILE = os.path.join(
    os.path.dirname(__file__), "fixtures", "ks_open1667", "stored_vote_source_paths.txt"
)
URL_START = "https://www.kslegislature.gov/b2025_26/vote/?apn="


def stored_paths():
    with open(PATHS_FILE) as f:
        return [line.rstrip("\n") for line in f if line.strip()]


def url_of(path_ending):
    (path,) = [p for p in stored_paths() if p.endswith(path_ending)]
    return URL_START + path


def test_every_stored_kansas_vote_yields_a_number():
    paths = stored_paths()
    assert len(paths) == 1436
    assert [p for p in paths if vote_file_number(URL_START + p) is None] == []


def test_numbers_are_unique_per_chamber_and_year():
    # Same-day votes are in one chamber and one year, so a tie-break needs uniqueness only there.
    seen = Counter()
    for path in stored_paths():
        chamber = re.search(r"/(house|senate)/", path).group(1)
        year = re.search(r"/(year\d)/", path).group(1)
        seen[(chamber, year, vote_file_number(URL_START + path))] += 1
    assert max(seen.values()) == 1


@pytest.mark.parametrize(
    "ending, expected",
    [
        ("vote_records/vote_136_SB339.odt", "136"),  # Senate vote on a Senate bill
        ("vote_records/vote_151_SB339.odt", "151"),
        ("vote_records/0074_HB2711.odt", "74"),  # House file: zero-padded, no "vote_"
        ("vote_records/0249_SB435.odt", "249"),
        ("vote_records/0221_HR6033.odt", "221"),
        ("vote_records/vote_221_HB2535.odt", "221"),
        ("vote_records/vote_40_SB358.odt", "40"),
    ],
)
def test_real_file_names(ending, expected):
    assert vote_file_number(url_of(ending)) == expected


def test_every_file_name_shape_in_the_stored_data_is_read():
    # one real example of each shape: House/Senate, bill kinds, and the line-item veto names with spaces and brackets
    shapes = {}
    for path in stored_paths():
        name = path.rsplit("/", 1)[1]
        shape = re.sub(r"\d+", "N", name)
        shapes.setdefault((re.search(r"/(house|senate)/", path).group(1), shape), path)
    assert len(shapes) >= 15  # 2026-12-13: 18 shapes in the stored data
    for path in shapes.values():
        assert vote_file_number(URL_START + path) is not None


def test_percent_encoded_link_is_read_the_same():
    link = quote(url_of("vote_records/vote_151_SB339.odt"), safe=":")
    assert "%2F" in link
    assert vote_file_number(link) == "151"


@pytest.mark.parametrize(
    "link",
    [
        "u",
        None,
        "",
        URL_START + "b2025_26/year2/senate/legislative_days/day046_20260319/vote_records/summary.odt",
        URL_START + "b2025_26/year2/senate/legislative_days/day046_20260319/vote_records/vote_SB339.odt",
    ],
)
def test_no_number_means_no_number(link):
    assert vote_file_number(link) is None


def test_parse_vote_writes_the_chamber_key_as_a_digit_string():
    senate_page = load("vote_04.html")  # a real Senate roll call
    house_page = load("vote_00.html")  # a real House roll call
    senate_link = url_of("vote_records/vote_151_SB339.odt")
    house_link = url_of("vote_records/0074_HB2711.odt")
    scraper = make_scraper({senate_link: senate_page, house_link: house_page})
    (senate_vote,) = list(scraper.parse_vote("SB 339", senate_link, SESSION))
    (house_vote,) = list(scraper.parse_vote("HB 2711", house_link, SESSION))
    assert senate_vote.extras == {"senate-rollcall-num": "151"}
    assert house_vote.extras == {"house-rollcall-num": "74"}


def test_sb339_senate_pair_orders_the_later_vote_last():
    pair = {}
    for number, ending in (("136", "vote_136_SB339.odt"), ("151", "vote_151_SB339.odt")):
        link = url_of("vote_records/" + ending)
        scraper = make_scraper({link: load("vote_04.html")})
        (vote,) = list(scraper.parse_vote("SB 339", link, SESSION))
        pair[number] = vote
    keys = {number: vote.extras["senate-rollcall-num"] for number, vote in pair.items()}
    # the broker reads the key's value as a whole number and takes the highest as the later vote
    assert max(keys, key=lambda n: int(keys[n])) == "151"
    assert keys == {"136": "136", "151": "151"}


def test_parse_vote_without_a_number_adds_no_key():
    scraper = make_scraper({"u": load("vote_04.html")})
    (vote,) = list(scraper.parse_vote("HB 2535", "u", SESSION))
    assert vote.extras == {}


def test_nothing_else_about_the_vote_changes():
    link = url_of("vote_records/vote_221_HB2535.odt")
    with_number = list(make_scraper({link: load("vote_04.html")}).parse_vote("HB 2535", link, SESSION))
    without = list(make_scraper({"u": load("vote_04.html")}).parse_vote("HB 2535", "u", SESSION))
    a, b = with_number[0].as_dict(), without[0].as_dict()
    for d in (a, b):
        d.pop("extras", None)
        d.pop("sources", None)
        d.pop("dedupe_key", None)
        d.pop("_id", None)
    assert a == b
