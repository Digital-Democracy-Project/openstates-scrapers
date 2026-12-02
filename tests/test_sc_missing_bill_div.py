"""OPEN-1146: South Carolina's scrape_details skips a bill detail page that has no bill div instead of crashing the run.

Prod's v110 vote-rich probe (sc-20261201-v110-vr) died with `IndexError: list index out of range` at
`doc.xpath('//div[@style="margin:0 0 40px 0;"]')[0]`, so no bill was sampled. WHAT THESE TESTS DO NOT SHOW: the real failing
page. Its URL and bytes are not in any committed fixture (asked of prod, OPEN-1146), so the pages below are SYNTHETIC: a page that
has no such div (an error page), and a minimal page of the shape the code reads (div, "General Bill" span, summary lines, history
row, "View full text" link). Whether the real page is an error page (skip is right) or a real bill in another layout (a reader
branch is needed) is decided when it is read."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from sc.bills import SCBillScraper  # noqa: E402

URL = (
    "https://www.scstatehouse.gov/billsearch.php?billnumbers=9999&session=127&summary=B"
)
VERSIONS = "https://www.scstatehouse.gov/sess127_2027-2028/bills/9999.htm"

NO_DIV = "<html><body><h1>Something went wrong</h1><p>Please try again later.</p></body></html>"
OTHER_DIV = '<html><body><div style="margin:0 0 10px 0;"><span>General Bill</span></div></body></html>'
INVALID = "<html><body>INVALID BILL NUMBER</body></html>"

GOOD = f"""<html><body>
<div style="margin:0 0 40px 0;"><span>General Bill</span>
<br>Short summary of the bill<br>A longer description of what the bill does<br>
<table><tr><td>1/12/27</td><td> House </td><td>Introduced and read first time</td></tr></table>
</div>
<a href="{VERSIONS}">View full text</a>
</body></html>"""


def scraper(pages):
    s = SCBillScraper.__new__(SCBillScraper)
    s.warnings, s.requested = [], []
    s.warning = lambda message, *a: s.warnings.append(message % a)

    def get(url, *a, **k):
        s.requested.append(url)
        return type("R", (), {"text": pages[url]})()

    s.get = get
    return s


def run(s, bill_id="H9999", url=URL):
    return list(s.scrape_details(url, "127", "lower", bill_id))


def test_a_page_without_the_bill_div_is_skipped_with_the_url_named_not_a_crash():
    s = scraper({URL: NO_DIV})
    assert run(s) == []
    assert len(s.warnings) == 1 and URL in s.warnings[0] and "H9999" in s.warnings[0]


def test_a_page_whose_only_div_is_another_one_is_skipped_the_same_way():
    s = scraper({URL: OTHER_DIV})
    assert run(s) == []
    assert len(s.warnings) == 1


def test_the_invalid_bill_page_is_still_skipped_by_its_own_rule():
    s = scraper({URL: INVALID})
    assert run(s) == []
    assert s.warnings == [
        "INVALID BILL %s" % URL
    ]  # the existing warning, not the new one


def test_a_skipped_bill_does_not_stop_the_next_one_in_the_listing():
    other = URL.replace("9999", "9998")
    s = scraper({URL: NO_DIV, other: GOOD, VERSIONS: "<html></html>"})
    # the caller's loop is `yield from self.scrape_details(...)` for each listed bill
    out = run(s, "H9999", URL) + run(s, "H9998", other)
    assert [b.identifier for b in out] == ["H9998"]
    assert out[0].title == "Short summary of the bill"
    assert [a["description"] for a in out[0].actions] == [
        "Introduced and read first time"
    ]
    assert len(s.warnings) == 1 and URL in s.warnings[0]


def test_a_page_with_the_div_is_read_as_before():
    s = scraper({URL: GOOD, VERSIONS: "<html></html>"})
    (bill,) = run(s)
    assert bill.identifier == "H9999" and bill.classification == ["bill"]
    assert s.warnings == []
