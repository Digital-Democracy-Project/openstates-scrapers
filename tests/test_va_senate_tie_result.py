"""OPEN-1078: a tied Senate floor vote takes its result from the legislature's own wording.

LIS lists the 40 senators and never the Lieutenant Governor's tie-breaking vote, so add_votes() stored result "fail" for
every tie (yes is not greater than no). Nine stored 2026 votes were Senate floor ties whose action says the Senate passed
or agreed to the measure, and the bills went on. The texts below are those nine, read from the Mac replica copy on
2026-12-15, and the eleven other stored ties (committee and subcommittee votes), which stay "fail".

Not read: the LIS vote page. That the Lieutenant Governor broke each tie is INFERRED; only SB 191's own text says
"Chair: Yea".
"""
import json
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from va import Virginia  # noqa: E402
from va.bills import VaBillScraper, tie_result  # noqa: E402

NINE_TIES = [
    ("HB 1093", 20, "Passed Senate with amendment (20-Y 20-N 0-A)"),
    ("HB 1385", 20, "Passed Senate with substitute (20-Y 20-N 0-A)"),
    ("HB 41", 20, "Passed Senate (20-Y 20-N 0-A)"),
    ("HB 86", 20, "Passed Senate (20-Y 20-N 0-A)"),
    ("SB 109", 20, "House substitute agreed to by Senate (20-Y 20-N 0-A)"),
    ("SB 191", 20, "Read third time and passed Senate (20-Y 20-N 0-A, Chair: Yea)"),
    ("SB 327", 20, "House substitute agreed to by Senate (20-Y 20-N 0-A)"),
    ("HB 505", 19, "Senate concurred in Governor's recommendation (19-Y 19-N 0-A)"),
    ("SB 347", 18, "Senate concurred in Governor's recommendation (18-Y 18-N 0-A)"),
]

OTHER_TIES = [
    # real stored wordings that only mention an earlier agreement (not tied there; a tie would not be a passage)
    ("upper", 20, "Reconsideration of Defeated action agreed to by Senate (20-Y 20-N 0-A)"),
    ("upper", 20, "Reconsider receding from amendment agreed to by Senate (20-Y 20-N 0-A)"),
    ("upper", 20, "Reconsideration of House substitute agreed to by Senate (20-Y 20-N 0-A)"),
    ("upper", 20, "Reconsideration of Senate passage agreed to by Senate (20-Y 20-N 0-A)"),
    ("lower", 4, "Subcommittee failed to recommend laying on the table (4-Y 4-N)"),
    ("lower", 4, "Subcommittee failed to recommend reporting (4-Y 4-N)"),
    ("upper", 7, "Failed to report (defeated) in General Laws and Technology (7-Y 7-N 1-A)"),
    ("upper", 7, "Failed to report from Local Government with amendments (7-Y 7-N 1-A)"),
    ("upper", 7, "Failed to report from Privileges and Elections with substitute (7-Y 7-N 1-A)"),
]  # fmt: skip


def vote_row(chamber_code, yes, no, text):
    members = [{"ResponseCode": "Y", "MemberDisplayName": f"Y{n}"} for n in range(yes)]
    members += [{"ResponseCode": "N", "MemberDisplayName": f"N{n}"} for n in range(no)]
    return {
        "VoteID": "SV1",
        "BatchNumber": None,
        "PassFail": "P",
        "IsVoice": False,
        "VoteDate": "2026-03-02T12:00:00",
        "LegislationActionDescription": text,
        "VoteActionDescription": None,
        "ChamberCode": chamber_code,
        "VoteMember": members,
    }


def result_of(monkeypatch, chamber_code, yes, no, text):
    from openstates.scrape import Bill

    scraper = VaBillScraper(Virginia(), "/tmp/")
    scraper.session_code = "20261"
    response = mock.Mock(
        content=json.dumps({"Votes": [vote_row(chamber_code, yes, no, text)]}).encode()
    )
    monkeypatch.setattr(VaBillScraper, "get", mock.Mock(return_value=response))
    (vote,) = scraper.add_votes(
        Bill("SB191", "2026", "t", chamber="upper", classification="bill"), "id"
    )
    return vote.result


@pytest.mark.parametrize("bill,each,text", NINE_TIES)
def test_the_nine_senate_floor_ties_that_passed_are_pass(monkeypatch, bill, each, text):
    assert result_of(monkeypatch, "S", each, each, text) == "pass"


@pytest.mark.parametrize("chamber,each,text", OTHER_TIES)
def test_committee_and_subcommittee_ties_stay_fail(monkeypatch, chamber, each, text):
    code = "S" if chamber == "upper" else "H"
    assert result_of(monkeypatch, code, each, each, text) == "fail"


def test_a_house_tie_is_unchanged(monkeypatch):
    # no stored House floor tie exists; the rule is the Senate's (Lieutenant Governor) and does not reach the House
    assert result_of(monkeypatch, "H", 50, 50, "Passed House (50-Y 50-N 0-A)") == "fail"


def test_a_senate_tie_whose_wording_is_not_a_passage_stays_fail(monkeypatch):
    assert (
        result_of(
            monkeypatch,
            "S",
            20,
            20,
            "Senate rejected Governor's recommendation (20-Y 20-N 0-A)",
        )
        == "fail"
    )


def test_untied_senate_votes_are_unchanged(monkeypatch):
    assert (
        result_of(monkeypatch, "S", 21, 20, "Passed Senate (21-Y 20-N 0-A)") == "pass"
    )
    assert (
        result_of(monkeypatch, "S", 20, 21, "Passed Senate (20-Y 21-N 0-A)") == "fail"
    )


def test_tie_result_reads_only_the_wording():
    assert tie_result("upper", "Passed Senate (20-Y 20-N 0-A)") == "pass"
    assert tie_result("upper", None) == "fail"
    assert tie_result("lower", "Passed Senate (20-Y 20-N 0-A)") == "fail"
