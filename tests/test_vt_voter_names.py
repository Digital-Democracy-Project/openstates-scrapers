"""OPEN-1490: two sitting Vermont House members who share a surname are told apart on a roll call.

The rows are the real ones the legislature serves (loadBillRollCallDetails/2026/189, read
2026-12-10): {"PersonID", "MemberName": "Casey of Montpelier", "MemberVote"}. The text after
" of " is the member's town, not the district. PEOPLE_LINKS are the legislature.vermont.gov
"people/single" links the DDP people files (people fork 5290c688) carry for the same members.
"""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from vt.voter_names import voters  # noqa: E402
from openstates.utils import get_pseudo_id  # noqa: E402
from test_vt_motion_rules import DISAGREED, scrape_votes  # noqa: E402

# (PersonID, printed name) of the members of the six same-surname pairs, and two single surnames
CASEY_J = ("40398", "Casey of Hubbardton")  # Jim Casey, Addison-Rutland
CASEY_C = ("37376", "Casey of Montpelier")  # Conor Casey, Washington-4
LONG_K = ("43336", "Long of Milton")  # Kumulia Long, Chittenden-Franklin
LONG_E = ("24012", "Long of Newfane")  # Emily Long, Windham-5
WHITE_K = ("34694", "White of Bethel")  # Kirk White, Windsor-Addison
WHITE_C = ("40431", "White of Waitsfield")  # Candice White, Washington-2
HOOPER_B = ("30948", "Hooper of Brattleboro")  # Bob Hooper, Windham-4
HOOPER_J = ("27174", "Hooper of Randolph")  # Jay Hooper, Orange-Washington-Addison
TAYLOR_C = ("37400", "Taylor of Barre")  # Chris Taylor
TAYLOR_V = ("41956", "Taylor of Colchester")  # Valorie Taylor
SINGLE = ("37362", "Arsenault of Williston")

PEOPLE_LINKS = {
    "Jim Casey": ["https://legislature.vermont.gov/people/single/2026/40398"],
    "Conor Casey": [
        "https://legislature.vermont.gov/people/single/2024/37376",
        "https://legislature.vermont.gov/people/single/2026/37376",
    ],
    "Kumulia Long": ["https://legislature.vermont.gov/people/single/2026/43336"],
    "Emily Long": [
        "https://legislature.vermont.gov/people/single/2022/24012",
        "https://legislature.vermont.gov/people/single/2026/24012",
    ],
    "Bob Hooper": ["https://legislature.vermont.gov/people/single/2026/30948"],
    "Jay Hooper": ["https://legislature.vermont.gov/people/single/2026/27174"],
    "Chris Taylor": ["https://legislature.vermont.gov/people/single/2026/37400"],
    "Valorie Taylor": ["https://legislature.vermont.gov/people/single/2026/41956"],
    "Kirk White": ["https://legislature.vermont.gov/people/single/2026/34694"],
    "Candice White": ["https://legislature.vermont.gov/people/single/2026/40431"],
    # a Senate White whose 2022 link ends in another member's digits: no cross-match
    "Becca White": ["https://legislature.vermont.gov/people/single/2024/37414"],
}


def row(member, vote="Yea"):
    return {"PersonID": member[0], "MemberName": member[1], "MemberVote": vote}


def who(voter_id):
    """The people (by name) a voter id selects among PEOPLE_LINKS: what the importer's filter does."""
    regex = get_pseudo_id(voter_id)["links__url__regex"]
    return sorted(
        name
        for name, urls in PEOPLE_LINKS.items()
        if any(re.search(regex, url) for url in urls)
    )


@pytest.mark.parametrize(
    "pair, people",
    [
        ((CASEY_J, CASEY_C), ["Jim Casey", "Conor Casey"]),
        ((LONG_K, LONG_E), ["Kumulia Long", "Emily Long"]),
        ((WHITE_K, WHITE_C), ["Kirk White", "Candice White"]),
        ((HOOPER_B, HOOPER_J), ["Bob Hooper", "Jay Hooper"]),
        ((TAYLOR_C, TAYLOR_V), ["Chris Taylor", "Valorie Taylor"]),
    ],
)
def test_a_shared_surname_keeps_its_printed_form_and_picks_its_own_person(pair, people):
    result = voters([row(pair[0]), row(pair[1], "Nay"), row(SINGLE, "Yea")])
    assert [(o, n) for o, n, _ in result[:2]] == [
        ("Yea", pair[0][1]),
        ("Nay", pair[1][1]),
    ]
    assert [who(v) for _, _, v in result[:2]] == [[p] for p in people]


def test_a_surname_printed_once_stays_bare_with_no_voter_id():
    assert voters([row(SINGLE), row(CASEY_C, "Nay")]) == [
        ("Yea", "Arsenault", None),
        ("Nay", "Casey", None),
    ]


def test_long_before_april_is_one_member_and_stays_bare():
    # before 2026-04-01 only Emily Long sat, so the roll call has one Long (it resolved)
    assert voters([row(LONG_E)]) == [("Yea", "Long", None)]


def test_a_repeated_surname_without_a_person_id_stays_bare():
    rows = [
        {"MemberName": "Casey of Hubbardton", "MemberVote": "Yea"},
        {"MemberName": "Casey of Montpelier", "MemberVote": "Yea"},
    ]
    assert voters(rows) == [("Yea", "Casey", None), ("Yea", "Casey", None)]


def test_the_voter_id_does_not_match_another_members_longer_id():
    (_, _, voter_id), _ = voters([row(("3737", "Casey of A")), row(CASEY_C)])
    assert who(voter_id) == []  # "3737" is not the end of ".../2026/37376"


def test_the_scraped_vote_carries_the_voter_ids_only_for_the_shared_surnames():
    (vote,) = scrape_votes(
        DISAGREED,
        members=[row(CASEY_J), row(CASEY_C, "Nay"), row(SINGLE, "Nay"), row(WHITE_C)],
    )
    by_name = {v["voter_name"]: v for v in vote.votes}
    assert set(by_name) == {
        "Casey of Hubbardton",
        "Casey of Montpelier",
        "Arsenault",
        "White",
    }
    assert who(by_name["Casey of Montpelier"]["voter_id"]) == ["Conor Casey"]
    assert who(by_name["Casey of Hubbardton"]["voter_id"]) == ["Jim Casey"]
    assert by_name["Arsenault"]["voter_id"] == '~{"name": "Arsenault"}'
    assert by_name["White"]["voter_id"] == '~{"name": "White"}'
    assert [by_name[n]["option"] for n in ("Casey of Montpelier", "Arsenault")] == [
        "no",
        "no",
    ]


def test_a_roll_call_with_no_shared_surname_is_emitted_exactly_as_before():
    members = [
        row(SINGLE, "Yea"),
        row(("1", "Maguire of Rutland City"), "Nay"),
        row(("2", "Smith of Elsewhere"), "Absent"),
    ]
    (vote,) = scrape_votes(DISAGREED, members=members)
    assert [(v["option"], v["voter_name"], v["voter_id"]) for v in vote.votes] == [
        ("yes", "Arsenault", '~{"name": "Arsenault"}'),
        ("no", "Maguire", '~{"name": "Maguire"}'),
        ("not voting", "Smith", '~{"name": "Smith"}'),
    ]
