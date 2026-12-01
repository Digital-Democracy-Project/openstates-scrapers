"""OPEN-1188: an Oregon run given start= asks the OData API only for the measures with anything new since a day before it.

Measured 2026-12-01 on api.oregonlegislature.gov: a measure's own ModifiedDate does not follow its actions (1,236 of 1,770
measures sampled in the 2025 session had a last action dated after their ModifiedDate; SB 1 was last modified 2025-03-24 and
last acted on 2025-06-27), so the filter also asks for history actions, documents, sponsors and agenda items. The real server
accepted the filter (HTTP 200) through the scraper's own client and returned SB 1 for a cutoff of 2025-06-26.
"""
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import importlib  # noqa: E402

from openstates.exceptions import EmptyScrape  # noqa: E402

or_bills = importlib.import_module("or.bills")
or_client = importlib.import_module("or.apiclient")

MEASURE = {
    "MeasurePrefix": "HB",
    "MeasureNumber": 4070,
    "RelatingTo": "Behavioral health",
    "MeasureSummary": None,
    "MeasureSponsors": [],
    "MeasureDocuments": [],
    "CommitteeAgendaItems": [],
    "MeasureHistoryActions": [],
}


class Client:
    def __init__(self, changed=(MEASURE,)):
        self.calls = []
        self.changed = list(changed)

    def get(self, name, **kwargs):
        self.calls.append((name, kwargs))
        if name == "measures_changed":
            return list(self.changed)
        return [MEASURE] if name == "measures" else []


def scraper(monkeypatch, client):
    monkeypatch.setattr(or_bills, "index_legislators", lambda s, k: {})
    s = or_bills.ORBillScraper(jurisdiction="x", datadir="/tmp")
    s.api_client = client
    s.warnings = []
    s.warning = lambda m, *a: s.warnings.append(m % a)
    s.info = lambda *a, **k: None
    return s


def run(s, **kw):
    # scrape() builds its own client: put ours back after it does
    client = s.api_client
    real = or_bills.OregonLegislatorODataClient
    or_bills.OregonLegislatorODataClient = lambda scraper: client
    try:
        return list(s.scrape(session="2026R1", **kw))
    finally:
        or_bills.OregonLegislatorODataClient = real


def test_the_filter_names_every_thing_that_can_change():
    since = datetime.datetime(2026, 11, 30, 8, 5, 3, 999)
    assert or_client.changed_filter(since) == (
        "ModifiedDate gt datetime'2026-11-30T08:05:03'"
        " or MeasureHistoryActions/any(a: a/ActionDate gt datetime'2026-11-30T08:05:03'"
        " or a/CreatedDate gt datetime'2026-11-30T08:05:03')"
        " or MeasureDocuments/any(d: d/CreatedDate gt datetime'2026-11-30T08:05:03'"
        " or d/ModifiedDate gt datetime'2026-11-30T08:05:03')"
        " or MeasureSponsors/any(s: s/CreatedDate gt datetime'2026-11-30T08:05:03'"
        " or s/ModifiedDate gt datetime'2026-11-30T08:05:03')"
        " or CommitteeAgendaItems/any(c: c/CreatedDate gt datetime'2026-11-30T08:05:03'"
        " or c/ModifiedDate gt datetime'2026-11-30T08:05:03')"
    )


def test_the_changed_resource_expands_what_the_full_one_does():
    full = or_client.OregonLegislatorODataClient.resources["measures"]
    changed = or_client.OregonLegislatorODataClient.resources["measures_changed"]
    assert full.split("?")[1] == changed.split("?")[1].split("&", 1)[1]


def test_without_start_every_measure_is_asked_for(monkeypatch):
    client = Client()
    bills = run(scraper(monkeypatch, client))
    assert len(bills) == 1
    assert [c[0] for c in client.calls] == ["measures"]


def test_start_asks_for_the_changed_measures_since_the_day_before(monkeypatch):
    client = Client()
    bills = run(scraper(monkeypatch, client), start="2026-11-30T08:05:03")

    assert len(bills) == 1
    ((name, kwargs),) = client.calls
    assert name == "measures_changed" and kwargs["session"] == "2026R1"
    # the day before 11-30 08:05:03 UTC
    assert kwargs["changed"] == or_client.changed_filter(
        datetime.datetime(2026, 11, 29, 8, 5, 3)
    )


def test_a_quiet_window_is_an_empty_scrape(monkeypatch):
    with pytest.raises(EmptyScrape):
        run(scraper(monkeypatch, Client(changed=())), start="2026-11-30T08:05:03")


def test_a_start_that_is_not_a_date_is_a_full_walk_with_a_warning(monkeypatch):
    client = Client()
    s = scraper(monkeypatch, client)
    run(s, start="nonsense")
    assert [c[0] for c in client.calls] == ["measures"]
    assert any("invalid start" in w for w in s.warnings)


def test_the_changed_url_is_the_measures_url_with_the_filter_in_front():
    client = or_client.OregonLegislatorODataClient(None)
    assert client._build_url("measures_changed", session="2026R1", changed="F") == (
        "https://api.oregonlegislature.gov/odata/odataservice.svc/"
        "LegislativeSessions('2026R1')/Measures?$filter=F"
        "&$expand=MeasureSponsors,MeasureDocuments,MeasureHistoryActions,"
        "CommitteeAgendaItems/CommitteeProposedAmendments"
    )
