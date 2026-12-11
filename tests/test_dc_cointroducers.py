"""OPEN-1580: D.C. co-sponsors from v2 LegislationDetails `coIntroducers` (plus `coSponsors`).

Fixture tests/fixtures/dc_open1580/B26-0020.json: the recorded B26-0003 answer with the sponsor keys set to
what the saved v2 answer for B26-0020 holds (introducers 1, coIntroducers 11, coSponsors 1; entry keys
memberName + memberTitle). No live call.
"""
import copy
import json
import os
import sys

os.environ.setdefault("DC_API_KEY", "test-not-a-key")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from dc.bills import DCBillScraper  # noqa: E402

HERE = os.path.dirname(__file__)
with open(os.path.join(HERE, "fixtures", "dc_open1580", "B26-0020.json")) as fh:
    BILL = json.load(fh)
with open(os.path.join(HERE, "fixtures", "dc_open1145", "B26-0003.json")) as fh:
    OTHER = json.load(fh)  # saved bill whose coIntroducers is null

ELEVEN = [e["memberName"] for e in BILL["details"]["coIntroducers"]]


class _Resp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._p


def _run(bill):
    calls = []

    def get(url, headers=None):
        calls.append(url)
        return _Resp(bill["details"])

    s = DCBillScraper.__new__(DCBillScraper)
    s.post = lambda url, headers=None: _Resp(
        [bill["bulk_row"]] if "BulkData/1/" in url else []
    )
    s.get = get
    s.warning = lambda *a, **k: None
    objs = list(s.scrape(session="26"))
    b = next(o for o in objs if o.__class__.__name__ == "Bill")
    return b.sponsorships, calls


def _co(spons):
    return [s["name"] for s in spons if s["classification"] == "cosponsor"]


def test_twelve_cosponsors_not_primary_and_introducer_primary():
    spons, _ = _run(BILL)
    assert sorted(_co(spons)) == sorted(ELEVEN + ["Felder, Wendell"])
    assert len(ELEVEN) == 11
    assert all(not s["primary"] for s in spons if s["classification"] == "cosponsor")
    assert [s["name"] for s in spons if s["primary"]] == ["McDuffie, Kenyan R."]


def test_names_already_added_are_not_doubled():
    b = copy.deepcopy(BILL)
    b["details"]["coIntroducers"] += [
        {"memberName": "Felder, Wendell"},
        {"memberName": "McDuffie, Kenyan R."},
        {"memberName": "Allen, Charles"},
    ]
    spons, _ = _run(b)
    assert len(_co(spons)) == 12 and len(set(_co(spons))) == 12
    assert [s["name"] for s in spons if s["primary"]] == ["McDuffie, Kenyan R."]


def test_null_missing_empty_or_odd_cointroducers_tolerated():
    for value in (None, [], "x", "MISSING"):
        b = copy.deepcopy(OTHER)
        if value == "MISSING":
            b["details"].pop("coIntroducers", None)
        else:
            b["details"]["coIntroducers"] = value
        spons, _ = _run(b)
        assert _co(spons) == []
        assert len(spons) == 1


def test_one_request_per_bill():
    _, calls = _run(BILL)
    assert len(calls) == 1 and "LegislationDetails/" in calls[0]
