"""OPEN-1703: South Carolina's 127th (2027-2028) pre-filed bills get a "Current" version.

The 127th bill page links "View full text" to /billtext.php?session=127&bill=3002, which REDIRECTS (301, 302, 301) to the
extensionless /sess127_2027-2028/bills/3002; the text page carries `<a href="3002.docx">This Bill</a>`. The old guard looked
for "/bills/" in the LINK, so nothing was recorded (0 versions on 677 bills). The 126th page links straight to
/sess126_2025-2026/bills/3003.htm.

FIXTURES (tests/fixtures/sc_open1703/): TRIMMED REAL pages, from Research Questions' rule-18 look of 2026-12-14 (rendered DOM):
the bill's own <div> from each billsearch page (a <tbody> the browser added is removed, the raw HTML has none) and, from each
billtext page, only the Word and /prever/ anchors. The redirect's final URL is set by the test from that look's recorded chain
(requests' response.url); the "does not resolve to /bills/" page is invented."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from sc.bills import SCBillScraper  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "sc_open1703")
BASE = "https://www.scstatehouse.gov"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def scraper(pages):
    """pages: url -> (html, final_url); final_url is where a redirect ended."""
    s = SCBillScraper.__new__(SCBillScraper)
    s.warnings = []
    s.warning = lambda message, *a: s.warnings.append(message % a)

    def get(url, *a, **k):
        html, final = pages[url]
        return type("R", (), {"text": html, "url": final})()

    s.get = get
    return s


def versions(s, detail_url, session):
    bills = list(s.scrape_details(detail_url, session, "lower", "H3002"))
    assert len(bills) == 1
    return [
        (v["note"], link["url"], link["media_type"])
        for v in bills[0].versions
        for link in v["links"]
    ]


SEARCH127 = BASE + "/billsearch.php?billnumbers=3002&session=127&summary=B"
BILLTEXT127 = BASE + "/billtext.php?session=127&bill=3002"
FINAL127 = BASE + "/sess127_2027-2028/bills/3002"
SEARCH126 = BASE + "/billsearch.php?billnumbers=3003&session=126&summary=B"
DIRECT126 = BASE + "/sess126_2025-2026/bills/3003.htm"
FINAL126 = BASE + "/sess126_2025-2026/bills/3003"


def test_127th_billtext_php_link_records_current_html_and_docx_from_the_final_url():
    s = scraper(
        {
            SEARCH127: (fixture("127-3002-billsearch-excerpt.html"), SEARCH127),
            BILLTEXT127: (fixture("127-3002-billtext-excerpt.html"), FINAL127),
        }
    )
    assert versions(s, SEARCH127, "127") == [
        ("Current", FINAL127, "text/html"),
        ("Current", FINAL127 + ".docx", DOCX),
    ]


def test_126th_direct_bills_link_is_unchanged_even_though_the_site_redirects_it():
    # the real chain for 126/3003 also ends extensionless (FINAL126); the 126th result must still use the link
    s = scraper(
        {
            SEARCH126: (fixture("126-3003-billsearch-excerpt.html"), SEARCH126),
            DIRECT126: (fixture("126-3003-billtext-excerpt.html"), FINAL126),
        }
    )
    assert versions(s, SEARCH126, "126") == [
        (
            n,
            f"{BASE}/sess126_2025-2026/prever/3003_{d}.htm",
            "text/html",
        )
        for n, d in [
            ("12/05/2024", "20241205"),
            ("01/30/2025", "20250130"),
            ("01/31/2025", "20250131"),
            ("02/13/2025", "20250213"),
        ]
    ] + [
        ("Current", DIRECT126, "text/html"),
        ("Current", BASE + "/sess126_2025-2026/bills/3003.docx", DOCX),
    ]


def test_billtext_php_that_does_not_resolve_to_bills_records_nothing():
    s = scraper(
        {
            SEARCH127: (fixture("127-3002-billsearch-excerpt.html"), SEARCH127),
            BILLTEXT127: (
                "<html><body>Not found</body></html>",
                BASE + "/error.php",
            ),
        }
    )
    assert versions(s, SEARCH127, "127") == []


def test_resolved_bills_page_with_no_word_link_records_html_only():
    s = scraper(
        {
            SEARCH127: (fixture("127-3002-billsearch-excerpt.html"), SEARCH127),
            BILLTEXT127: ("<html><body>text</body></html>", FINAL127),
        }
    )
    assert versions(s, SEARCH127, "127") == [("Current", FINAL127, "text/html")]


def test_every_version_from_a_bills_text_link_is_current_and_none_is_filed():
    # OPEN-1477: the fixed note was "Filed" (wrong: it is the legislature's current text). Both the 126th direct
    # /bills/ link and the 127th redirect branch, HTML and .docx, must say "Current"; the dated /prever/ notes stay.
    s127 = scraper(
        {
            SEARCH127: (fixture("127-3002-billsearch-excerpt.html"), SEARCH127),
            BILLTEXT127: (fixture("127-3002-billtext-excerpt.html"), FINAL127),
        }
    )
    s126 = scraper(
        {
            SEARCH126: (fixture("126-3003-billsearch-excerpt.html"), SEARCH126),
            DIRECT126: (fixture("126-3003-billtext-excerpt.html"), FINAL126),
        }
    )
    got127 = versions(s127, SEARCH127, "127")
    got126 = versions(s126, SEARCH126, "126")
    for got in (got127, got126):
        assert "Filed" not in [n for n, _, _ in got]
        bills_links = [v for v in got if "/bills/" in v[1]]
        assert {m for _, _, m in bills_links} == {"text/html", DOCX}
        assert {n for n, _, _ in bills_links} == {"Current"}
