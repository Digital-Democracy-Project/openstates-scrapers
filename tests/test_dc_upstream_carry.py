"""OPEN-1459: the three upstream openstates-scrapers D.C. fixes carried into the fork.

Upstream b9eef2164 (#5941): a bill's co-sponsors were each written with the LAST INTRODUCER's name and
primary=True; now each carries its own memberName and primary=False.
Upstream 1ed94ab65 (#5955): LIMS spells the signed act "/Signed_Act/" in its URLs, so "SignedAct" never
matched; a signed act is now a version. An attachment that is not a version no longer takes the previous
attachment's label (doc_type is reset to the action name for every action).
Upstream 858acccf2: the 27th Council Period (2027-2028) is a known session.

The bill is the real B26-0003 of tests/fixtures/dc_open1145 (as the LIMS API returned it) with two
introducers, two co-sponsors and two extra attachments added: no saved LIMS answer carries co-sponsors.
"""
import copy
import json
import os
import sys

os.environ.setdefault("DC_API_KEY", "test-not-a-key")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from dc import DistrictOfColumbia  # noqa: E402
from dc.bills import DCBillScraper  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "dc_open1145")
with open(os.path.join(FIX, "B26-0003.json")) as fh:
    BILL = json.load(fh)

BASE = "https://lims.dccouncil.gov/downloads/LIMS/56822/"
SIGNED = BASE + "Signed_Act/B26-0003-Signed_Act.pdf?Id=1"
FISCAL = BASE + "Meeting2/FiscalImpact/B26-0003-FIS.pdf?Id=2"


class _Resp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._p


def _details():
    d = copy.deepcopy(BILL["details"])
    d["introducers"] = [
        {"memberName": "Introducer One", "memberTitle": "Councilmember"},
        {"memberName": "Introducer Two", "memberTitle": "Councilmember"},
    ]
    d["coSponsors"] = [
        {"memberName": "Cosponsor A", "memberTitle": "Councilmember"},
        {"memberName": "Cosponsor B", "memberTitle": "Councilmember"},
    ]
    template = d["actions"][0]
    for name, url in (("Fiscal Impact Statement", FISCAL), ("Signed by Mayor", SIGNED)):
        act = copy.deepcopy(template)
        act.update(action=name, attachment=url, voteDetails=None)
        d["actions"].append(act)
    return d


def _bill():
    s = DCBillScraper.__new__(DCBillScraper)
    details = _details()

    def post(url, headers=None):
        return _Resp([BILL["bulk_row"]] if "BulkData/1/" in url else [])

    def get(url, headers=None):
        return _Resp(details)

    s.post, s.get = post, get
    return [o for o in s.scrape(session="26") if hasattr(o, "sponsorships")][0]


def test_cosponsors_are_their_own_names_and_not_primary():
    sponsors = [
        (x["name"], x["classification"], x["primary"]) for x in _bill().sponsorships
    ]
    assert ("Cosponsor A", "cosponsor", False) in sponsors
    assert ("Cosponsor B", "cosponsor", False) in sponsors
    # the introducers stay primary sponsors and are not repeated as co-sponsors
    assert [n for n, c, _ in sponsors if c == "cosponsor"] == [
        "Cosponsor A",
        "Cosponsor B",
    ]
    assert ("Introducer Two", "primary", True) in sponsors


def test_a_signed_act_is_a_version_and_a_plain_attachment_is_not():
    bill = _bill()
    # versions with the same note share one entry, so look at every link
    versions = {link["url"]: v["note"] for v in bill.versions for link in v["links"]}
    assert versions[SIGNED] == "Signed Act"
    assert FISCAL not in versions
    docs = {d["links"][0]["url"]: d["note"] for d in bill.documents}
    # keeps its own label, not the previous attachment's ("Engrossment")
    assert docs[FISCAL] == "Fiscal Impact Statement"


def test_the_27th_council_period_is_a_known_session():
    ids = [s["identifier"] for s in DistrictOfColumbia.legislative_sessions]
    assert "27" in ids
