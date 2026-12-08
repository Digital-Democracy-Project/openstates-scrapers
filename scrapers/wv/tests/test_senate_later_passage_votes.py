"""
OPEN-1398: the Senate's later passage roll calls ("Senate receded and passed", "Senate amended House amendment and
passed bill", "Senate reconsidered [action] and passed bill") are linked from the action row like "Passed Senate" but
were not read, so 16 actions on 13 bills (WV 2026) had no vote event.
Pages: real wvlegislature.gov bill pages (SB 4, SB 182, HB 4995, 2026) and the `pdftotext -layout` text of five roll
calls, all read 2026-12-08. No request is made by the tests.
"""
from .test_senate_concurrence_votes import _counts, _votes

TEXTS = {
    "03-13-0592.pdf": "senate_vote_2026_03-13-0592.txt",
    "03-14-0691.pdf": "senate_vote_2026_03-14-0691.txt",
    "03-14-0682.pdf": "senate_vote_2026_03-14-0682.txt",
    "03-14-0690.pdf": "senate_vote_2026_03-14-0690.txt",
    "03-13-0552.pdf": "senate_vote_2026_03-13-0552.txt",
}


def _by_roll(page, bill_id):
    votes = _votes(page, bill_id, TEXTS)
    return {v.sources[0]["url"].rsplit("-", 1)[1][:4]: v for v in votes}


def test_sb4_amended_house_amendment_and_receded_are_read():
    votes = _by_roll("bill_2026_SB4_senate_recede_amend.html", "SB 4")
    assert sorted(votes) == ["0592", "0691"]
    amended, receded = votes["0592"], votes["0691"]
    assert amended.motion_text == "Concur as amended and pass"
    assert amended.start_date == "2026-03-13"
    assert _counts(amended) == {"yes": 31, "no": 2, "absent": 1}
    assert receded.motion_text == "Recede and pass"
    assert receded.start_date == "2026-03-14"
    assert _counts(receded) == {"yes": 32, "no": 2, "absent": 0}
    for v in votes.values():
        assert v.motion_classification == ["passage"]
        assert v.result == "pass"
        assert "upper" in str(v.organization)


def test_sb182_amended_and_reconsidered_passage_are_both_read():
    votes = _by_roll("bill_2026_SB182_senate_amend_reconsider.html", "SB 182")
    assert sorted(votes) == ["0682", "0690"]
    assert votes["0682"].motion_text == "Concur as amended and pass"
    assert votes["0690"].motion_text == "Reconsider and pass"
    assert _counts(votes["0690"]) == {"yes": 29, "no": 5, "absent": 0}
    assert votes["0690"].motion_classification == ["passage"]
    assert len(votes["0690"].votes) == 34


def test_hb4995_reconsidered_and_passed_bill_is_read():
    # this form has no "action" in it; the PDF ends "3rd Reading / Reconsideration"
    votes = _by_roll("bill_2026_HB4995_senate_reconsider.html", "HB 4995")
    assert list(votes) == ["0552"]
    assert votes["0552"].motion_text == "Reconsider and pass"
    assert _counts(votes["0552"]) == {"yes": 34, "no": 0, "absent": 0}
    assert votes["0552"].motion_classification == ["passage"]
