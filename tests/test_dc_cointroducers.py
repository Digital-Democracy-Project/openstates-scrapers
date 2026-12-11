"""OPEN-1580: D.C. co-introducers the v2 LegislationDetails call omits come from the public Search endpoint.

Real shape: tests/fixtures/dc_open1580/B26-0020-introducerSummary.json is the saved `introducerSummary` of the
public page's own answer for B26-0020 (1 introducer, 11 'Co-Introduced by', 1 'Co-Sponsored by'). No live call.
"""
import copy
import json
import os
import sys

os.environ.setdefault("DC_API_KEY", "test-not-a-key")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from dc.bills import DCBillScraper, parse_search_cosponsors  # noqa: E402

HERE = os.path.dirname(__file__)
with open(os.path.join(HERE, "fixtures", "dc_open1145", "B26-0003.json")) as fh:
    BILL = json.load(fh)
with open(
    os.path.join(HERE, "fixtures", "dc_open1580", "B26-0020-introducerSummary.json")
) as fh:
    SEARCH = json.load(fh)

ELEVEN = [
    "Allen, Charles",
    "Lewis George, Janeese",
    "White, Trayon Sr.",
    "Pinto, Brooke",
    "White, Robert C. Jr.",
    "Bonds, Anita",
    "Parker, Zachary",
    "Henderson, Christina",
    "Frumin, Matthew",
    "Nadeau, Brianne K.",
    "Mendelson, Phil",
]


class _Resp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._p


def _run(search, v2_introducer="McDuffie, Kenyan R.", v2_co=("Felder, Wendell",)):
    bill = copy.deepcopy(BILL)
    bill["details"]["introducers"] = [{"memberName": v2_introducer}]
    bill["details"]["coSponsors"] = [{"memberName": n} for n in v2_co]
    calls = []

    def get(url, headers=None):
        calls.append((url, headers))
        if "Search/GetLegislationDetails" in url:
            if isinstance(search, Exception):
                raise search
            return _Resp(search)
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


def test_parse_reads_link_texts_of_both_labels_in_page_order():
    assert parse_search_cosponsors(SEARCH) == [
        "Allen",
        "Lewis George",
        "T. White",
        "Pinto",
        "R. White",
        "Bonds",
        "Parker",
        "Henderson",
        "Frumin",
        "Nadeau",
        "Mendelson",
        "Felder",
    ]


def test_all_twelve_become_cosponsors_once_felder_not_doubled():
    spons, _ = _run(SEARCH)
    co = [s["name"] for s in spons if s["classification"] == "cosponsor"]
    assert sorted(co) == sorted(ELEVEN + ["Felder, Wendell"])
    assert all(not s["primary"] for s in spons if s["classification"] == "cosponsor")
    assert [s["name"] for s in spons if s["primary"]] == ["McDuffie, Kenyan R."]


def test_search_call_sends_no_authorization_header():
    _, calls = _run(SEARCH)
    search = [c for c in calls if "Search/GetLegislationDetails/" in c[0]]
    assert len(search) == 1 and search[0][1] is None


def test_search_failure_keeps_the_bill_and_its_v2_sponsors():
    spons, _ = _run(RuntimeError("500"))
    assert [s["name"] for s in spons] == ["McDuffie, Kenyan R.", "Felder, Wendell"]


def test_unknown_member_text_is_skipped_not_fatal():
    odd = copy.deepcopy(SEARCH)
    odd["introducerSummary"]["summaryDataList"][1][
        "content"
    ] = 'Councilmember <a href="/introducerDetail/1/25">Somebody</a>'
    spons, _ = _run(odd)
    assert [s["name"] for s in spons] == ["McDuffie, Kenyan R.", "Felder, Wendell"]


def test_answer_without_summary_adds_nothing():
    spons, _ = _run({})
    assert len(spons) == 2
