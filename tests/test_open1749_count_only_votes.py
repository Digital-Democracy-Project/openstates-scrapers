"""OPEN-1749: the shared count-only vote helper (scrapers/utils/votes.py) and Virginia's use of it.

The HB 728 rows are the real LIS shape (prod's probe read, 2026-12-17): 11 entries, of which the Senate's
30-9 vote 299926 (IsVoice False, PassFail "P", VoteTally "(30-Y 9-N 0-A)", no members) is the one that was dropped.
"""
import datetime
import json
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from utils.votes import count_only_vote  # noqa: E402
from va import Virginia  # noqa: E402
from va.bills import VaBillScraper, parse_vote_tally  # noqa: E402

D = datetime.date(2026, 3, 2)


def bill(identifier="HB 728"):
    return Bill(identifier, "2026", "t", chamber="lower", classification="bill")


def make(**kw):
    args = dict(bill=bill(), chamber="upper", start_date=D, yes=30, no=9, result="pass")
    args.update(kw)
    return count_only_vote(**args)


# ---- the helper's rules ----


def test_the_event_has_counts_and_no_names():
    v = make()
    assert v.votes == []
    assert {c["option"]: c["value"] for c in v.counts} == {"yes": 30, "no": 9}
    assert v.extras["ddp_count_only"] is True
    assert v.result == "pass"


@pytest.mark.parametrize("text", ["Passage", "passage", "Read third time and passed"])
def test_never_tagged_passage(text):
    assert make(text=text).motion_classification == []


def test_committee_is_the_only_tag_and_it_is_not_passage():
    assert make(committee=True).motion_classification == ["committee-passage"]


@pytest.mark.parametrize("chamber", [None, "legislature", "committee", "", "Upper"])
def test_the_chamber_is_forced_to_lower_or_upper(chamber):
    assert make(chamber=chamber) is None


@pytest.mark.parametrize("chamber", ["lower", "upper"])
def test_lower_and_upper_are_kept(chamber):
    assert make(chamber=chamber).organization == ('~{"classification": "%s"}' % chamber)


@pytest.mark.parametrize("text", [None, "", "   "])
def test_the_text_is_never_empty(text):
    assert make(text=text).motion_text == "Vote (count only): 30 yes, 9 no"


@pytest.mark.parametrize(
    "text",
    [
        "Passed by voice vote",
        "Bill passed by unanimous consent",
        "Amendment agreed to without objection, passed",
        "VOICE  VOTE passed",
        "Passed without objection",
        "Passed by voice-vote",
        "Adopted by unanimous-consent",
        "Passed by voice vote (Voice Vote)",
    ],
)
def test_voice_vote_wording_is_replaced_by_the_neutral_text(text):
    assert make(text=text).motion_text == "Vote (count only): 30 yes, 9 no"


def test_ordinary_source_text_is_kept():
    assert make(text="Passed Senate  with amendment").motion_text == (
        "Passed Senate with amendment"
    )


@pytest.mark.parametrize("d", [None, ""])
def test_a_start_date_is_required(d):
    assert make(start_date=d) is None


@pytest.mark.parametrize("r", [None, "", "Passed", "yes"])
def test_a_pass_or_fail_from_the_source_is_required(r):
    assert make(result=r) is None


def test_yes_and_no_are_required():
    assert make(yes=None) is None
    assert make(no=None) is None


def test_the_key_is_stable_and_separates_the_counts_the_day_and_the_occurrence():
    assert make().dedupe_key == make().dedupe_key
    keys = {
        make().dedupe_key,
        make(yes=31).dedupe_key,
        make(start_date=datetime.date(2026, 3, 3)).dedupe_key,
        make(chamber="lower").dedupe_key,
        make(occurrence=2).dedupe_key,
        make(bill=bill("HB 729")).dedupe_key,
    }
    assert len(keys) == 6


def test_the_sources_own_key_wins_and_the_key_is_capped():
    assert make(source_key="299926-HB 728").dedupe_key == "299926-HB 728"
    assert len(make(source_key="x" * 900).dedupe_key) == 500
    assert len(make(text="y" * 900).dedupe_key) <= 500


# ---- Virginia ----


def lis_row(vote_id, when, *, voice, pass_fail, tally, members=(), action=None):
    return {
        "VoteID": vote_id,
        "BatchNumber": None,
        "IsVoice": voice,
        "PassFail": pass_fail,
        "VoteTally": tally,
        "VoteDate": when,
        "ChamberCode": "S",
        "CommitteeName": None,
        "Description": None,
        "LegislationActionDescription": action,
        "VoteActionDescription": None,
        "VoteMember": [
            {"ResponseCode": c, "MemberDisplayName": f"M{vote_id}{i}"}
            for i, c in enumerate(members)
        ],
    }


def run(monkeypatch, rows):
    scraper = VaBillScraper(Virginia(), "/tmp/")
    scraper.session_code = "20261"
    fake = mock.Mock(content=json.dumps({"Votes": rows}).encode())
    monkeypatch.setattr(VaBillScraper, "get", mock.Mock(return_value=fake))
    return list(scraper.add_votes(bill(), "id"))


def hb728_rows():
    """Eleven entries, as LIS returned them; only 299926 has a tally and no names."""
    rows = [
        lis_row(
            "299926",
            "2026-03-02T14:20:00",
            voice=False,
            pass_fail="P",
            tally="(30-Y 9-N 0-A)",
        ),
        lis_row(
            "299884",
            "2026-03-02T13:55:00",
            voice=True,
            pass_fail=None,
            tally="(Voice Vote)",
        ),
        lis_row(
            "299599",
            "2026-02-27T12:29:00",
            voice=True,
            pass_fail=None,
            tally=None,
        ),
        lis_row(
            "299885",
            "2026-03-02T13:56:00",
            voice=False,
            pass_fail="P",
            tally="(33-Y 7-N 0-A)",
            members=["Y"] * 33 + ["N"] * 7,
        ),
        lis_row(
            "299925",
            "2026-03-02T14:10:00",
            voice=False,
            pass_fail="P",
            tally="(21-Y 18-N 0-A)",
            members=["Y"] * 21 + ["N"] * 18,
        ),
    ]
    for i in range(6):  # the same rows LIS repeats in this list
        rows.append(dict(rows[i % 5]))
    return rows


def test_hb728_only_the_30_9_vote_becomes_a_count_only_event(monkeypatch):
    votes = run(monkeypatch, hb728_rows())
    assert sorted(v.identifier for v in votes) == ["299885", "299925", "299926"]
    (c,) = [
        v for v in votes if v.identifier == "299926" or v.extras.get("ddp_count_only")
    ]
    assert c.extras["ddp_count_only"] is True
    assert c.votes == []
    assert {x["option"]: x["value"] for x in c.counts} == {
        "yes": 30,
        "no": 9,
        "abstain": 0,
    }
    assert c.result == "pass"
    assert c.motion_classification == []
    assert c.motion_text == "Vote (count only): 30 yes, 9 no"
    assert c.organization == '~{"classification": "upper"}'
    assert c.start_date == datetime.date(2026, 3, 2)
    assert c.extras["senate-rollcall-num"] == "142000"
    assert c.sources[0]["url"].endswith("/HB 728/20261/299926")


def test_the_count_only_event_has_the_key_a_full_vote_would_have(monkeypatch):
    """A later LIS fix that adds the members gives the same key, so the full vote replaces this one."""
    (c,) = run(monkeypatch, hb728_rows()[:1])
    full = run(
        monkeypatch,
        [
            lis_row(
                "299926",
                "2026-03-02T14:20:00",
                voice=False,
                pass_fail="P",
                tally="(30-Y 9-N 0-A)",
                members=["Y"] * 30 + ["N"] * 9,
            )
        ],
    )[0]
    assert c.dedupe_key == full.dedupe_key == "299926-HB 728"


def test_the_existing_full_votes_are_unchanged(monkeypatch):
    votes = {v.identifier: v for v in run(monkeypatch, hb728_rows())}
    for vid, y, n in (("299885", 33, 7), ("299925", 21, 18)):
        v = votes[vid]
        assert "ddp_count_only" not in v.extras
        assert len(v.votes) == y + n
        assert {x["option"]: x["value"] for x in v.counts}["yes"] == y


def test_a_failed_vote_gets_result_fail(monkeypatch):
    (c,) = run(
        monkeypatch,
        [
            lis_row(
                "1",
                "2026-03-02T10:00:00",
                voice=False,
                pass_fail="F",
                tally="(18-Y 22-N 0-A)",
            )
        ],
    )
    assert c.result == "fail"


@pytest.mark.parametrize("tally", ["(30-Y 9-N)", "30-Y 9-N 0-A)", "(30-Y 9-N 2-A)"])
def test_the_tally_forms_seen_in_va_are_read(monkeypatch, tally):
    (c,) = run(
        monkeypatch,
        [lis_row("1", "2026-03-02T10:00:00", voice=False, pass_fail="P", tally=tally)],
    )
    assert {x["option"]: x["value"] for x in c.counts}["yes"] == 30


@pytest.mark.parametrize(
    "kw",
    [
        dict(voice=False, pass_fail=None, tally="(30-Y 9-N 0-A)"),  # no pass/fail
        dict(voice=False, pass_fail="X", tally="(30-Y 9-N 0-A)"),  # neither P nor F
        dict(voice=False, pass_fail="P", tally="(Voice Vote)"),  # unreadable
        dict(voice=False, pass_fail="P", tally=None),
        dict(voice=False, pass_fail="P", tally="(Y 9-N)"),
        dict(voice=True, pass_fail="P", tally="(30-Y 9-N 0-A)"),  # a voice vote
        dict(voice=None, pass_fail="P", tally="(30-Y 9-N 0-A)"),
    ],
)
def test_look_alikes_stay_skipped(monkeypatch, kw):
    assert run(monkeypatch, [lis_row("1", "2026-03-02T10:00:00", **kw)]) == []


def test_a_vote_with_members_and_a_tally_stays_a_full_vote(monkeypatch):
    (v,) = run(
        monkeypatch,
        [
            lis_row(
                "1",
                "2026-03-02T10:00:00",
                voice=False,
                pass_fail="P",
                tally="(3-Y 1-N 0-A)",
                members=["Y", "Y", "Y", "N"],
            )
        ],
    )
    assert "ddp_count_only" not in v.extras
    assert len(v.votes) == 4


def test_the_source_text_is_kept_unless_it_says_voice_vote(monkeypatch):
    (a,) = run(
        monkeypatch,
        [
            lis_row(
                "1",
                "2026-03-02T10:00:00",
                voice=False,
                pass_fail="P",
                tally="(30-Y 9-N 0-A)",
                action="Passed Senate (30-Y 9-N 0-A)",
            )
        ],
    )
    assert a.motion_text == "Passed Senate (30-Y 9-N 0-A)"
    assert a.motion_classification == []
    (b,) = run(
        monkeypatch,
        [
            lis_row(
                "1",
                "2026-03-02T10:00:00",
                voice=False,
                pass_fail="P",
                tally="(30-Y 9-N 0-A)",
                action="Passed by voice vote",
            )
        ],
    )
    assert b.motion_text == "Vote (count only): 30 yes, 9 no"


def test_parse_vote_tally():
    assert parse_vote_tally("(30-Y 9-N 0-A)") == (30, 9, 0)
    assert parse_vote_tally("(Voice Vote)") is None
    assert parse_vote_tally(None) is None


# ---- BROKER-891: never an all-zero tally; never a voice vote ----


def test_an_all_zero_tally_is_never_built():
    assert make(yes=0, no=0) is None
    assert make(yes=0, no=0, abstain=0, other=0) is None


def test_one_non_zero_count_is_enough():
    v = make(yes=0, no=40, result="fail")
    assert v.votes == []
    assert {c["option"]: c["value"] for c in v.counts}["no"] == 40


def test_va_all_zero_tally_yields_nothing(monkeypatch):
    rows = [
        lis_row(
            "1",
            "2026-03-02T10:00:00",
            voice=False,
            pass_fail="P",
            tally="(0-Y 0-N 0-A)",
        )
    ]
    assert run(monkeypatch, rows) == []


def test_va_one_non_zero_count_is_emitted(monkeypatch):
    rows = [
        lis_row(
            "1",
            "2026-03-12T10:00:00",
            voice=False,
            pass_fail="F",
            tally="(0-Y 40-N 0-A)",
        )
    ]
    (c,) = run(monkeypatch, rows)
    assert c.votes == []
    assert {x["option"]: x["value"] for x in c.counts}["no"] == 40


@pytest.mark.parametrize("tally", ["(Voice Vote)", "(30-Y 9-N 0-A)"])
def test_va_voice_votes_are_never_built(monkeypatch, tally):
    rows = [lis_row("1", "2026-03-02T10:00:00", voice=True, pass_fail="P", tally=tally)]
    assert run(monkeypatch, rows) == []
