"""OPEN-1761: every D.C. vote event carries a `dedupe_key` (session + bill number + action + result), so the coverage
vote-key gate can read the stored side (0 of 1,975 stored votes carried one).

The key must be unique across every session and bill in the jurisdiction: core's vote importer matches a vote that has a
`dedupe_key` on that key alone (PRIMITIVES.md, OPEN-252). The bill is one real D.C. bill (B 26-0003, the bulk-list row and
the details answer as the LIMS API returned them, tests/fixtures/dc_open1145/B26-0003.json).
"""
import copy
import json
import os
import sys

os.environ.setdefault("DC_API_KEY", "test-not-a-key")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from dc.bills import DCBillScraper  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "dc_open1145")
with open(os.path.join(FIX, "B26-0003.json")) as fh:
    BILL = json.load(fh)


class _Resp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._p


def _votes(number="B26-0003", session="26", actions=None):
    s = DCBillScraper.__new__(DCBillScraper)
    row = dict(BILL["bulk_row"], legislationNumber=number)
    details = copy.deepcopy(BILL["details"])
    if actions is not None:
        details["actions"] = actions
    s.post = lambda url, headers=None: _Resp(
        {"1": [row]}.get(url.split("BulkData/")[1].split("/")[0], [])
    )
    s.get = lambda url, headers=None: _Resp(details)
    return [v for v in s.scrape(session=session) if hasattr(v, "motion_text")]


def _vote_actions():
    return [a for a in BILL["details"]["actions"] if a["voteDetails"]]


def test_every_vote_carries_a_key_made_of_the_session_and_its_identifier():
    votes = _votes()
    assert len(votes) >= 2
    for v in votes:
        assert v.dedupe_key == f"26#{v.identifier}"
    # the real shape, e.g. "26#B26-0003-Final Reading, CC -Approved"
    assert any(v.dedupe_key.startswith("26#B26-0003-Final Reading") for v in votes), [
        v.dedupe_key for v in votes
    ]


def test_keys_are_distinct_for_two_votes_of_one_bill():
    keys = [v.dedupe_key for v in _votes()]
    assert len(keys) == len(set(keys))


def test_the_same_vote_on_another_bill_or_in_another_session_gets_another_key():
    here = {v.dedupe_key for v in _votes("B26-0003")}
    other_bill = {v.dedupe_key for v in _votes("B26-0004")}
    later_session = {v.dedupe_key for v in _votes("B26-0003", session="27")}
    assert not here & other_bill
    assert not here & later_session


def test_a_repeated_vote_of_one_bill_is_still_kept_once_and_keeps_its_key():
    # the scraper already skipped a second vote with the same bill, action and result; the key does not change that
    action = _vote_actions()[0]
    twice = _votes(actions=[copy.deepcopy(action), copy.deepcopy(action)])
    assert len(twice) == 1
    assert twice[0].dedupe_key == f"26#{twice[0].identifier}"


def test_two_votes_of_one_action_with_different_results_get_different_keys():
    action = _vote_actions()[0]
    other = copy.deepcopy(action)
    # one of the words the scraper reads as a result (`_vote_statuses`)
    other["voteDetails"]["voteResult"] = (
        "Disapproved"
        if action["voteDetails"]["voteResult"].lower() != "disapproved"
        else "Approved"
    )
    votes = _votes(actions=[copy.deepcopy(action), other])
    assert len(votes) == 2
    assert votes[0].dedupe_key != votes[1].dedupe_key
