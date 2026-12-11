"""OPEN-1556: the D.C. scraper reads DC_API_KEY when it calls the API, not when it is imported.

The load task (`os-update dc --import`) imports the module but never calls the API and carries no key; a
class-body os.environ["DC_API_KEY"] made that import fail (run dc-b25b42f6f193, KeyError). No live call is made:
the HTTP layer is replaced.
"""
import importlib
import os
import subprocess
import sys

import pytest

SCRAPERS = os.path.join(os.path.dirname(__file__), "..", "scrapers")
sys.path.insert(0, SCRAPERS)

KEY = "unit-test-key"


def _import_without_key():
    """Import scrapers.dc in a fresh interpreter whose environment has no DC_API_KEY."""
    env = {k: v for k, v in os.environ.items() if k != "DC_API_KEY"}
    env["PYTHONPATH"] = SCRAPERS + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-c", "import dc; print(dc.DistrictOfColumbia.__name__)"],
        env=env,
        capture_output=True,
        text=True,
    )


def test_import_without_key_passes():
    out = _import_without_key()
    assert out.returncode == 0, out.stderr[-500:]
    assert out.stdout.strip() == "DistrictOfColumbia"


@pytest.fixture
def dc(monkeypatch):
    monkeypatch.setenv("DC_API_KEY", KEY)
    import dc as dc_pkg
    import dc.bills as dc_bills

    importlib.reload(dc_bills)
    importlib.reload(dc_pkg)
    return dc_pkg, dc_bills


def test_session_list_without_key_fails_clearly(dc, monkeypatch):
    dc_pkg, _ = dc
    monkeypatch.delenv("DC_API_KEY")
    with pytest.raises(RuntimeError, match="DC_API_KEY is not set"):
        dc_pkg.DistrictOfColumbia().get_session_list()


def test_bill_scrape_without_key_fails_before_any_request(dc, monkeypatch):
    _, dc_bills = dc
    scraper = dc_bills.DCBillScraper.__new__(dc_bills.DCBillScraper)
    sent = []
    scraper.post = lambda *a, **k: sent.append((a, k))
    monkeypatch.delenv("DC_API_KEY")
    with pytest.raises(RuntimeError, match="DC_API_KEY is not set"):
        list(scraper.scrape(session="26"))
    assert sent == []


def test_empty_key_counts_as_missing(dc, monkeypatch):
    _, dc_bills = dc
    monkeypatch.setenv("DC_API_KEY", "")
    with pytest.raises(RuntimeError, match="DC_API_KEY is not set"):
        dc_bills.require_api_key()


def test_with_key_headers_are_unchanged(dc, monkeypatch):
    dc_pkg, dc_bills = dc
    monkeypatch.setenv("USER_AGENT", "ua-test")
    scraper = dc_bills.DCBillScraper.__new__(dc_bills.DCBillScraper)
    assert scraper._headers == {
        "Authorization": KEY,
        "Accept": "application/json",
        "User-Agent": "ua-test",
    }

    seen = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"councilPeriodId": 26}, {"councilPeriodId": 25}]

    import dc as dc_mod

    def fake_get(url, headers=None, **kw):
        seen["url"], seen["headers"] = url, headers
        return Resp()

    monkeypatch.setattr(dc_mod.checked_requests, "get", fake_get)
    assert dc_pkg.DistrictOfColumbia().get_session_list() == ["26", "25"]
    assert seen["url"].endswith("/PublicData/CouncilPeriods")
    assert seen["headers"] == {
        "Authorization": KEY,
        "Accept": "application/json",
        "User-Agent": "ua-test",
    }
