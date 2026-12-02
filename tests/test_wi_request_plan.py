"""OPEN-1111: Wisconsin's bill scraper makes fewer requests and pauses every 50.

docs.legis.wisconsin.gov answered 429 after about 260 requests in 4 minutes at the 30 a minute of OPEN-1035 (prod report
f65bd8d: first 429 after 264 requests, on /2025/related/fe/my6_sb1). Ramon chose fewer requests plus longer pauses: the
per-bill fiscal-estimate pages are not fetched, and a pause follows every 50 requests. 50 and 60 s are ESTIMATES; these
tests pin the rule, with a recorder in place of time.sleep (nothing waits, nothing is requested).
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import scrapelib  # noqa: E402
import wi  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from wi import bills as wi_bills  # noqa: E402
from wi.bills import WIBillScraper  # noqa: E402


def make(monkeypatch, pages=None):
    scraper = WIBillScraper(wi.Wisconsin(), "/tmp/wi-request-plan-test")
    sleeps, urls = [], []
    scraper._sleep = sleeps.append

    def fake_get(self, url, *a, **k):
        urls.append(url)
        return types.SimpleNamespace(text=(pages or {}).get(url, ""))

    monkeypatch.setattr(scrapelib.Scraper, "get", fake_get)
    return scraper, sleeps, urls


def test_no_pause_before_the_first_requests_and_one_after_each_50(monkeypatch):
    scraper, sleeps, urls = make(monkeypatch)

    for n in range(120):
        scraper.get(f"https://docs.legis.wisconsin.gov/p{n}")
        # the pause comes BEFORE the 51st and the 101st request, never before the first
        assert len(sleeps) == n // 50 if n else sleeps == []

    assert len(urls) == 120 and sleeps == [60, 60]


def test_exactly_50_requests_make_no_pause_yet(monkeypatch):
    scraper, sleeps, _ = make(monkeypatch)
    for n in range(50):
        scraper.get(f"https://x/{n}")
    assert sleeps == []


def test_the_pause_numbers_are_the_documented_estimates():
    assert (wi_bills.PAUSE_EVERY_REQUESTS, wi_bills.PAUSE_SECONDS) == (50, 60)


def bill_page(*doc_links):
    links = "".join(f'<li><a href="{u}">{t}</a></li>' for t, u in doc_links)
    hist = (
        '<table class="history"></table>'
        '<table class="history"><tr class="historyRow">'
        "<td>01/14/2025 Sen.</td><td>Introduced</td><td></td></tr></table>"
    )
    return (
        '<html><div class="propStatus"><h2>Introduced</h2></div>'
        f'<ul class="docLinks">{links}</ul>{hist}</html>'
    )


def test_a_fiscal_estimate_page_is_not_fetched_and_the_other_extra_pages_still_are(
    monkeypatch,
):
    base = "https://docs.legis.wisconsin.gov/2025"
    url = f"{base}/proposals/sb1"
    page = bill_page(
        ("Fiscal Estimates", f"{base}/related/fe/my6_sb1"),
        ("Fiscal Estimates and Reports", f"{base}/related/fe/sb1"),
        ("Amendments", f"{base}/related/amendments/sb1"),
        ("Record of Committee Proceedings", f"{base}/related/proceedings/sb1"),
    )
    amend = (
        '<ul class="docLinks"><li><a href="/x/amd1">Senate Amendment 1</a></li></ul>'
    )
    scraper, _, urls = make(
        monkeypatch,
        {
            url: page,
            f"{base}/related/amendments/sb1": amend,
            f"{base}/related/proceedings/sb1": amend,
        },
    )
    bill = Bill("SB 1", "2025", "A bill", chamber="upper")

    list(scraper.scrape_bill_history(bill, url, "upper"))

    # the bill page, Amendments and Record of Committee Proceedings: three requests; no /related/fe/ page
    assert urls == [
        url,
        f"{base}/related/amendments/sb1",
        f"{base}/related/proceedings/sb1",
    ]
    assert not [u for u in urls if "/related/fe/" in u]
    # the fiscal-estimate pages stay on the bill as document links to the pages themselves
    notes = {d["note"]: d["links"][0]["url"] for d in bill.documents}
    assert notes["Fiscal Estimates"] == f"{base}/related/fe/my6_sb1"
    assert notes["Fiscal Estimates and Reports"] == f"{base}/related/fe/sb1"
