from pathlib import Path

import lxml.html
from openstates.scrape import Bill
from spatula import URL

from nv.bills import VoteList, vote_result

# OPEN-595: AB 4 of the 2025 special session (2025Special36), its "Final Passage" vote list
# (GetBillVotes?billKey=12994&voteTypeId=3, fetched 2026-11-16).
FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "nv_open595"
    / "ab4_2025special36_final_passage.html"
)


def _votes(html):
    bill = Bill("AB 4", "2025Special36", "t", chamber="lower", classification="bill")
    page = VoteList(
        {"bill": bill, "url": "https://example.invalid/votes"},
        source=URL("https://example.invalid/GetBillVotes"),
    )
    page.root = lxml.html.fromstring(html)
    return [member_page.input for member_page in page.process_page()]


def test_final_passage_votes_are_classified_by_the_nv_rules():
    votes = _votes(FIXTURE.read_text(encoding="utf-8"))
    assert [(v.motion_text, v.result, v.motion_classification) for v in votes] == [
        ("Assembly (1st Reprint)", "pass", ["passage"]),
        ("Senate (4th Reprint)", "pass", ["passage"]),
        # 11-18; NELIS says "Rescinded" (OPEN-865): voided, so not a passage vote
        ("Senate (3rd Reprint)", "fail", []),
    ]


def test_an_unseen_label_is_left_unclassified():
    # Not seen in Nevada's data: the label is edited so the scraper must ask the nv rules, not
    # stamp "passage" on every roll call as it did before OPEN-595.
    html = FIXTURE.read_text(encoding="utf-8").replace(
        "Assembly (1st Reprint)", "Assembly (Veto)"
    )
    assert [v.motion_classification for v in _votes(html)] == [
        [],
        ["passage"],
        [],  # the rescinded 3rd Reprint vote (OPEN-865)
    ]


# OPEN-865: NELIS's own outcome decides the result, not yeas > nays. Real pages, fetched 2026-11-24.
FIXTURES = Path(__file__).parent / "fixtures" / "nv_open865"


def _fixture_votes(name):
    return _votes((FIXTURES / name).read_text(encoding="utf-8"))


def test_a_vote_nelis_says_passed_no_fails_though_yeas_outnumber_nays():
    # AB 5, Senate 11-19: 10-8 of 21, "Passed No (Constitutional Majority)" (11 are needed)
    votes = _fixture_votes("ab5_2025special36_final_passage.html")
    assert [(v.motion_text, v.result) for v in votes] == [
        ("Assembly (1st Reprint)", "pass"),
        ("Senate (2nd Reprint)", "fail"),
    ]
    senate = votes[1]
    assert {c["option"]: c["value"] for c in senate.counts}["yes"] == 10
    assert {c["option"]: c["value"] for c in senate.counts}["no"] == 8


def test_a_two_thirds_vote_short_of_two_thirds_fails():
    # SB 10, Assembly 11-19: 27-10 of 42, "Passed No (2/3 of Elected Members)" (28 are needed);
    # the Senate's 18-0 "Passed Yes (2/3 ...)" stays a pass
    votes = _fixture_votes("sb10_2025special36_final_passage.html")
    assert {(v.motion_text.split()[0], v.result) for v in votes} == {
        ("Assembly", "fail"),
        ("Senate", "pass"),
    }


def test_a_rescinded_vote_is_marked_and_is_not_a_passage_vote():
    votes = _votes(FIXTURE.read_text(encoding="utf-8"))
    rescinded = [v for v in votes if v.extras.get("nelis_outcome") == "Rescinded"]
    assert [v.motion_text for v in rescinded] == ["Senate (3rd Reprint)"]
    assert rescinded[0].motion_classification == []
    # the 16-2 tally is kept as NELIS shows it
    assert {c["option"]: c["value"] for c in rescinded[0].counts}["yes"] == 16
    assert all("nelis_outcome" not in v.extras for v in votes if v not in rescinded)


def test_a_vote_nelis_says_passed_yes_passes():
    # 2023 regular session: both votes "Passed Yes (Constitutional Majority)", unchanged
    votes = _fixture_votes("82nd2023_9545_final_passage.html")
    assert [v.result for v in votes] == ["pass", "pass"]


def test_vote_result_reads_nelis_text_first_and_the_count_only_when_it_is_silent():
    assert vote_result("Passed Yes (Constitutional Majority)", 1, 20) == "pass"
    assert vote_result("Passed  No  (2/3 of Elected Members)", 27, 10) == "fail"
    assert vote_result("Rescinded", 16, 2) == "fail"
    assert vote_result("", 10, 8) == "pass"
    assert vote_result("", 8, 10) == "fail"
    assert vote_result(None, 5, 5) == "fail"


# OPEN-965: every vote's dedupe_key is the address NELIS gives that vote (voteKey is the vote's own
# number, under the session's folder), not anything built from the motion text.
KEY_FIXTURES = [
    FIXTURE,
    FIXTURES / "ab5_2025special36_final_passage.html",
    FIXTURES / "sb10_2025special36_final_passage.html",
    FIXTURES / "82nd2023_9545_final_passage.html",
]


def _all_keys():
    return [
        v.dedupe_key for path in KEY_FIXTURES for v in _votes(path.read_text("utf-8"))
    ]


def test_every_vote_key_is_the_votes_own_nelis_address():
    votes = _votes(FIXTURE.read_text(encoding="utf-8"))
    assert [v.dedupe_key for v in votes] == [
        "/App/NELIS/REL/36th2025Special/Bill/GetBillVoteMembers"
        f"?voteKey={key}&voteResultPanel=All"
        for key in (13583, 13596, 13594)
    ]


def test_every_vote_in_every_fixture_is_keyed_on_its_own_all_voters_address():
    # the page lists each vote's "All" members link in vote order; the key must be exactly that link
    for path in KEY_FIXTURES:
        html = path.read_text(encoding="utf-8")
        hrefs = lxml.html.fromstring(html).xpath(
            "//*[contains(@class,'panelAllVoters')]//a/@href"
        )
        assert [v.dedupe_key for v in _votes(html)] == hrefs
        assert len(hrefs) >= 2


def test_keys_are_never_repeated_across_the_fixtures_and_sessions():
    keys = _all_keys()
    assert len(keys) == 9 and all(keys)
    assert len(set(keys)) == len(keys)
    # the 2023 regular session and the 2025 special session sit in different folders
    assert any("/82nd2023/" in k for k in keys) and any(
        "/36th2025Special/" in k for k in keys
    )


def test_two_same_day_same_motion_votes_get_two_keys_and_keys_are_stable():
    # make the three AB 4 votes one motion on one day (the "(2)" case the scraper pads)
    html = FIXTURE.read_text(encoding="utf-8")
    for old in ("Assembly (1st Reprint)", "Senate (3rd Reprint)"):
        html = html.replace(old, "Senate (4th Reprint)")
    for old in ("Sunday, November 16, 2025", "Tuesday, November 18, 2025"):
        html = html.replace(old, "Wednesday, November 19, 2025")
    first, second = _votes(html), _votes(html)
    assert [v.motion_text for v in first] == [
        "Senate (4th Reprint)",
        "Senate (4th Reprint) (2)",
        "Senate (4th Reprint) (3)",
    ]
    keys = [v.dedupe_key for v in first]
    assert len(set(keys)) == 3
    assert keys == [v.dedupe_key for v in second]
