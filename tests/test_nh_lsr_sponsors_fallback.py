"""OPEN-1602: New Hampshire bills with no billinfo page keep every LsrSponsors.txt row.

For the 226 bills whose LSR is missing from the version dump (source advanced.aspx) the sponsors
come only from the LsrSponsors.txt fallback. Its "the page already gave sponsors" guard was
checked inside the row loop, so it saw the sponsor the loop had just added and skipped every row
after a bill's first: one sponsor per bill (SB 90 stored 1 of 4, HB 104 1 of 11).

No real request is made: scraper.get serves tiny copies of NH's bulk files. The LsrSponsors.txt and
legislators.txt rows for SB 90 (lsr 1088) and HB 104 (lsr 15) are the real ones from the 2026-12-11
read of gc.nh.gov. HB 104's row for employee 10651 is a former member who is not in
legislators.txt: that sponsor stays unnamed (warning), exactly as before.
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nh import NewHampshire  # noqa: E402
from nh.bills import NHBillScraper  # noqa: E402

SESSION = "2026"
# lsr (zero-padded to 4, as LSRs.txt writes it) -> (bill id, body, version id or None). None = not in LsrsOnly.txt: no billinfo page,
# source advanced.aspx, sponsors only from LsrSponsors.txt.
BILLS = {
    "1088": ("SB90", "S", None),
    "0015": ("HB104", "H", None),
    "3999": ("HB900", "H", "9900"),  # has a page; the page names two sponsors
    "4000": ("HB901", "H", None),  # no LsrSponsors.txt rows at all
}

LSR_SPONSORS = """\
2026|15|10|768|0
2026|1088|7|901|0
2026|15|3|902|0
2026|15|5|8613|0
2026|1088|2|8747|0
2026|15|4|9910|0
2026|15|8|10004|0
2026|15|1|10622|1
2026|15|9|10651|0
2026|1088|1|10698|1
2026|15|2|10714|0
2026|15|6|10813|0
2026|15|7|11420|0
2026|1088|3|11460|0
2026|15|11|11462|0
2026|3999|1|768|1
2026|3999|2|901|0
2026|3999|3|902|0
"""
# employee|last|first|middle|body|seat (the fields scrape_chamber reads); 10651 is absent on purpose
LEGISLATORS = """\
768|Rollins|Skip|A.|H|1025
901|Osborne|Jason|M.|H|2001
902|Potucek|John|Michael|H|1010
8613|Read|Ellen|D|H|5042
8747|Innis|Daniel|E.|S|
9910|Pauer|Diane||H|2077
10004|Howard|Heath||H|3076
10622|Mannion|Tom|D|H|2062
10698|Murphy|Keith|R.|S|
10714|Granger|Michael|E|H|1007
10813|Wheeler|Jonah|Orion|H|5038
11420|Sabourin dit Choinière|Matt|R|H|3028
11460|McGough|Tim||S|
11462|Sullivan|Victoria||S|
"""
PAGE_SPONSORS = (
    b"<html><body><div id='dvSponosrs'>"
    b"<a class='Member' title='Rep. Page One (R)'>One (Prime)</a>"
    b"<a class='Member' title='Rep. Page Two (R)'>Two</a>"
    b"</div></body></html>"
)
DOCKET_PAGE = b"<html><head><title>x</title></head><body><table id='Table1'></table></body></html>"


def lsrs_txt():
    lines = []
    for lsr, (bill_id, body, _) in BILLS.items():
        fields = [""] * 36
        fields[0], fields[1], fields[2], fields[3] = (
            SESSION,
            lsr,
            "title " + bill_id,
            body,
        )
        fields[9] = bill_id[:2] + " " + bill_id[2:]
        fields[10] = bill_id
        lines.append("|".join(fields))
    lines += ["padding|" + "x" * 80] * 20  # the scraper refuses a file under 1 KB
    return "\n".join(lines).encode()


def get(url, **kwargs):
    resp = mock.Mock()
    if "LSRs.txt" in url:
        resp.content = lsrs_txt()
    elif "LsrsOnly.txt" in url:
        resp.content = "\n".join(
            f"26-{lsr}|x|{vid}" for lsr, (_, _, vid) in BILLS.items() if vid
        ).encode()
    elif "LsrSponsors.txt" in url:
        resp.content = LSR_SPONSORS.encode()
    elif "legislators.txt" in url:
        resp.content = LEGISLATORS.encode()
    elif "bill_docket.aspx" in url:
        resp.content = DOCKET_PAGE
    elif "billinfo.aspx" in url:
        resp.content = PAGE_SPONSORS
    elif "byAnyMember" in url:
        resp.content = b"<html><body></body></html>"
    else:  # Docket.txt, RollCallSummary.txt, ...
        resp.content = b""
    return resp


def run():
    scraper = NHBillScraper(NewHampshire(), "/tmp/")
    scraper.get = get
    return {b.identifier: b for b in scraper.scrape(session=SESSION)}


def names(bill, primary):
    return [s["name"] for s in bill.sponsorships if s["primary"] is primary]


def test_sb90_without_a_page_keeps_all_four_sponsors_with_murphy_prime():
    bill = run()["SB90"]
    assert names(bill, True) == ["Keith R. Murphy"]
    assert sorted(names(bill, False)) == [
        "Daniel E. Innis",
        "Jason M. Osborne",
        "Tim McGough",
    ]
    assert len(bill.sponsorships) == 4


def test_hb104_without_a_page_keeps_every_row_it_can_name():
    bill = run()["HB104"]
    # 11 rows; employee 10651 is not in legislators.txt (former member), so 10 are named
    assert len(bill.sponsorships) == 10
    assert names(bill, True) == ["Tom D Mannion"]
    assert "Matt R Sabourin dit Choinière" in names(bill, False)


def test_a_bill_whose_page_gave_sponsors_keeps_exactly_the_pages_sponsors():
    bill = run()["HB900"]
    # LsrSponsors.txt has 3 rows for this lsr; none is added on top of the page's two
    assert [(s["name"], s["primary"]) for s in bill.sponsorships] == [
        ("Page One", True),
        ("Page Two", False),
    ]


def test_a_bill_with_no_rows_has_no_sponsors():
    assert run()["HB901"].sponsorships == []


def docket(lsr):
    # written out by hand from the address the legislature's own results page links each bill to
    return (
        "https://gc.nh.gov/bill_status/legacy/bs2016/bill_docket.aspx"
        f"?lsr={lsr}&sy=2026&sortoption=&txtsessionyear=2026"
    )


def test_every_bill_stores_its_lsr_docket_page_as_the_only_source():
    # OPEN-1030: billinfo.aspx?id= opens an empty page for 2026 and advanced.aspx is a search form
    bills = run()
    # HB900 has a version id (billinfo path), the others have none (advanced.aspx path before)
    for identifier, lsr in [
        ("HB900", "3999"),
        ("SB90", "1088"),
        ("HB104", "0015"),
        ("HB901", "4000"),
    ]:
        assert [s["url"] for s in bills[identifier].sources] == [docket(lsr)]
