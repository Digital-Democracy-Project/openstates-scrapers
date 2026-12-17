"""OPEN-986: Alaska roll calls name their voters, read from the journal page each action line links to.

Shapes (prod's read of the real pages, 2026-11-30, report 98021d8): each roll call is one bold header
"YEAS: n NAYS: n EXCUSED: n ABSENT: n", then running text "Yeas: Name, Name, ..." and "Nays: ..." (last names only,
comma separated, wrapping across lines); the journal's narrative starts right after the last name with no tag.
The page shapes here are built from that description to cover the edge cases; the real saved pages are tested in
test_ak_journal_votes_real_pages.py when they are in tests/fixtures/ak_open986/.
"""
import datetime
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from ak.bills import AKBillScraper, parse_journal_roll_calls  # noqa: E402


def page(*blocks):
    return (
        "<html><body><p>Journal text before.</p>" + "".join(blocks) + "</body></html>"
    )


def block(
    y,
    n,
    e,
    a,
    yeas,
    nays,
    excused="",
    absent="",
    narrative="And so the bill passed the House.",
):
    lists = "Yeas: {}\nNays: {}".format(yeas, nays)
    if excused:
        lists += "\nExcused: " + excused
    if absent:
        lists += "\nAbsent: " + absent
    # the narrative follows the last name with no separating tag
    return "<p><b>YEAS: {} NAYS: {} EXCUSED: {} ABSENT: {} </b>\n{} {}</p>".format(
        y, n, e, a, lists, narrative
    )


YEAS = "Allard, Bjorkman,\nClaman, Cronk"
NAYS = "Dunleavy, Edgmon"


class TestParseJournalRollCalls:
    def test_names_equal_the_header_counts(self):
        (call,) = parse_journal_roll_calls(page(block(4, 2, 0, 0, YEAS, NAYS)))
        assert call["counts"] == {"yes": 4, "no": 2, "excused": 0, "absent": 0}
        assert call["voters"] == {
            "yes": ["Allard", "Bjorkman", "Claman", "Cronk"],
            "no": ["Dunleavy", "Edgmon"],
        }

    def test_the_narrative_after_the_last_name_is_not_a_name(self):
        (call,) = parse_journal_roll_calls(
            page(block(4, 2, 0, 0, YEAS, NAYS, narrative="HB 10 passed the House."))
        )
        assert call["voters"]["no"] == ["Dunleavy", "Edgmon"]

    def test_the_narrative_may_hold_commas_and_more_capitals(self):
        (call,) = parse_journal_roll_calls(
            page(
                block(
                    4, 2, 0, 0, YEAS, NAYS, narrative="And so, Mr. Speaker, Bills Pass."
                )
            )
        )
        assert call["voters"]["no"] == ["Dunleavy", "Edgmon"]

    def test_excused_and_absent_lists(self):
        (call,) = parse_journal_roll_calls(
            page(block(4, 2, 1, 1, YEAS, NAYS, excused="Foster", absent="Gray"))
        )
        assert call["voters"]["excused"] == ["Foster"]
        assert call["voters"]["absent"] == ["Gray"]
        assert call["voters"]["no"] == [
            "Dunleavy",
            "Edgmon",
        ]  # no longer the last list: nothing to cut

    def test_a_page_with_two_roll_calls_gives_both_in_page_order(self):
        calls = parse_journal_roll_calls(
            page(block(4, 2, 0, 0, YEAS, NAYS), block(3, 1, 0, 0, "A, B, C", "D"))
        )
        assert [c["counts"]["yes"] for c in calls] == [4, 3]
        assert calls[1]["voters"] == {"yes": ["A", "B", "C"], "no": ["D"]}

    def test_a_list_that_is_one_name_short_is_not_guessed(self):
        (call,) = parse_journal_roll_calls(page(block(5, 2, 0, 0, YEAS, NAYS)))
        assert call["voters"] is None

    def test_a_middle_list_with_too_many_names_is_not_guessed(self):
        # the header says 3 yeas but the page lists 4 before "Nays:": a list that is not the last must match exactly
        (call,) = parse_journal_roll_calls(page(block(3, 2, 0, 0, YEAS, NAYS)))
        assert call["voters"] is None

    def test_a_missing_list_the_header_says_has_names_is_not_guessed(self):
        html = page("<p><b>YEAS: 2 NAYS: 1 EXCUSED: 0 ABSENT: 0 </b> Yeas: A, B</p>")
        (call,) = parse_journal_roll_calls(html)
        assert call["voters"] is None

    def test_a_unanimous_vote_with_no_nays_list(self):
        html = page(
            "<p><b>YEAS: 2 NAYS: 0 EXCUSED: 0 ABSENT: 0 </b> Yeas: A, B And so it passed.</p>"
        )
        (call,) = parse_journal_roll_calls(html)
        assert call["voters"] == {"yes": ["A", "B"]}

    def test_a_page_with_no_roll_call(self):
        assert parse_journal_roll_calls(page("<p>Nothing voted.</p>")) == []


class FakeResponse:
    def __init__(self, text):
        self.text = text


@pytest.fixture
def scraper():
    s = AKBillScraper.__new__(
        AKBillScraper
    )  # no database, no client: parse_vote only needs these
    s._journal_pages = {}
    s.calls = []
    s.warnings = []
    s.warning = lambda message, *args: s.warnings.append(message % args)
    return s


def run_vote(scraper, action, url, pages):
    # the scraper asks for the page without the address's #fragment (a fragment is never sent to a server)
    by_page = {k.partition("#")[0]: v for k, v in pages.items()}
    scraper.get = lambda u, *a, **k: (scraper.calls.append(u), by_page[u])[1]
    bill = Bill("HB 10", legislative_session="34", title="t")
    (vote,) = list(
        scraper.parse_vote(
            bill, "1046", action, "lower", datetime.datetime(2025, 5, 7), url
        )
    )
    return vote


URL = "https://www.akleg.gov/basis/Journal/Pages/34?Chamber=H&Bill=HB10&Page=01046#1046"


def voters(vote):
    return sorted((v["option"], v["voter_name"]) for v in vote.votes)


def test_a_passage_vote_gets_its_named_voters_and_keeps_its_counts(scraper):
    vote = run_vote(
        scraper,
        "(H) PASSED Y4 N2 E0 A0",
        URL,
        {URL: FakeResponse(page(block(4, 2, 0, 0, YEAS, NAYS)))},
    )
    assert vote.counts == [
        {"option": "yes", "value": 4},
        {"option": "no", "value": 2},
        {"option": "other", "value": 0},
    ]
    assert voters(vote) == sorted(
        [("yes", n) for n in ("Allard", "Bjorkman", "Claman", "Cronk")]
        + [("no", "Dunleavy"), ("no", "Edgmon")]
    )


def test_an_action_without_excused_and_absent_numbers_matches_a_header_with_zeros(
    scraper,
):
    vote = run_vote(
        scraper,
        "(H) PASSED Y4 N2",
        URL,
        {URL: FakeResponse(page(block(4, 2, 0, 0, YEAS, NAYS)))},
    )
    assert len(vote.votes) == 6


def test_the_block_with_this_votes_numbers_is_the_one_used(scraper):
    html = page(
        block(
            31,
            9,
            0,
            0,
            ", ".join("X%d" % i for i in range(31)),
            ", ".join("Z%d" % i for i in range(9)),
        ),
        block(4, 2, 0, 0, YEAS, NAYS),
    )
    vote = run_vote(scraper, "(H) PASSED Y4 N2", URL, {URL: FakeResponse(html)})
    assert ("yes", "Allard") in voters(vote) and len(vote.votes) == 6


def test_two_roll_calls_with_the_same_tally_naming_different_voters_are_not_guessed(
    scraper,
):
    html = page(block(4, 2, 0, 0, YEAS, NAYS), block(4, 2, 0, 0, "P, Q, R, S", "T, U"))
    vote = run_vote(scraper, "(H) PASSED Y4 N2", URL, {URL: FakeResponse(html)})
    assert vote.votes == []
    assert any("not told apart" in w for w in scraper.warnings)


def test_two_roll_calls_with_the_same_tally_naming_the_same_voters_are_one_answer(
    scraper,
):
    html = page(block(4, 2, 0, 0, YEAS, NAYS), block(4, 2, 0, 0, YEAS, NAYS))
    vote = run_vote(scraper, "(H) PASSED Y4 N2", URL, {URL: FakeResponse(html)})
    assert len(vote.votes) == 6


def test_excused_and_absent_voters_are_recorded_as_other_to_match_the_other_count(
    scraper,
):
    html = page(block(4, 2, 1, 1, YEAS, NAYS, excused="Foster", absent="Gray"))
    vote = run_vote(scraper, "(H) PASSED Y4 N2 E1 A1", URL, {URL: FakeResponse(html)})
    count = {c["option"]: c["value"] for c in vote.counts}
    named = {}
    for v in vote.votes:
        named[v["option"]] = named.get(v["option"], 0) + 1
    assert count == {"yes": 4, "no": 2, "other": 2}
    assert named == {
        "yes": 4,
        "no": 2,
        "other": 2,
    }  # names per option equal the counts per option


def test_a_journal_page_is_fetched_once_however_many_votes_link_to_it(scraper):
    html = page(block(4, 2, 0, 0, YEAS, NAYS), block(3, 1, 0, 0, "A, B, C", "D"))
    run_vote(scraper, "(H) PASSED Y4 N2", URL, {URL: FakeResponse(html)})
    run_vote(scraper, "(H) AM NO 1 ADOPTED Y3 N1", URL, {URL: FakeResponse(html)})
    assert scraper.calls == [
        URL.partition("#")[0]
    ]  # the page, without the #fragment, once


def test_a_page_that_cannot_be_read_leaves_the_counts_only_and_does_not_fail(scraper):
    def refused(u, *a, **k):
        raise RuntimeError("526")

    scraper.get = refused
    bill = Bill("HB 10", legislative_session="34", title="t")
    (vote,) = list(
        scraper.parse_vote(
            bill,
            "1046",
            "(H) PASSED Y4 N2",
            "lower",
            datetime.datetime(2025, 5, 7),
            URL,
        )
    )
    assert vote.votes == [] and vote.counts[0] == {"option": "yes", "value": 4}


def test_no_block_with_the_votes_numbers_leaves_the_counts_only(scraper):
    vote = run_vote(
        scraper,
        "(H) PASSED Y9 N9",
        URL,
        {URL: FakeResponse(page(block(4, 2, 0, 0, YEAS, NAYS)))},
    )
    assert vote.votes == []


def test_names_that_do_not_add_up_leave_the_counts_only(scraper):
    vote = run_vote(
        scraper,
        "(H) PASSED Y5 N2",
        URL,
        {URL: FakeResponse(page(block(5, 2, 0, 0, YEAS, NAYS)))},
    )
    assert vote.votes == []


def test_a_block_with_the_same_yes_but_other_numbers_is_not_this_vote(scraper):
    html = page(block(4, 3, 0, 0, YEAS, "Dunleavy, Edgmon, Foster"))
    vote = run_vote(scraper, "(H) PASSED Y4 N2", URL, {URL: FakeResponse(html)})
    assert vote.votes == []


# OPEN-1337: the chamber that voted comes from "HOUSE VOTE" / "SENATE VOTE" in the action, not only the (S)/(H) prefix
SSCR_URL = (
    "https://www.akleg.gov/basis/Journal/Pages/34?Chamber=S&Bill=SSCR1&Page=00566#566"
)


def run_chamber_vote(scraper, action, act_chamber):
    scraper.get = lambda u, *a, **k: FakeResponse(page(block(4, 2, 0, 0, YEAS, NAYS)))
    bill = Bill("SSCR 1", legislative_session="34", title="t")
    (vote,) = list(
        scraper.parse_vote(
            bill, "566", action, act_chamber, datetime.datetime(2025, 3, 19), SSCR_URL
        )
    )
    return vote


def chamber_of(vote):
    return json.loads(vote.organization[1:])["classification"]  # pupa stores "~{json}"


def voting_chamber_of(scraper, action, act_chamber):
    return chamber_of(run_chamber_vote(scraper, action, act_chamber))


def test_sscr_1_house_vote_in_the_senate_journal_is_stored_under_the_house(scraper):
    # SSCR 1, 2025-03-19: the Senate journal's "(S) HOUSE VOTE Y18 N22", with a 40-name roll call (synthetic names)
    yeas = ", ".join("Yea%02d" % i for i in range(18))
    nays = ", ".join("Nay%02d" % i for i in range(22))
    scraper.get = lambda u, *a, **k: FakeResponse(page(block(18, 22, 0, 0, yeas, nays)))
    bill = Bill("SSCR 1", legislative_session="34", title="t")
    (vote,) = list(
        scraper.parse_vote(
            bill,
            "566",
            "(S) HOUSE VOTE Y18 N22",
            "upper",
            datetime.datetime(2025, 3, 19),
            SSCR_URL,
        )
    )
    assert chamber_of(vote) == "lower"
    assert len(voters(vote)) == 40  # the roll call's 40 names are still read


def test_a_senate_vote_in_the_house_journal_is_stored_under_the_senate(scraper):
    assert voting_chamber_of(scraper, "(H) SENATE VOTE Y4 N2 E0 A0", "lower") == "upper"


def test_a_senate_vote_in_the_senate_journal_stays_senate(scraper):
    assert voting_chamber_of(scraper, "(S) SENATE VOTE Y4 N2 E0 A0", "upper") == "upper"


def test_ordinary_votes_keep_the_prefix_chamber(scraper):
    assert voting_chamber_of(scraper, "(S) PASSED Y4 N2 E0 A0", "upper") == "upper"
    assert voting_chamber_of(scraper, "(H) PASSED Y4 N2 E0 A0", "lower") == "lower"
    assert voting_chamber_of(scraper, "(H) FAILED Y2 N4 E0 A0", "lower") == "lower"


# OPEN-1684: a joint-session veto vote is the whole legislature's, filed under "legislature" so core looks its 60 voters up in both chambers
def test_a_joint_session_veto_vote_is_filed_under_the_legislature(scraper):
    for action, act_chamber in (
        ("(H) GOVERNOR VETO OVERRIDDEN Y4 N2", "lower"),
        ("(S) GOVERNOR VETO SUSTAINED Y4 N2", "upper"),
    ):
        assert voting_chamber_of(scraper, action, act_chamber) == "legislature"


def test_other_alaska_votes_keep_their_chamber_next_to_a_veto_wording(scraper):
    assert voting_chamber_of(scraper, "(S) PASSED Y4 N2", "upper") == "upper"
    assert voting_chamber_of(scraper, "(H) HOUSE VOTE Y4 N2", "lower") == "lower"
    assert voting_chamber_of(scraper, "(H) VETO MESSAGE READ Y4 N2", "lower") == "lower"
