"""OPEN-1564: a D.C. Council roll call is attached to the Council even when its action text names the Mayor.

The stored event that showed it: B 26-0614, 2026-03-31, "Override of Mayor's Veto", 13 council members, filed under the
Office of the Governor so none of the voters resolved. The bill below is the real B26-0003 answer of
tests/fixtures/dc_open1145 with one action added in the same shape the API gives its votes (the veto-override
wording and member names are those of the stored event).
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


LEGISLATURE = '~{"classification": "legislature"}'


class _Resp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._p


def _run(extra_action):
    bill = copy.deepcopy(BILL)
    bill["details"]["actions"].append(extra_action)
    s = DCBillScraper.__new__(DCBillScraper)
    s.post = lambda url, headers=None: _Resp(
        [bill["bulk_row"]] if "BulkData/1/" in url else []
    )
    s.get = lambda url, headers=None: _Resp(bill["details"])
    return list(s.scrape(session="26"))


def _action(text):
    return {
        "action": text,
        "actionDate": "2026-03-31T00:00:00",
        "attachment": None,
        "voteDetails": {
            "voteType": "Roll Call",
            "voteResult": "Approved",
            "votes": [
                {"councilMember": "Charles Allen", "vote": "Yes"},
                {"councilMember": "Phil Mendelson", "vote": "Yes"},
            ],
        },
    }


def _vote(objs, motion):
    return next(
        o for o in objs if hasattr(o, "motion_text") and o.motion_text == motion
    )


def test_a_veto_override_roll_call_is_a_council_vote():
    objs = _run(_action("Override of Mayor's Veto"))
    assert _vote(objs, "Override of Mayor's Veto").organization == LEGISLATURE


def test_an_ordinary_roll_call_stays_a_council_vote():
    objs = _run(_action("Final Reading Again"))
    assert _vote(objs, "Final Reading Again").organization == LEGISLATURE
