"""OPEN-1684: the voters of Alaska's joint-session veto votes.

A veto override is voted by the two chambers together and the journal prints it as the House's roll call and the
Senate's roll call (each with its names, in either order), then one "TOTAL(S): YEAS: 46 NAYS: 14 ..." line with no names.
The action's tally (Y46 N14) is that total's, so its voters are the two chambers' names together.

The four fixtures are the journal's own <pre> text of four of the 12 stored veto votes, read through Playwright on
2026-12-13 (a fresh browser, one page each, 8 to 20 seconds apart): HB 57 (5/20/25, Senate roll call first, "TOTAL:"),
HB 69 (4/22/25, House first, a page break inside the Senate list, "TOTALS:"), SB 183 (8/2/25, House first, one Senate member
excused, "TOTALS" with no colon, filed in the Senate journal) and SB 64 (5/4/26, House first, "D.Nelson", "G.Nelson" and
"St. Clair"). Only the page's <pre> block is kept: the rest of the saved page held third-party script keys. The other 8
votes were NOT read from a page.
"""
import datetime
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from ak.bills import AKBillScraper, parse_journal_roll_calls  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "ak_open1684")
HB57 = "page_basis-Journal-Pages-34-Chamber-H-Bill-HB57-Page-01334.html"
HB69 = "page_basis-Journal-Pages-34-Chamber-H-Bill-HB69-Page-00850.html"
SB183 = "page_basis-Journal-Pages-34-Chamber-S-Bill-SB183-Page-01434.html"
SB64 = "page_basis-Journal-Pages-34-Chamber-S-Bill-SB64-Page-02469.html"


def read(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as fh:
        return fh.read()


# the two chamber calls' counts, then the total's, written from the pages' headers
PAGES = {
    HB57: [(17, 3, 0), (29, 11, 0), (46, 14, 0)],
    HB69: [(21, 19, 0), (12, 8, 0), (33, 27, 0)],
    SB183: [(27, 13, 0), (16, 3, 1), (43, 16, 1)],
    SB64: [(23, 17, 0), (15, 5, 0), (38, 22, 0)],
}

HB57_SENATE_YEAS = [
    "Bjorkman", "Claman", "Cronk", "Dunbar", "Giessel", "Gray-Jackson", "Hoffman", "Kaufman",
    "Kawasaki", "Kiehl", "Merrick", "Olson", "Stedman", "Stevens", "Tobin", "Wielechowski", "Yundt",
]  # fmt: skip
HB57_SENATE_NAYS = ["Hughes", "Myers", "Shower"]
HB57_HOUSE_YEAS = [
    "Burke", "Bynum", "Carrick", "Costello", "Coulombe", "Dibert", "Edgmon", "Eischeid", "Elam", "Fields",
    "Foster", "Galvin", "Gray", "Hall", "Hannan", "Himschoot", "Holland", "Jimmie", "Josephson", "Kopp",
    "Mears", "Mina", "Nelson", "Ruffridge", "Saddler", "Schrage", "Stapp", "Story", "Stutes",
]  # fmt: skip
HB57_HOUSE_NAYS = [
    "Allard", "Johnson", "McCabe", "Moore", "Prax", "Rauscher", "Schwanke", "Tilton", "Tomaszewski",
    "Underwood", "Vance",
]  # fmt: skip


@pytest.mark.parametrize("name", PAGES)
def test_the_page_prints_two_chamber_calls_and_a_total_and_the_total_gets_both_chambers_names(
    name,
):
    calls = parse_journal_roll_calls(read(name))
    assert [
        (c["counts"]["yes"], c["counts"]["no"], c["counts"]["excused"]) for c in calls
    ] == PAGES[name]
    assert [c["total"] for c in calls] == [False, False, True]
    first, second, total = calls
    # each option of the total is the two chamber calls' names, first call then second
    for option in ("yes", "no", "excused"):
        assert total["voters"].get(option, []) == first["voters"].get(
            option, []
        ) + second["voters"].get(option, [])
    # 60 members in all: yes + no + excused + absent
    assert sum(len(v) for v in total["voters"].values()) == 60
    # nobody is named twice in one roll call
    everyone = [n for v in total["voters"].values() for n in v]
    assert len(set(everyone)) == 60


def test_hb57_names_are_the_ones_the_page_prints_verbatim_olson_changed_line_is_not_a_name():
    total = parse_journal_roll_calls(read(HB57))[2]["voters"]
    # the Senate's list, then the House's (the page prints the Senate first)
    assert total["yes"] == HB57_SENATE_YEAS + HB57_HOUSE_YEAS
    assert total["no"] == HB57_SENATE_NAYS + HB57_HOUSE_NAYS
    assert "changed" not in " ".join(total["yes"] + total["no"])
    # the page says: Olson changed from "NAY" to "YEA": he is a yes and not a no
    assert "Olson" in total["yes"] and "Olson" not in total["no"]
    assert len(total["yes"]) == 46 and len(total["no"]) == 14


def test_sb183_keeps_the_excused_member_and_sb64_the_initials_and_the_particle():
    sb183 = parse_journal_roll_calls(read(SB183))[2]["voters"]
    assert sb183["excused"] == ["Shower"]
    assert (len(sb183["yes"]), len(sb183["no"])) == (43, 16)
    sb64 = parse_journal_roll_calls(read(SB64))[2]["voters"]
    assert {"D.Nelson", "G.Nelson", "St. Clair"} <= set(sb64["no"])


def test_hb69_page_break_inside_the_senate_list_is_not_part_of_a_name():
    total = parse_journal_roll_calls(read(HB69))[2]["voters"]
    assert not [n for v in total.values() for n in v if "Journal" in n or "Page" in n]
    assert "Wielechowski" in total["yes"] and "Yundt" in total["no"]


def test_the_two_chamber_calls_themselves_are_read_as_before():
    first, second, _ = parse_journal_roll_calls(read(HB57))
    assert first["voters"] == {"yes": HB57_SENATE_YEAS, "no": HB57_SENATE_NAYS}
    assert second["voters"] == {"yes": HB57_HOUSE_YEAS, "no": HB57_HOUSE_NAYS}


def test_a_total_that_the_two_calls_do_not_add_up_to_keeps_counts_only():
    page = read(HB57).replace("YEAS:  46   NAYS:  14", "YEAS:  47   NAYS:  13")
    assert page != read(HB57)
    assert parse_journal_roll_calls(page)[2]["voters"] is None


def test_a_chamber_call_whose_names_do_not_match_its_header_gives_the_total_no_names():
    # the Senate's yeas header says 17; take a name out of its list
    page = read(HB57).replace("Giessel, Gray-Jackson,", "Gray-Jackson,", 1)
    assert page != read(HB57)
    calls = parse_journal_roll_calls(page)
    assert calls[0]["voters"] is None
    assert calls[2]["voters"] is None


def test_a_total_with_fewer_than_two_calls_before_it_is_not_merged():
    page = read(HB57)
    # the Senate call (its own header kept) and the total, with the House call cut out between them
    house = page.index("The roll of the House")
    total = page.index("<b>TOTAL:")
    only_total = page[:house] + page[total:]
    assert len(parse_journal_roll_calls(only_total)) == 2
    # a roll call whose "total" has only one call before it: no merge (its counts 46/14 are not 17/3)
    assert parse_journal_roll_calls(only_total)[1]["voters"] is None


def test_an_ordinary_single_chamber_vote_is_unchanged():
    fixtures = os.path.join(os.path.dirname(__file__), "fixtures", "ak_open986")
    with open(
        os.path.join(
            fixtures, "page_basis-Journal-Pages-34-Chamber-H-Bill-HB10-Page-01046.html"
        ),
        encoding="utf-8",
    ) as fh:
        calls = parse_journal_roll_calls(fh.read())
    assert [c["total"] for c in calls] == [False, False]
    assert [(c["counts"]["yes"], c["counts"]["no"]) for c in calls] == [
        (23, 17),
        (31, 9),
    ]
    assert all(c["voters"] is not None for c in calls)


class FakeResponse:
    def __init__(self, text):
        self.text = text


def scrape_vote(action, page_name, chamber):
    scraper = AKBillScraper.__new__(AKBillScraper)
    scraper._journal_pages = {}
    scraper.warnings = []
    scraper.warning = lambda message, *args: scraper.warnings.append(message % args)
    scraper.get = lambda url, *a, **k: FakeResponse(
        page_name[7:] if page_name.startswith("inline:") else read(page_name)
    )
    bill = Bill("HB 57", legislative_session="34", title="t")
    url = "https://www.akleg.gov/basis/Journal/Pages/34?Chamber=H&Bill=HB57&Page=01334#1334"
    (vote,) = list(
        scraper.parse_vote(
            bill, "1334", action, chamber, datetime.datetime(2025, 5, 20), url
        )
    )
    return vote, scraper


@pytest.mark.parametrize(
    "action,page,chamber,yes,no,result",
    [
        ("(H) GOVERNOR VETO OVERRIDDEN Y46 N14", HB57, "lower", 46, 14, "pass"),
        ("(H) GOVERNOR VETO SUSTAINED Y33 N27", HB69, "lower", 33, 27, "fail"),
        ("(S) GOVERNOR VETO SUSTAINED Y38 N22", SB64, "upper", 38, 22, "fail"),
    ],
)
def test_the_scraped_joint_vote_stores_all_sixty_voters_under_the_legislature(
    action, page, chamber, yes, no, result
):
    vote, scraper = scrape_vote(action, page, chamber)
    assert vote.result == result
    # OPEN-1684: the joint session is the whole legislature's, whichever journal printed it (core then looks the names up in both chambers)
    assert '"classification": "legislature"' in vote.organization
    named = {}
    for v in vote.votes:
        named[v["option"]] = named.get(v["option"], 0) + 1
    assert named == {"yes": yes, "no": no}
    assert scraper.warnings == []


def test_the_scraped_sb183_vote_stores_the_excused_member_as_other():
    vote, scraper = scrape_vote(
        "(S) GOVERNOR VETO OVERRIDDEN Y43 N16 E1", SB183, "upper"
    )
    others = [v["voter_name"] for v in vote.votes if v["option"] == "other"]
    assert others == ["Shower"]
    assert len(vote.votes) == 60
    assert scraper.warnings == []


def test_a_names_less_header_not_labelled_total_is_not_merged():
    # the same page with the word TOTAL taken off the last header: only a TOTAL line is read as the two calls' sum
    page = read(HB57).replace("TOTAL: YEAS", "SUM: YEAS")
    assert page != read(HB57)
    calls = parse_journal_roll_calls(page)
    assert calls[2]["total"] is False and calls[2]["voters"] is None


def test_a_subtotal_label_is_not_a_total():
    page = read(HB57).replace("TOTAL: YEAS", "SUBTOTAL: YEAS")
    assert page != read(HB57)
    assert parse_journal_roll_calls(page)[2]["total"] is False


# OPEN-1684 (SB 21): the veto vote whose closing total line is garbled on the legislature's own page. The two fixtures are the
# <pre> text of Senate journal page 3041 (SB 21, 2026-06-19, saved by the Fargate-free Mac read of 2026-12-17) and, as the control,
# page 3039 (SB 41, the same day, whose total line is printed correctly).
SB21 = "page_basis-Journal-Pages-34-Chamber-S-Bill-SB21-Page-03041.html"
SB41 = "page_basis-Journal-Pages-34-Chamber-S-Bill-SB41-Page-03039.html"
GARBLED = "TOTALS: 39 YEAS: 21 NAYS: EXCUSED: 0 ABSENT: 0"
SB21_ACTION = "(S) GOVERNOR VETO SUSTAINED Y39 N21"


def test_sb21_page_has_two_chamber_calls_and_the_garbled_line_makes_no_phantom_call():
    page = read(SB21)
    assert GARBLED in " ".join(re.sub("<[^>]+>", " ", page).split())
    calls = parse_journal_roll_calls(page)
    assert [(c["counts"]["yes"], c["counts"]["no"], c["total"]) for c in calls] == [
        (15, 5, False),
        (24, 16, False),
    ]
    assert [c["chamber"] for c in calls] == ["upper", "lower"]


def test_sb21_scraped_vote_gets_all_sixty_voters_from_the_two_chamber_calls():
    vote, scraper = scrape_vote(SB21_ACTION, SB21, "upper")
    named = {}
    for v in vote.votes:
        named[v["option"]] = named.get(v["option"], 0) + 1
    assert named == {"yes": 39, "no": 21}
    assert len({v["voter_name"] for v in vote.votes}) == 60
    assert scraper.warnings == []


def test_sb41_control_is_still_merged_through_its_own_total():
    calls = parse_journal_roll_calls(read(SB41))
    assert [c["total"] for c in calls] == [False, False, True]
    assert calls[2]["voters"] is not None
    vote, scraper = scrape_vote("(S) GOVERNOR VETO SUSTAINED Y38 N22", SB41, "upper")
    assert len(vote.votes) == 60 and scraper.warnings == []


def counts_only(action, page):
    vote, scraper = scrape_vote(action, page, "upper")
    assert vote.votes == []
    assert len(scraper.warnings) == 1
    assert "no roll call with the numbers" in scraper.warnings[0]


@pytest.mark.parametrize(
    "action",
    [
        "(S) GOVERNOR VETO SUSTAINED Y40 N21",  # yes off by one
        "(S) GOVERNOR VETO SUSTAINED Y39 N20",  # no off by one
        "(S) GOVERNOR VETO SUSTAINED Y39 N21 E1",  # an option other than yes/no off by one
    ],
)
def test_a_near_miss_in_any_option_is_not_merged(action):
    counts_only(action, SB21)


def test_the_two_calls_are_not_merged_when_they_are_not_a_senate_and_a_house_call():
    # both calls labelled the Senate's: the pair is not one chamber each
    page = read(SB21).replace("The roll of the House", "The roll of the Senate")
    page = re.sub(r"HOUSE(\s+HCS)", r"SENATE\1", page)
    assert page != read(SB21)
    counts_only(SB21_ACTION, "inline:" + page)


def test_two_calls_with_a_call_between_them_are_not_merged():
    # a third call (Senate 1-1) between the Senate call and the House call: no two consecutive calls add up to 39 / 21
    page = read(SB21)
    house = page.index("The roll of the House")
    extra = (
        "The roll of the Senate was called with the following result: SENATE X\n"
        "<b>YEAS: 1 NAYS: 1 EXCUSED: 0 ABSENT: 0</b>\nYeas: A\nNays: B\n"
    )
    page = page[:house] + extra + page[house:]
    assert len(parse_journal_roll_calls(page)) == 3
    counts_only(SB21_ACTION, "inline:" + page)
