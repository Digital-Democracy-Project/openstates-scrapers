"""OPEN-1817: New Mexico version links carry the date the bill page prints beside them.

The fixtures are the rendered bill pages of six 2026 bills (SB 261, SB 151, SB 20, HB 153, HB 2, SB 247), saved unedited from
www.nmlegis.gov (public pages) on 2026-12-23 by a person's browser session; nothing here fetches the site. The expected dates are
written out by hand from the page text (OPEN-1815 evidence). The listing directories the scraper really reads for versions are
faked: one link per file name, which is all `scrape_documents` uses.

The "link with no date" cases cannot come from a real page (none of the ten pages looked at had one), so they are made from the
real HB 2 page by emptying or replacing the printed date text."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from nm import NewMexico  # noqa: E402
from nm import bills as nm_bills  # noqa: E402
from nm.bills import NMBillScraper, parse_page_dates  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "nm_open1817")
PAGE = "https://www.nmlegis.gov/Legislation/Legislation?chamber={c}&legType=B&legNo={n}&year=26"


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """Records every pause instead of waiting for it."""
    paused = []
    monkeypatch.setattr(nm_bills.time, "sleep", paused.append)
    return paused


def fixture(name):
    with open(os.path.join(FIXTURES, name + ".html"), encoding="utf-8") as handle:
        return handle.read()


class Resp:
    def __init__(self, text):
        self.text = text


def scraper(pages, files, chamber_dir):
    """A scraper whose `get` answers the bill pages from `pages` ({url: html or Exception}) and the one listing from `files`.
    `calls` records every URL asked for."""
    s = NMBillScraper(NewMexico(), "/tmp/")
    s.calls = []

    def get(url, **kwargs):
        s.calls.append(url)
        if "Legislation/Legislation?" in url:
            page = pages[url]
            if isinstance(page, Exception):
                raise page
            return Resp(page)
        links = "".join(
            "<a>{}</a>".format(f) for f in ["[To Parent Directory]"] + files
        )
        return Resp("<html><body>{}</body></html>".format(links))

    s.get = get
    return s


def run(name, chamber_letter, number, files, page_html=None, pages=None):
    chamber = "lower" if chamber_letter == "H" else "upper"
    page_url = PAGE.format(c=chamber_letter, n=number)
    bill = Bill(
        "{}B{}".format(chamber_letter, number),
        legislative_session="2026",
        chamber=chamber,
        title="t",
        classification="bill",
    )
    bill.add_source(page_url)
    s = scraper(
        pages if pages is not None else {page_url: page_html or fixture(name)},
        files,
        "house" if chamber_letter == "H" else "senate",
    )
    s.scrape_documents(
        "2026",
        "bills",
        chamber,
        {"{}{}".format(chamber_letter, number): bill},
    )
    return s, bill


def dated(bill):
    """{file name: date} of every version link of the bill."""
    return {
        link["url"].rsplit("/", 1)[1]: version["date"]
        for version in bill.versions
        for link in version["links"]
    }


@pytest.mark.parametrize(
    "name,letter,number,files,expected",
    [
        (
            "SB261",
            "S",
            261,
            ["SB0261.pdf", "SB0261PPS.pdf", "SB0261RUS.pdf", "SB0261JUS.pdf"],
            {
                "SB0261PPS.pdf": "2026-02-07",
                "SB0261RUS.pdf": "2026-02-11",
                "SB0261JUS.pdf": "2026-02-14",
            },
        ),
        (
            "SB151",
            "S",
            151,
            ["SB0151.pdf", "SB0151CTS.pdf", "SB0151FCS.pdf"],
            {"SB0151CTS.pdf": "2026-02-09", "SB0151FCS.pdf": "2026-02-14"},
        ),
        (
            "SB20",
            "S",
            20,
            ["SB0020.pdf", "SB0020PAS.pdf", "SB0020CTS.pdf"],
            {"SB0020PAS.pdf": "2026-02-07", "SB0020CTS.pdf": "2026-02-11"},
        ),
        (
            "HB153",
            "H",
            153,
            ["HB0153.pdf", "HB0153ENS.pdf", "HB0153AFS.pdf"],
            {"HB0153ENS.pdf": "2026-02-03", "HB0153AFS.pdf": "2026-02-14"},
        ),
        (
            "HB2",
            "H",
            2,
            ["HB0002.pdf", "HB0002.html", "HB0002AFS.pdf", "HB0002FCS.pdf"],
            {"HB0002AFS.pdf": "2026-02-03", "HB0002FCS.pdf": "2026-02-16"},
        ),
    ],
)
def test_each_substitute_gets_its_page_date(name, letter, number, files, expected):
    s, bill = run(name, letter, number, files)
    got = dated(bill)
    for file_name, date in expected.items():
        assert got[file_name] == date
    # one page request for the whole bill, however many versions it has
    assert [u for u in s.calls if "Legislation/Legislation?" in u] == [
        PAGE.format(c=letter, n=number)
    ]


def test_introduced_version_takes_its_page_date():
    _, bill = run("HB2", "H", 2, ["HB0002.pdf", "HB0002.html"])
    assert dated(bill) == {"HB0002.pdf": "2026-01-20", "HB0002.html": "2026-01-20"}


def test_page_without_a_substitute_link_dates_nothing_and_breaks_nothing():
    # SB 247: we store a "PP substitute" file, the page shows no link for it
    s, bill = run("SB247", "S", 247, ["SB0247.pdf", "SB0247PPS.pdf"])
    got = dated(bill)
    assert got["SB0247PPS.pdf"] == ""
    assert got["SB0247.pdf"] == "2026-02-03"
    assert len(bill.versions) == 2


def test_a_link_with_no_date_leaves_the_date_empty():
    page = fixture("HB2").replace(
        '"badge" style="font-size:X-Small;">2/03/26<',
        '"badge" style="font-size:X-Small;"><',
    )
    assert page != fixture("HB2")
    _, bill = run("HB2", "H", 2, ["HB0002AFS.pdf", "HB0002FCS.pdf"], page_html=page)
    assert dated(bill) == {"HB0002AFS.pdf": "", "HB0002FCS.pdf": "2026-02-16"}


def test_a_badge_that_is_not_a_date_is_not_guessed():
    page = fixture("HB2").replace(">2/03/26<", ">Feb 3<")
    _, bill = run("HB2", "H", 2, ["HB0002AFS.pdf"], page_html=page)
    assert dated(bill) == {"HB0002AFS.pdf": ""}


def test_a_failing_page_never_fails_the_scrape():
    page_url = PAGE.format(c="H", n=2)
    s, bill = run(
        "HB2",
        "H",
        2,
        ["HB0002.pdf", "HB0002AFS.pdf", "HB0002FCS.pdf"],
        pages={page_url: RuntimeError("503")},
    )
    assert dated(bill) == {"HB0002.pdf": "", "HB0002AFS.pdf": "", "HB0002FCS.pdf": ""}
    # asked once, not once per version
    assert s.calls.count(page_url) == 1


def test_an_unparseable_page_never_fails_the_scrape():
    page_url = PAGE.format(c="H", n=2)
    for html in ("", "<html></html>"):
        _, bill = run("HB2", "H", 2, ["HB0002AFS.pdf"], pages={page_url: html})
        assert dated(bill) == {"HB0002AFS.pdf": ""}


def test_the_switch_turns_the_page_request_off(monkeypatch):
    monkeypatch.setenv("NM_SCRAPE_PAGE_DATES", "0")
    s, bill = run("HB2", "H", 2, ["HB0002AFS.pdf"])
    assert dated(bill) == {"HB0002AFS.pdf": ""}
    assert not [u for u in s.calls if "Legislation/Legislation?" in u]


def test_the_switch_is_on_by_default(monkeypatch):
    monkeypatch.delenv("NM_SCRAPE_PAGE_DATES", raising=False)
    assert nm_bills.page_dates_enabled()


def test_a_path_shown_twice_with_two_dates_is_left_out():
    html = (
        '<a href="/Sessions/26%20Regular/bills/house/X.pdf"><span class="badge">2/03/26</span></a>'
        '<a href="/Sessions/26%20Regular/bills/house/X.pdf"><span class="badge">2/04/26</span></a>'
        '<a href="/Sessions/26%20Regular/bills/house/Y.pdf"><span class="badge">2/05/26</span></a>'
    )
    assert parse_page_dates(
        html, "https://www.nmlegis.gov/Legislation/Legislation"
    ) == {"/sessions/26 regular/bills/house/y.pdf": "2026-02-05"}


def test_each_page_request_is_paced_between_the_configured_limits(sleeps):
    s, _ = run("HB2", "H", 2, ["HB0002AFS.pdf", "HB0002FCS.pdf"])
    assert len(sleeps) == 1  # one page request, one pause
    assert nm_bills.NM_PAGE_DELAY_MIN_SECONDS == 8
    assert nm_bills.NM_PAGE_DELAY_MAX_SECONDS == 20
    assert 8 <= sleeps[0] <= 20


def test_the_pause_limits_follow_the_settings(monkeypatch, sleeps):
    monkeypatch.setattr(nm_bills, "NM_PAGE_DELAY_MIN_SECONDS", 30)
    monkeypatch.setattr(nm_bills, "NM_PAGE_DELAY_MAX_SECONDS", 30)
    run("HB2", "H", 2, ["HB0002AFS.pdf"])
    assert sleeps == [30]


def test_dry_mode_lists_the_page_and_requests_nothing(monkeypatch, sleeps):
    monkeypatch.setenv("NM_SCRAPE_PAGE_DATES", "dry")
    s, bill = run("HB2", "H", 2, ["HB0002.pdf", "HB0002AFS.pdf", "HB0002FCS.pdf"])
    assert s.planned_pages == [PAGE.format(c="H", n=2)]
    assert not [u for u in s.calls if "Legislation/Legislation?" in u]
    assert sleeps == []
    assert dated(bill) == {"HB0002.pdf": "", "HB0002AFS.pdf": "", "HB0002FCS.pdf": ""}


def test_modes(monkeypatch):
    for value, mode in [
        ("1", "on"),
        (" ON ", "on"),
        ("0", "off"),
        ("off", "off"),
        ("dry", "dry"),
    ]:
        monkeypatch.setenv("NM_SCRAPE_PAGE_DATES", value)
        assert nm_bills.page_dates_mode() == mode


def test_final_version_and_amendments_in_context_take_their_page_dates():
    # SB 151's page: Amendments in Context 2/26/26, Final Version 3/11/26; the same file lists are in all four directories
    page_url = PAGE.format(c="S", n=151)
    bill = Bill(
        "SB151",
        legislative_session="2026",
        chamber="upper",
        title="t",
        classification="bill",
    )
    bill.add_source(page_url)
    s = scraper({page_url: fixture("SB151")}, ["SB0151.pdf"], "senate")
    s.check_other_documents("2026", "upper", {"S151": bill})
    versions = {v["note"]: v["date"] for v in bill.versions}
    assert versions == {
        "Amendments in Context": "2026-02-26",
        "Final Version": "2026-03-11",
    }


def test_a_final_version_the_page_does_not_link_keeps_an_empty_date():
    # HB 2's page has a Final Version link but no Amendments in Context link
    page_url = PAGE.format(c="H", n=2)
    bill = Bill(
        "HB2",
        legislative_session="2026",
        chamber="lower",
        title="t",
        classification="bill",
    )
    bill.add_source(page_url)
    s = scraper({page_url: fixture("HB2")}, ["HB0002.pdf"], "house")
    s.check_other_documents("2026", "lower", {"H2": bill})
    versions = {v["note"]: v["date"] for v in bill.versions}
    assert versions == {"Amendments in Context": "", "Final Version": "2026-03-11"}


# OPEN-1821: the page prints a substitute's date beside its PDF only (none of the six saved pages has an HTML link for a
# substitute), while the directory listing gives both formats; the HTML link takes the date of its PDF so the scrape library
# (which merges links only on equal note, date and classification) makes one version, not two.
SB261_FILES = ["SB0261.pdf", "SB0261JUS.pdf", "SB0261JUS.html"]


def add_page_link(page, name, badge):
    """A real page with one more link (an HTML format) appended; `badge` is the printed text, or None for no badge."""
    span = '<span class="badge">{}</span>'.format(badge) if badge else ""
    link = '<a href="/Sessions/26%20Regular/bills/senate/{}">x{}</a>'.format(name, span)
    assert "</body>" in page
    return page.replace("</body>", link + "</body>")


def test_the_html_format_takes_the_date_beside_its_pdf_and_merges_into_one_version():
    _, bill = run("SB261", "S", 261, SB261_FILES)
    assert dated(bill)["SB0261JUS.pdf"] == "2026-02-14"
    assert dated(bill)["SB0261JUS.html"] == "2026-02-14"
    subs = [v for v in bill.versions if v["note"] == "JU substitute"]
    assert len(subs) == 1  # the real Bill class merged the two links
    assert sorted(link["media_type"] for link in subs[0]["links"]) == [
        "application/pdf",
        "text/html",
    ]
    assert subs[0]["date"] == "2026-02-14"


def test_the_sibling_is_found_whatever_the_case_or_which_format_is_dated():
    page = add_page_link(fixture("SB261"), "sb0261jus.HTML", None)
    _, bill = run(
        "SB261", "S", 261, ["SB0261JUS.PDF", "SB0261JUS.html"], page_html=page
    )
    assert dated(bill) == {
        "SB0261JUS.PDF": "2026-02-14",
        "SB0261JUS.html": "2026-02-14",
    }


def test_an_html_link_shown_without_a_badge_still_takes_the_pdf_date():
    # derived from the real SB 261 page: its HTML link is added with no badge (no saved page shows one)
    page = add_page_link(fixture("SB261"), "SB0261JUS.html", None)
    _, bill = run("SB261", "S", 261, SB261_FILES, page_html=page)
    assert dated(bill)["SB0261JUS.html"] == "2026-02-14"
    assert len([v for v in bill.versions if v["note"] == "JU substitute"]) == 1


def test_formats_with_different_printed_dates_stay_apart():
    page = add_page_link(fixture("SB261"), "SB0261JUS.html", "2/20/26")
    _, bill = run("SB261", "S", 261, SB261_FILES, page_html=page)
    assert dated(bill)["SB0261JUS.pdf"] == "2026-02-14"
    assert dated(bill)["SB0261JUS.html"] == "2026-02-20"
    assert len([v for v in bill.versions if v["note"] == "JU substitute"]) == 2


def test_a_third_format_is_not_dated_when_the_others_disagree():
    page = add_page_link(fixture("SB261"), "SB0261JUS.html", "2/20/26")
    _, bill = run("SB261", "S", 261, SB261_FILES + ["SB0261JUS.docx"], page_html=page)
    assert dated(bill)["SB0261JUS.docx"] == ""


def test_a_link_with_no_dated_sibling_stays_undated_whatever_else_the_bill_has():
    _, bill = run("SB261", "S", 261, SB261_FILES + ["SB0261XYS.html"])
    assert dated(bill)["SB0261XYS.html"] == ""
