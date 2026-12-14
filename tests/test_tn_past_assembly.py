"""OPEN-1649: Tennessee's BillsByIndex?year= always serves the current assembly (OPEN-1392), so an
older regular session (the 114th once the 115th is current) is read with the per-assembly forms
instead: BillsByIndex?ga=<session> for the range links, BillIndex?startNum=..&endNum=..&ga=<session>
for the listings, BillInfo/Default?BillNumber=..&ga=<session> for each bill.

FIXTURES: hand-built, NOT saved pages. No 114th page was saved (the sanctioned 2026-12-12 read look
kept the bodies on the prod host). The structure comes from the saved 115th index
(tests/fixtures/tn_open1392/BillsByIndex-year-114-serves-ga115.html, used as is for the wrong-assembly
case) and from the real quoted facts of the look: the "114th General Assembly" marker, the ga=114
range links, and the action lines of HB0020 ('04/15/2025 Passed Senate, Ayes 31, Nays 0',
'04/01/2025 Passed H., Ayes 93, Nays 0, PNV 2'). The 114th's real vote-panel markup is unverified.
Nothing here touches the network.
"""
import logging
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from tn.bills import TNBillScraper  # noqa: E402

SAVED_115_INDEX = os.path.join(
    os.path.dirname(__file__),
    "fixtures",
    "tn_open1392",
    "BillsByIndex-year-114-serves-ga115.html",
)
BASE = "https://wapp.capitol.tn.gov/apps"
RANGES = [("HB0001", "HB0032"), ("SB0001", "SB0011")]


class FakeResponse:
    def __init__(self, text):
        self.text = text
        self.content = text.encode()


def index_html(ga, ranges=RANGES):
    links = "".join(
        f'<td class="webindex"><a href="{BASE}/Indexes/BillIndex?startNum={a}&amp;endNum={b}&amp;ga={ga}">{a}</a></td>'
        for a, b in ranges
    )
    return (
        f"<html><body><h2>{ga}th General Assembly (2025-2026)</h2>"
        f"<table><tr>{links}</tr></table></body></html>"
    )


def listing_html(ga, numbers, bill_ga=None, nav_ga=None):
    bill_ga = bill_ga or ga
    nav_ga = nav_ga or ga
    bills = "".join(
        f'<a href="{BASE}/BillInfo/Default?BillNumber={n}&amp;ga={bill_ga}">{n}</a>'
        for n in numbers
    )
    return (
        "<html><body><h2>Bill Index Page</h2>"
        f'<a href="{BASE}/Indexes/BillsByIndex?ga={nav_ga}">back</a>'
        f'<span id="content">{bills}</span></body></html>'
    )


def bill_html(number, marker="114th General Assembly"):
    return f"""<html><body><div>{marker}</div>
<div id="udpBillInfo"><h2><a href="#">Bill</a>
<a href="http://example.org/{number}.pdf">{number[:2]} {number[2:]}</a> <small>by <a href="#">*Smith</a></small></h2></div>
<div class="abstract-container">Taxes - Sets a tax.</div>
<table class="action-table"><tr><td>{number} Date</td><td>x</td></tr>
<tr class="house"><td>Passed H., Ayes 93, Nays 0, PNV 2</td><td>04/01/2025</td></tr>
<tr class="senate"><td>Passed Senate, Ayes 31, Nays 0</td><td>04/15/2025</td></tr></table>
<div id="pnlHouseVotes"></div><div id="pnlSenateVotes"></div>
</body></html>"""


def make_scraper(monkeypatch, pages, session="114", sessions=("114", "115")):
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")
    scraper.jurisdiction = SimpleNamespace(
        sessions_by_id={s: {"classification": "primary"} for s in sessions}
    )
    urls = []

    def fake_get(url):
        urls.append(url)
        return FakeResponse(pages[url])

    monkeypatch.setattr(scraper, "get", fake_get, raising=False)
    return scraper, urls


def bill_url(number, ga):
    return f"{BASE}/BillInfo/Default?BillNumber={number}&ga={ga}"


def happy_pages(ga="114", marker="114th General Assembly"):
    pages = {f"{BASE}/Indexes/BillsByIndex?ga={ga}": index_html(ga)}
    for a, b in RANGES:
        numbers = [a, b]
        pages[
            f"{BASE}/Indexes/BillIndex?startNum={a}&endNum={b}&ga={ga}"
        ] = listing_html(ga, numbers)
        for n in numbers:
            pages[bill_url(n, ga)] = bill_html(n, marker)
    return pages


def run(scraper, session="114"):
    return list(scraper.scrape(session=session))


def bills_of(objs):
    return [o for o in objs if isinstance(o, Bill)]


def flat(objs):
    out = []
    for o in objs:
        if hasattr(o, "__iter__") and not isinstance(o, (str, Bill)):
            out.extend(flat(o))
        else:
            out.append(o)
    return out


def test_past_assembly_happy_path_uses_ga_urls_and_stores_under_session(monkeypatch):
    scraper, urls = make_scraper(monkeypatch, happy_pages())
    bills = bills_of(flat(run(scraper)))
    assert sorted(b.identifier for b in bills) == [
        "HB 0001",
        "HB 0032",
        "SB 0001",
        "SB 0011",
    ]
    assert {b.legislative_session for b in bills} == {"114"}
    assert urls[0] == f"{BASE}/Indexes/BillsByIndex?ga=114"
    assert not any("year=" in u for u in urls)
    # listings come from the index's own range links, bills carry ga=114
    assert {u for u in urls if "BillIndex" in u} == {
        f"{BASE}/Indexes/BillIndex?startNum={a}&endNum={b}&ga=114" for a, b in RANGES
    }
    assert all("ga=114" in u for u in urls)


def test_past_assembly_listing_of_wrong_assembly_raises(monkeypatch):
    pages = happy_pages()
    key = f"{BASE}/Indexes/BillIndex?startNum=HB0001&endNum=HB0032&ga=114"
    pages[key] = listing_html("114", ["HB0001"], bill_ga="115", nav_ga="115")
    scraper, _ = make_scraper(monkeypatch, pages)
    with pytest.raises(Exception, match="General Assembly 115"):
        run(scraper)


def test_past_assembly_listing_with_one_foreign_link_raises(monkeypatch):
    pages = happy_pages()
    key = f"{BASE}/Indexes/BillIndex?startNum=HB0001&endNum=HB0032&ga=114"
    pages[key] = listing_html("114", ["HB0001"], nav_ga="115")
    scraper, _ = make_scraper(monkeypatch, pages)
    with pytest.raises(Exception, match="listing"):
        run(scraper)


def test_past_assembly_empty_listing_raises(monkeypatch):
    pages = happy_pages()
    key = f"{BASE}/Indexes/BillIndex?startNum=HB0001&endNum=HB0032&ga=114"
    pages[key] = listing_html("114", [])
    scraper, _ = make_scraper(monkeypatch, pages)
    with pytest.raises(Exception, match="no bill links"):
        run(scraper)


def test_past_assembly_index_serving_the_115th_raises(monkeypatch):
    html = open(SAVED_115_INDEX, encoding="utf-8", errors="replace").read()
    pages = {f"{BASE}/Indexes/BillsByIndex?ga=114": html}
    scraper, urls = make_scraper(monkeypatch, pages)
    with pytest.raises(Exception, match="Assembly 115"):
        run(scraper)
    assert len(urls) == 1


def test_bill_page_of_wrong_assembly_is_skipped_and_counted(monkeypatch, caplog):
    pages = happy_pages()
    pages[bill_url("HB0032", "114")] = bill_html("HB0032", "115th General Assembly")
    scraper, _ = make_scraper(monkeypatch, pages)
    with caplog.at_level(logging.INFO, logger="tn-test"):
        bills = bills_of(flat(run(scraper)))
    assert sorted(b.identifier for b in bills) == ["HB 0001", "SB 0001", "SB 0011"]
    assert scraper.wrong_assembly_skipped == 1
    assert "1 bill pages skipped" in caplog.text


def test_bill_link_with_a_foreign_ga_stops_the_run(monkeypatch):
    pages = happy_pages()
    key = f"{BASE}/Indexes/BillIndex?startNum=HB0001&endNum=HB0032&ga=114"
    pages[key] = listing_html("114", ["HB0001", "HB0032"]).replace(
        "BillNumber=HB0032&amp;ga=114", "BillNumber=HB0032&amp;ga=115"
    )
    # the foreign ga= in a bill link also fails the listing check, so the whole run stops
    scraper, _ = make_scraper(monkeypatch, pages)
    with pytest.raises(Exception, match="General Assembly"):
        run(scraper)


def test_bill_url_check_alone_skips_a_page_with_no_ga(monkeypatch):
    scraper, _ = make_scraper(monkeypatch, {})
    page_url = f"{BASE}/BillInfo/Default?BillNumber=HB0001"
    monkeypatch.setattr(
        scraper, "get", lambda u: FakeResponse(bill_html("HB0001")), raising=False
    )
    assert list(scraper.scrape_bill("114", page_url, require_assembly=True)) == []
    assert scraper.wrong_assembly_skipped == 1


def test_run_with_every_bill_page_skipped_raises(monkeypatch):
    scraper, _ = make_scraper(monkeypatch, happy_pages(marker="115th General Assembly"))
    with pytest.raises(Exception, match="no bills"):
        run(scraper)


def test_chamber_argument_limits_the_listings(monkeypatch):
    scraper, urls = make_scraper(monkeypatch, happy_pages())
    list(scraper.scrape(session="114", chamber="upper"))
    listings = [u for u in urls if "BillIndex" in u]
    assert listings == [
        f"{BASE}/Indexes/BillIndex?startNum=SB0001&endNum=SB0011&ga=114"
    ]


def test_newest_assembly_keeps_the_year_path(monkeypatch):
    pages = {
        "https://wapp.capitol.tn.gov/apps/indexes/BillsByIndex/?year=115": index_html(
            "115"
        )
    }
    for a, b in RANGES:
        pages[
            f"{BASE}/Indexes/BillIndex?startNum={a}&endNum={b}&ga=115"
        ] = "<html></html>"
    scraper, urls = make_scraper(monkeypatch, pages, session="115")
    assert run(scraper, "115") == []  # no zero-bill error on the current-assembly path
    assert urls[0].endswith("BillsByIndex/?year=115")


def test_current_assembly_detection_comes_from_the_manifest(monkeypatch):
    scraper, _ = make_scraper(monkeypatch, {}, sessions=("113", "114", "115"))
    assert scraper.is_current_assembly("115")
    assert not scraper.is_current_assembly("114")
    scraper, _ = make_scraper(monkeypatch, {}, sessions=("114", "115", "116"))
    assert not scraper.is_current_assembly("115")
    assert scraper.is_current_assembly("116")


def test_newest_assembly_still_emits_its_bills_unchanged(monkeypatch):
    pages = {
        "https://wapp.capitol.tn.gov/apps/indexes/BillsByIndex/?year=115": index_html(
            "115", [("HB0001", "HB0032")]
        ),
        f"{BASE}/Indexes/BillIndex?startNum=HB0001&endNum=HB0032&ga=115": listing_html(
            "115", ["HB0001"]
        ),
        bill_url("HB0001", "115"): bill_html("HB0001", "115th General Assembly"),
    }
    scraper, _ = make_scraper(monkeypatch, pages, session="115")
    (bill,) = bills_of(flat(run(scraper, "115")))
    assert (bill.identifier, bill.legislative_session) == ("HB 0001", "115")
    assert len(bill.actions) == 2
    assert [s["name"] for s in bill.sponsorships] == ["Smith"]


# OPEN-1707: the assembly marker is the page's header (first "Nth General Assembly"), not every such
# string in the body. FIXTURES: reconstructed from the scraper's own selectors, NOT saved pages (no
# TN page was saved). REAL strings: SB 202's page (read 2026-12-14 by Research Questions, OPEN-1026
# c33859) has the visible header "114th General Assembly (2025-2026)" and, inside its bill text, the
# "90th General Assembly" (Butler Highway) and "101st General Assembly" (SJR 225) wordings, quoted
# below. RECONSTRUCTED: HR 168 / SB 524 / HB 213, whose pages were not opened: the 115th wordings come
# from govbot's titles; the page layout around them is a guess.
def page_in_assembly(scraper, session, url, html):
    import lxml.html

    return scraper.bill_page_in_assembly(session, url, lxml.html.fromstring(html))


def body_page(number, body, marker="114th General Assembly"):
    return bill_html(number, marker).replace(
        "Taxes - Sets a tax.", "Taxes - Sets a tax. " + body
    )


@pytest.mark.parametrize(
    "number,body",
    [
        ("HR0168", "A RESOLUTION to assist the 115th General Assembly in agriculture."),
        ("SB0524", "AN ACT to provide pay beginning with the 115th General Assembly."),
        (
            "SB0202",
            "Amendment: as in the 90th General Assembly and the 101st General Assembly.",
        ),
        (
            "HB0213",
            "Amendment: as in the 90th General Assembly and the 101st General Assembly.",
        ),
        ("HB0296", "Rules of the 114th General Assembly."),
    ],
)
def test_header_114_with_other_assemblies_named_in_the_body_is_accepted(
    monkeypatch, number, body
):
    scraper, _ = make_scraper(monkeypatch, {})
    assert page_in_assembly(
        scraper, "114", bill_url(number, "114"), body_page(number, body)
    )


def test_real_sb202_strings_header_114_then_90th_and_101st_in_the_bill_text(
    monkeypatch,
):
    scraper, _ = make_scraper(monkeypatch, {})
    html = body_page(
        "SB0202",
        "Representative Bobby H. Butler Highway ... during the 90th General Assembly ... "
        'pursuant to Senate Joint Resolution 225 of the 101st General Assembly as the "John B. '
        'Deakins, Sr. Highway"',
        "114th General Assembly (2025-2026)",
    )
    assert page_in_assembly(scraper, "114", bill_url("SB0202", "114"), html)


def test_header_of_another_assembly_is_skipped_even_if_body_names_the_114th(
    monkeypatch,
):
    scraper, _ = make_scraper(monkeypatch, {})
    html = body_page(
        "HB0001", "See the 114th General Assembly.", "115th General Assembly"
    )
    assert not page_in_assembly(scraper, "114", bill_url("HB0001", "114"), html)


def test_url_of_another_assembly_is_skipped_even_with_a_114_header(monkeypatch):
    scraper, _ = make_scraper(monkeypatch, {})
    assert not page_in_assembly(
        scraper, "114", bill_url("HB0001", "115"), body_page("HB0001", "x")
    )


def test_page_with_no_assembly_marker_is_skipped(monkeypatch):
    scraper, _ = make_scraper(monkeypatch, {})
    html = bill_html("HB0001", "no marker here")
    assert not page_in_assembly(scraper, "114", bill_url("HB0001", "114"), html)


def test_run_stores_a_bill_whose_title_names_the_115th(monkeypatch):
    pages = happy_pages()
    pages[bill_url("HB0032", "114")] = body_page(
        "HB0032", "to assist the 115th General Assembly"
    )
    scraper, _ = make_scraper(monkeypatch, pages)
    bills = bills_of(flat(run(scraper)))
    assert "HB 0032" in [b.identifier for b in bills]
    assert scraper.wrong_assembly_skipped == 0
