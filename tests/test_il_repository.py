"""OPEN-1138 (DRAFT): Illinois bills from the legislature's public file repository, ftp.ilga.gov.

The one fixture, `fixtures/il_open1138/10400HB0001-AS-SEEN-not-byte-exact.xml`, is HB 1's BillStatus XML AS SEEN through Chrome's XML
viewer by Onboard New States (2026-12-01): good for the SHAPE, NOT byte-exact (whitespace, entities and any XML declaration are not
guaranteed; the long synopsis is elided). The listing pages and the SB 2111-like file below are built here from what was read
(tag counts, action lines, the IIS listing row format). This file does not satisfy the ticket's acceptance: the draft does not merge
before the same tests pass on the real saved files (the probe's --save-pages with --also-host ftp.ilga.gov, byte for byte).
"""
import datetime
import os
import sys

import pytest
import scrapelib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from il import repository as repo  # noqa: E402
from il.repository_bills import IlRepositoryBillScraper  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(__file__),
    "fixtures",
    "il_open1138",
    "10400HB0001-AS-SEEN-not-byte-exact.xml",
)


def hb1():
    with open(FIXTURE, "rb") as f:
        return f.read()


def row(name, when="11/29/2026 11:20 PM", size="4567", folder=False):
    kind = "&lt;dir&gt;" if folder else size
    return f'{when}  {kind} <A HREF="/Legislation/104/BillStatus/XML/{name}">{name}</A><br>'


def listing(*rows):
    return (
        '<html><body><pre><A HREF="/Legislation/104/BillStatus/">[To Parent Directory]</A><br><br>'
        + "".join(rows)
        + "</pre></body></html>"
    )


# ── the bill-status file ─────────────────────────────────────────────────────────────────


def test_hb1_parses_title_sponsors_and_the_flat_action_triples():
    bill = repo.parse_bill_status(hb1())
    assert (
        bill["identifier"] == "HB 1" and bill["prefix"] == "HB" and bill["number"] == 1
    )
    assert bill["title"] == "HEMP CANNABINOIDS-MINORS"
    assert bill["sponsors"] == [
        ("La Shawn K. Ford", "primary"),
        ("Rita Mayfield", "cosponsor"),
    ]
    assert [(a["date"], a["chamber"], a["text"]) for a in bill["actions"]] == [
        ("2024-12-02", "House", "Prefiled with Clerk by Rep. La Shawn K. Ford"),
        ("2025-01-09", "House", "First Reading"),
        ("2025-01-09", "House", "Referred to Rules Committee"),
        ("2025-02-25", "House", "Added Co-Sponsor Rep. Rita Mayfield"),
    ]
    assert bill["synopsis"].startswith(
        "Creates the Prevention of Use of Hemp Cannabinoid Products"
    )


@pytest.mark.parametrize(
    "bad",
    [
        b"not xml at all",
        b"<xml><title>nothing here</title></xml>",
        b"<xml><title>Illinois General Assembly - Bill Status for HB 1 </title>"
        b"<actions><statusdate>1/1/2025</statusdate><action>x</action><chamber>House</chamber></actions></xml>",
    ],
)
def test_a_file_that_is_not_a_bill_status_or_has_broken_triples_is_refused(bad):
    with pytest.raises(ValueError):
        repo.parse_bill_status(bad)


def test_sponsor_free_text_is_split_into_names():
    assert repo.split_names("Rep. La Shawn K. Ford and Rita Mayfield") == [
        "La Shawn K. Ford",
        "Rita Mayfield",
    ]
    assert repo.split_names("Sen. Jane Roe, John Doe and Mary Major") == [
        "Jane Roe",
        "John Doe",
        "Mary Major",
    ]
    assert repo.split_names("") == []


def test_vote_counts_come_only_from_the_action_text():
    assert repo.vote_counts("Third Reading - Passed; 048-004-000") == (48, 4, 0)
    assert repo.vote_counts("Third Reading - Lost; 020-030-001") == (20, 30, 1)
    assert repo.vote_counts("Referred to Rules Committee") is None


# ── the listing ──────────────────────────────────────────────────────────────────────────


def test_listing_rows_give_name_time_and_size_and_folders():
    html = listing(
        row("10400HB0001.xml", "11/29/2026 11:20 PM", "10156"),
        row("104", "12/3/2024 9:05 AM", folder=True),
    )
    rows = repo.parse_listing(html)
    assert rows[0] == {
        "name": "10400HB0001.xml",
        "modified": datetime.datetime(2026, 11, 29, 23, 20),
        "size": 10156,
        "is_dir": False,
    }
    assert rows[1]["is_dir"] and rows[1]["size"] is None
    assert repo.general_assembly_folders(
        listing(
            row("93", folder=True),
            row("104", folder=True),
            row("105", folder=True),
            row("readme.txt"),
        )
    ) == [93, 104, 105]


def test_bill_files_are_this_general_assemblys_regular_session_bills_first_in_number_order():
    html = listing(
        row("10400AM0001.xml"),
        row("10400SB0002.xml"),
        row("10400HR0001.xml"),
        row("10400HB0010.xml"),
        row("10400HB0002.xml"),
        row("10301HB0001.xml"),
        row("10401HB0001.xml"),
        row("notes.txt"),
    )
    names = [f["name"] for f in repo.bill_files(html, 104)]
    assert names == [
        "10400HB0002.xml",
        "10400HB0010.xml",
        "10400SB0002.xml",
        "10400HR0001.xml",
        "10400AM0001.xml",
    ]


def test_an_incremental_run_reads_only_files_changed_since_the_marker_less_a_day():
    html = listing(
        row("10400HB0001.xml", "11/20/2026 1:00 AM"),
        row("10400HB0002.xml", "11/28/2026 11:59 PM"),
        row("10400HB0003.xml", "11/29/2026 6:00 AM"),
        row("10400HB0004.xml", "11/30/2026 6:00 AM"),
    )
    since = datetime.datetime(2026, 11, 29, 12, 0)
    assert [f["name"] for f in repo.bill_files(html, 104, since)] == [
        "10400HB0002.xml",
        "10400HB0003.xml",
        "10400HB0004.xml",
    ]
    assert len(repo.bill_files(html, 104)) == 4  # no marker: all of them


# ── the scraper ──────────────────────────────────────────────────────────────────────────

SB_XML = b"""<xml><title>Illinois General Assembly - Bill Status for SB 2111 </title><shortdesc>SOME ACT</shortdesc>
<sponsor><sponsorhead1>Senate Sponsors</sponsorhead1><sponsors>Sen. Jane Roe and John Doe</sponsors>
<sponsorhead2>House Sponsors</sponsorhead2><altsponsors>Rep. Pat Poe</altsponsors></sponsor>
<lastaction><statusdate>5/31/2025</statusdate><chamber>House</chamber><action>Passed Both Houses</action></lastaction>
<synopsis><synopsistitle/><reference>New Act</reference><aliasreference/><SynopsisText>Creates the Act.</SynopsisText></synopsis>
<actions>
<statusdate>2/10/2025</statusdate><chamber>Senate</chamber><action>First Reading</action>
<statusdate>4/10/2025</statusdate><chamber>Senate</chamber><action>Third Reading - Passed; 048-004-000</action>
<statusdate>5/20/2025</statusdate><chamber>House</chamber><action>Third Reading - Lost; 050-060-001</action>
<statusdate>5/31/2025</statusdate><chamber>House</chamber><action>Passed Both Houses</action>
</actions></xml>"""


class Resp:
    def __init__(self, content=b"", text=""):
        self.content, self.text = content, text


class Net:
    """The repository, as fakes: a listing and files; anything else answers 404; an optional status per file."""

    def __init__(self, listing_html, files, statuses=None):
        self.listing_html, self.files, self.statuses, self.urls = (
            listing_html,
            files,
            statuses or {},
            [],
        )

    def get(self, url, **kw):
        self.urls.append(url)
        if url.endswith("/BillStatus/XML/"):
            return Resp(text=self.listing_html)
        name = url.rsplit("/", 1)[1]
        status = self.statuses.get(name)
        if status or name not in self.files:
            response = type(
                "R",
                (),
                {
                    "status_code": status or 404,
                    "url": url,
                    "text": "",
                    "reason": "x",
                    "headers": {},
                },
            )()
            raise scrapelib.HTTPError(response)
        return Resp(content=self.files[name])


def run(net, **kw):
    scraper = IlRepositoryBillScraper.__new__(IlRepositoryBillScraper)
    scraper.get = net.get
    scraper.warnings = []
    scraper.warning = lambda message, *a: scraper.warnings.append(
        message % a if a else message
    )
    scraper.info = lambda *a, **k: None
    return list(scraper.scrape(session="104th", **kw)), scraper


def test_a_run_makes_requests_only_to_the_repository_and_yields_bills_with_votes():
    net = Net(
        listing(row("10400HB0001.xml"), row("10400SB2111.xml")),
        {"10400HB0001.xml": hb1(), "10400SB2111.xml": SB_XML},
    )
    objects, _ = run(net)
    assert all(
        u.startswith("https://ftp.ilga.gov/Legislation/104/BillStatus/XML/")
        for u in net.urls
    )
    assert [u.rsplit("/", 1)[1] for u in net.urls] == [
        "",
        "10400HB0001.xml",
        "10400SB2111.xml",
    ]
    bills = {o.identifier: o for o in objects if o._type == "bill"}
    assert set(bills) == {"HB 1", "SB 2111"}
    assert bills["HB 1"].classification == ["bill"]
    votes = [o for o in objects if o._type == "vote_event"]
    assert [(v.start_date, v.motion_text, v.result) for v in votes] == [
        ("2025-04-10", "Third Reading - Passed; 048-004-000", "pass"),
        ("2025-05-20", "Third Reading - Lost; 050-060-001", "fail"),
    ]
    passed = [v for v in votes if v.result == "pass"][0]
    assert {c["option"]: c["value"] for c in passed.counts} == {
        "yes": 48,
        "no": 4,
        "other": 0,
    }
    assert passed.votes == []  # the repository holds no named voters
    assert passed.motion_classification == ["passage"]
    assert [s["name"] for s in bills["SB 2111"].sponsorships] == [
        "Jane Roe",
        "John Doe",
        "Pat Poe",
    ]


def test_the_run_stops_at_the_first_refusal_and_makes_no_further_request():
    for status in (403, 429, 503):
        net = Net(
            listing(
                row("10400HB0001.xml"), row("10400HB0002.xml"), row("10400HB0003.xml")
            ),
            {
                n: hb1()
                for n in ("10400HB0001.xml", "10400HB0002.xml", "10400HB0003.xml")
            },
            statuses={"10400HB0002.xml": status},
        )
        with pytest.raises(scrapelib.HTTPError):
            run(net)
        assert [u.rsplit("/", 1)[1] for u in net.urls] == [
            "",
            "10400HB0001.xml",
            "10400HB0002.xml",
        ]


def test_a_missing_file_is_skipped_but_five_in_a_row_stop_the_run():
    names = [f"10400HB{n:04d}.xml" for n in range(1, 8)]
    net = Net(listing(*[row(n) for n in names]), {names[0]: hb1()})
    with pytest.raises(scrapelib.HTTPError):
        run(net)
    assert len(net.urls) == 1 + 1 + 5  # the listing, the one good file, then five 404s
    net = Net(listing(*[row(n) for n in names[:3]]), {names[0]: hb1(), names[2]: hb1()})
    objects, scraper = run(net)
    assert len([o for o in objects if o._type == "bill"]) == 2 and any(
        "404" in w for w in scraper.warnings
    )


def test_a_bad_file_is_skipped_with_a_warning_and_an_unmapped_prefix_too():
    other = SB_XML.replace(b"SB 2111", b"EO 16")
    net = Net(
        listing(row("10400SB0001.xml"), row("10400EO0016.xml"), row("10400SB0002.xml")),
        {
            "10400SB0001.xml": b"<html>an error page</html>",
            "10400EO0016.xml": other,
            "10400SB0002.xml": SB_XML,
        },
    )
    objects, scraper = run(net)
    assert [o.identifier for o in objects if o._type == "bill"] == ["SB 2111"]
    assert any("skipped" in w for w in scraper.warnings) and any(
        "no classification" in w for w in scraper.warnings
    )


def test_a_chamber_argument_reads_only_that_chambers_files():
    net = Net(
        listing(row("10400HB0001.xml"), row("10400SB2111.xml")),
        {"10400HB0001.xml": hb1(), "10400SB2111.xml": SB_XML},
    )
    run(net, chamber="upper")
    assert [u.rsplit("/", 1)[1] for u in net.urls] == ["", "10400SB2111.xml"]


def test_the_start_marker_limits_the_files_read():
    net = Net(
        listing(
            row("10400HB0001.xml", "1/1/2025 1:00 AM"),
            row("10400SB2111.xml", "11/29/2026 6:00 AM"),
        ),
        {"10400HB0001.xml": hb1(), "10400SB2111.xml": SB_XML},
    )
    run(net, start="2026-11-29T12:00:00")
    assert [u.rsplit("/", 1)[1] for u in net.urls] == ["", "10400SB2111.xml"]


def test_a_special_session_is_not_read_from_the_regular_session_files():
    scraper = IlRepositoryBillScraper.__new__(IlRepositoryBillScraper)
    scraper.get = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("no request for a special session")
    )
    scraper.warning = lambda *a: None
    assert list(scraper.scrape(session="100th-special")) == []


def test_the_pacing_is_about_two_requests_a_second():
    assert (
        repo.REQUESTS_PER_MINUTE <= 120
        and IlRepositoryBillScraper.requests_per_minute == repo.REQUESTS_PER_MINUTE
    )


def test_the_session_list_comes_from_the_repository_listing_not_the_blocked_api(
    monkeypatch,
):
    import il

    seen = []

    class R:
        text = listing(
            row("102", folder=True), row("104", folder=True), row("105", folder=True)
        )

        def raise_for_status(self):
            pass

    monkeypatch.setattr(
        il.checked_requests, "get", lambda url, **k: (seen.append(url), R())[1]
    )
    labels = (
        il.Illinois(None, None).get_session_list()
        if False
        else il.Illinois.get_session_list(il.Illinois.__new__(il.Illinois))
    )
    assert seen == ["https://ftp.ilga.gov/Legislation/"]
    assert labels == [
        "102nd General Assembly (2021-2022)",
        "104th General Assembly (2025-2026)",
        "105th General Assembly",
    ]


def test_the_state_runs_the_repository_bill_reader_and_no_ilga_gov_scraper():
    import il

    assert il.Illinois.scrapers == {"bills": IlRepositoryBillScraper}


def test_every_object_the_reader_yields_passes_the_scrape_schema():
    net = Net(
        listing(row("10400HB0001.xml"), row("10400SB2111.xml")),
        {"10400HB0001.xml": hb1(), "10400SB2111.xml": SB_XML},
    )
    objects, _ = run(net)
    assert len(objects) == 4  # two bills, two votes
    for obj in objects:
        obj.validate()


def test_a_vote_outcome_comes_from_the_words_never_from_the_counts():
    assert repo.vote_result("Third Reading - Passed; 048-004-000") == "pass"
    assert repo.vote_result("Third Reading - Lost; 050-060-001") == "fail"
    assert (
        repo.vote_result("Third Reading - Lost; 070-040-000") == "fail"
    )  # more yeas than nays but short of the 71 a supermajority needs
    assert repo.vote_result("Motion Failed; 036-020-000") == "fail"
    assert repo.vote_result("Senate Concurs; 030-020-000") is None
    assert repo.vote_result("Concurred; 060-050-000") == "pass"
    assert repo.vote_result("Amendment No. 1 Adopted; 062-050-000") == "pass"


def test_counts_without_pass_or_fail_wording_make_no_vote_event_and_a_warning():
    xml = SB_XML.replace(
        b"Third Reading - Passed; 048-004-000",
        b"Placed on Calendar Order of 3rd Reading; 048-004-000",
    )
    objects, scraper = run(
        Net(listing(row("10400SB2111.xml")), {"10400SB2111.xml": xml})
    )
    assert [o._type for o in objects].count(
        "vote_event"
    ) == 1  # only the other, worded one
    assert any("not guessed from the counts" in w for w in scraper.warnings)


def test_a_failed_vote_with_more_yeas_than_nays_is_recorded_as_failed():
    xml = SB_XML.replace(
        b"Third Reading - Lost; 050-060-001", b"Third Reading - Lost; 070-040-001"
    )
    objects, _ = run(Net(listing(row("10400SB2111.xml")), {"10400SB2111.xml": xml}))
    assert [v.result for v in objects if v._type == "vote_event"] == ["pass", "fail"]
