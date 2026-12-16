"""OPEN-666: two roll calls of one bill that share an RCS# (one per year) are both kept.

Oklahoma's committee and floor roll-call numbers restart every year, and a bill carried from 2025 into
2026 keeps one votes page for both years. Govbot's snapshots of the real pages show it (read 2026-12-16):
* SB 201, Senate page, key `.../Senate/SB201_VOTES.HTM#8`: Education, 2025-02-11, 10 yes (snapshot of
  2025-12-05) and Appropriations, 2026-03-04, 24 yes (snapshot of 2026-07-15);
* SB 985, Senate page, key `.../Senate/SB985_VOTES.HTM#12`: Appropriations committee, 2025-02-20, 22 yes
  (2025-12-05) and Third Reading, 2026-02-17, 47 yes (2026-07-15).
The scraper kept one block per number (the newest, the page lists newest first) and our data lacks the
2025 committee votes of both bills (controls SB 32, 331, 125, 130 have no 2026 votes and are complete).

NOT PROVEN: no saved copy of those two pages exists on this machine. The pages here are built from the
real SB 6 Senate page of tests/fixtures/ok_open687 (read 2026-11-20): its real committee block and real
Third Reading block are copied, then renumbered, re-dated and re-named to the govbot facts above, and
their links added to the page's link list in the shape the real list has (committee link targets are
the block's `name=` cut short by Word; floor targets are `RCS<number>`).
"""
import glob
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))

from openstates.scrape import Bill  # noqa: E402

from test_ok_votes import FIXTURES, OKBillScraper, _Resp  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "fixtures")
STARS = re.compile(r"\*{40,}")


def make_scraper(text, warnings=None):
    scraper = OKBillScraper.__new__(OKBillScraper)
    scraper.warning = lambda m, *a, **k: (
        warnings if warnings is not None else []
    ).append(m)
    scraper.get = lambda url, verify=False: _Resp(text)
    return scraper


def scrape(text, bill_file="SB201_VOTES.HTM", chamber="Senate", warnings=None):
    bill = Bill(
        bill_file.split("_")[0], legislative_session="2025", chamber="upper", title="t"
    )
    url = "https://www.oklegislature.gov/cf/votes/%s/%s" % (chamber, bill_file)
    return list(make_scraper(text, warnings).scrape_votes(bill, url))


def sb6():
    text = open(os.path.join(FIXTURES, "Senate_SB6_VOTES.HTM"), "rb").read()
    return text.decode("cp1252").replace("\r\n", " ")


def block(text, anchor):
    """The real block whose header carries `<a name=anchor`: from its <p> to its closing stars line."""
    start = text.rfind("<p", 0, text.index("<a name=" + anchor))
    stars = STARS.search(text, start)
    return text[start : text.index("</p>", stars.end()) + 4]


COMMITTEE = "SB6_00005_DO_PASS_PASSED_BY__OKSSB6_0000"
THIRD = "RCS0097"


def renumber(b, old, new):
    """The block's own number: the digits right after its `RCS#` and the spacing span."""
    return re.sub(
        r"(RCS#<span[^>]*>[^<]*</span>)%d(?=<)" % old, r"\g<1>%d" % new, b, count=1
    )


def committee_block(number, day, name, anchor):
    b = block(sb6(), '"%s"' % COMMITTEE).replace(COMMITTEE, anchor)
    b = b.replace("</span>Education<span", "</span>%s<span" % name)
    return renumber(b, 5, number).replace("02/11/2025", day)


def floor_block(number, day):
    b = block(sb6(), THIRD).replace("RCS0097", "RCS%04d" % number)
    return renumber(b, 97, number).replace("03/12/2025", day)


REAL_LINK = re.compile(r'<a href="#(?:RCS009[67]|SB6_00005[^"]*)">.*?</a>', re.S)


def page(blocks, links):
    """The real SB 6 page with its own three blocks and three links taken out and `blocks` (newest
    first) and `links` (target, text) put in their place."""
    text = sb6()
    for anchor in ("RCS0097", "RCS0096", '"%s"' % COMMITTEE):
        text = text.replace(block(text, anchor), "")
    first = REAL_LINK.search(text).start()
    text = REAL_LINK.sub("", text)
    ours = "".join('<a href="#%s">%s</a> ' % (h, t) for h, t in links)
    text = text[:first] + ours + text[first:]
    end = text.rindex("</div>")
    return text[:end] + "".join(blocks) + text[end:]


SB201_BLOCKS = [
    committee_block(
        8,
        "03/04/2026",
        "Appropriations",
        "SB201_00008_DO_PASS_AS_AMENDED_BY_CS_OKSSB201_0000",
    ),
    committee_block(
        8, "02/11/2025", "Education", "SB201_00008_DO_PASS_PASSED_BY__OKSSB201_0000"
    ),
]
SB201_LINKS = [
    ("SB201_00008_DO_PASS_PASSED_BY__OKSSB201_000", "Committee Vote"),
    ("SB201_00008_DO_PASS_AS_AMENDED_BY_CS_OKSSB201_000", "Committee Vote"),
]


def test_sb201_both_committee_roll_calls_of_number_8_are_kept():
    warnings = []
    votes = scrape(page(SB201_BLOCKS, SB201_LINKS), warnings=warnings)
    by_day = {v.start_date: v for v in votes}
    assert sorted(by_day) == ["2025-02-11", "2026-03-04"]
    base = "https://www.oklegislature.gov/cf/votes/Senate/SB201_VOTES.HTM#8"
    # the newest block (first on the page) keeps the key it always had; the older one gets its day
    assert by_day["2026-03-04"].dedupe_key == base
    assert by_day["2025-02-11"].dedupe_key == base + "@2025-02-11"
    assert "Appropriations" in by_day["2026-03-04"].motion_text
    assert "Education" in by_day["2025-02-11"].motion_text
    assert len({v.dedupe_key for v in votes}) == 2
    assert not warnings


def test_sb985_a_committee_and_a_floor_roll_call_of_number_12_keep_their_own_motions():
    blocks = [
        floor_block(12, "02/17/2026"),
        committee_block(
            12,
            "02/20/2025",
            "Appropriations",
            "SB985_00012_DO_PASS_PASSED_BY__OKSSB985_0000",
        ),
    ]
    links = [
        ("SB985_00012_DO_PASS_PASSED_BY__OKSSB985_000", "Committee Vote"),
        ("RCS0012", "THIRD READING (RCS# 0012)"),
    ]
    votes = scrape(page(blocks, links), "SB985_VOTES.HTM")
    by_day = {v.start_date: v for v in votes}
    assert sorted(by_day) == ["2025-02-20", "2026-02-17"]
    # the floor vote stays a Third Reading passage; the committee vote is not passage
    assert by_day["2026-02-17"].motion_text == "Third Reading"
    assert by_day["2026-02-17"].motion_classification == ["passage"]
    assert "Appropriations" in by_day["2025-02-20"].motion_text
    assert by_day["2025-02-20"].motion_classification != ["passage"]
    assert len({v.dedupe_key for v in votes}) == 2


def test_two_floor_roll_calls_with_one_number_and_two_motions_stay_unlabelled():
    # the list cannot say which of two same-number floor links is which block: both are kept,
    # neither is called a passage
    blocks = [floor_block(12, "02/17/2026"), floor_block(12, "02/16/2025")]
    links = [
        ("RCS0012", "THIRD READING (RCS# 0012)"),
        ("RCS0012", "ADVANCE (RCS# 0012)"),
    ]
    votes = scrape(page(blocks, links))
    assert len(votes) == 2 and len({v.dedupe_key for v in votes}) == 2
    # the same path as a number missing from the list: no label from the list, no classification
    assert not any(v.motion_text in ("Third Reading", "Advance") for v in votes)
    assert not any(v.motion_classification for v in votes)


def test_the_same_block_repeated_on_one_day_is_still_read_once():
    block_ = committee_block(
        8,
        "03/04/2026",
        "Appropriations",
        "SB201_00008_DO_PASS_AS_AMENDED_BY_CS_OKSSB201_0000",
    )
    votes = scrape(page([block_, block_], SB201_LINKS[1:]))
    assert len(votes) == 1


def test_a_block_with_an_unreadable_date_still_stops_the_scrape_as_it_always_did():
    # not skipped: a skipped block would let the importer delete the roll call it stored before
    bad = committee_block(
        8, "13/45/2025", "Education", "SB201_00008_DO_PASS_PASSED_BY__OKSSB201_0000"
    )
    with pytest.raises(ValueError):
        scrape(page([SB201_BLOCKS[0], bad], SB201_LINKS))


def test_the_newest_block_keeps_the_plain_key_whatever_order_the_page_lists_them_in():
    older_first = scrape(page(list(reversed(SB201_BLOCKS)), SB201_LINKS))
    newer_first = scrape(page(SB201_BLOCKS, SB201_LINKS))
    keys = lambda votes: {v.start_date: v.dedupe_key for v in votes}  # noqa: E731
    assert keys(older_first) == keys(newer_first)
    assert keys(older_first)["2026-03-04"].endswith("SB201_VOTES.HTM#8")


def test_each_collision_row_has_its_own_motion_and_is_not_a_passage():
    by_day = {v.start_date: v for v in scrape(page(SB201_BLOCKS, SB201_LINKS))}
    assert all(v.motion_classification != ["passage"] for v in by_day.values())
    assert by_day["2025-02-11"].motion_text != by_day["2026-03-04"].motion_text


def test_every_real_page_gives_exactly_the_votes_it_gave_before_the_fix():
    # the controls: 17 real pages (50 roll calls) of the other fixtures, same keys, days, motions,
    # classifications, tallies and voter counts as the scraper gave before OPEN-666 (recorded from clean main)
    before = json.load(
        open(os.path.join(HERE, "ok_open666", "votes_before_the_fix.json"))
    )
    paths = sorted(glob.glob(os.path.join(HERE, "ok_open*", "*_VOTES.HTM")))
    assert len(paths) == len(before) == 17
    for path in paths:
        key = os.path.relpath(path, HERE)
        text = open(path, "rb").read().decode("cp1252").replace("\r\n", " ")
        chamber, bill_file = os.path.basename(path).split("_", 1)
        votes = scrape(text, bill_file, chamber)
        got = [
            json.loads(
                json.dumps(
                    [
                        v.dedupe_key.split("/votes/")[-1],
                        v.start_date,
                        v.motion_text,
                        v.motion_classification,
                        sorted((c["option"], c["value"]) for c in v.counts),
                        len(v.votes),
                    ]
                )
            )
            for v in votes
        ]
        assert got == before[key], key


def test_the_other_chambers_block_does_not_use_up_a_number_of_this_chambers_page():
    # OPEN-884's real House page of SB 920 holds a Senate block, RCS# 639, which is skipped. A House
    # roll call with the same number on the same page (the other year's, here a copy of the real
    # RCS# 66 block, renumbered 639 and dated 2025-04-20) must not be dropped because of it.
    path = os.path.join(HERE, "ok_open884", "House_SB920_VOTES.HTM")
    text = open(path, "rb").read().decode("cp1252").replace("\r\n", " ")
    real = block(text, "RCS0066")
    house_639 = renumber(real.replace("RCS0066", "RCS0639"), 66, 639).replace(
        "4/17/2025", "4/20/2025"
    )
    end = text.rindex("</div>")
    text = text[:end] + house_639 + text[end:]
    warnings = []
    votes = scrape(text, "SB920_VOTES.HTM", "House", warnings=warnings)
    assert any("RCS# 639" in w and "OPEN-884" in w for w in warnings)
    assert sorted(v.dedupe_key.rsplit("#", 1)[1] for v in votes) == ["17", "639", "66"]
