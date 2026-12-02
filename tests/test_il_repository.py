"""OPEN-1138: Illinois bills from the legislature's public file repository, ftp.ilga.gov.

The fixtures in `fixtures/il_open1138/` are the BYTE-EXACT files the Fargate probe saved on 2026-12-01 (run dev-probe-il-20261201-v110,
committed by the prod agent to ddp-open-states notes/ops-handoff, 294f126; public ftp.ilga.gov data): HB 1 (ISO-8859-1), HR 1 and SB 2111
(UTF-8) BillStatus XML, and the first 64 KB of the BillStatus/XML/ directory listing. Their sha-256 is pinned below. The expected numbers
are read from the files themselves by independent means (regular expressions on the raw bytes), not from the reader.
"""
import datetime
import hashlib
import os
import re
import sys

import pytest
import scrapelib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from il import repository as repo  # noqa: E402
from il.repository_bills import IlRepositoryBillScraper  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "il_open1138")
SHA256 = {
    "10400HB0001.xml": "cfe54efc119e0b3f09950da784236a7b52cbf9a0f239dbab466f9b5ee0554836",
    "10400HR0001.xml": "921d3924b3688ae582208e379ee806f1e612fddc7e45c3e452fb1723275dbca3",
    "10400SB2111.xml": "8f223bbd0f054f9acaa983f3fa53efefd922cf937ef41d1d016c868aacb976e7",
    "BillStatus-XML-listing-HEAD-64KB.html": "2b95f14ddd9116b19ddc0b10e4fa49902bbbf85e18597c12eaec31368640763b",
}


def fixture(name):
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return f.read()


def listing_head():
    return fixture("BillStatus-XML-listing-HEAD-64KB.html").decode("latin-1")


@pytest.mark.parametrize("name", SHA256)
def test_the_fixtures_are_the_saved_files_byte_for_byte(name):
    assert hashlib.sha256(fixture(name)).hexdigest() == SHA256[name]


# ── the real bill-status files ───────────────────────────────────────────────────────────


def test_hb1_real_file_title_sponsors_and_the_flat_action_triples():
    raw = fixture("10400HB0001.xml")
    assert raw.startswith(
        b"<?xml version='1.0' encoding='ISO-8859-1'?>"
    )  # the declaration lxml reads from bytes
    bill = repo.parse_bill_status(raw)
    assert (bill["identifier"], bill["prefix"], bill["number"]) == (
        "HB 1",
        "HB",
        1,
    )  # the title has trailing spaces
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


def test_hr1_a_resolution_has_the_same_shape_and_no_reference_tags():
    bill = repo.parse_bill_status(fixture("10400HR0001.xml"))
    assert (bill["identifier"], bill["title"]) == (
        "HR 1",
        "HOUSE-ELECT CLERKS-DOORKEEPER",
    )
    assert bill["sponsors"] == [("Robyn Gabel", "primary")]
    assert [(a["date"], a["text"]) for a in bill["actions"]] == [
        ("2024-12-11", "Prefiled with Clerk by Rep. Robyn Gabel"),
        ("2025-01-08", "Resolution Adopted"),
    ]
    assert repo.CLASSIFICATION["HR"] == "resolution"


def test_sb2111_every_action_triple_is_read_and_the_other_chambers_sponsors_follow_the_first_head():
    raw = fixture("10400SB2111.xml")
    bill = repo.parse_bill_status(raw)
    assert (
        len(bill["actions"])
        == len(re.findall(rb"<statusdate>", raw.split(b"<actions>")[1]))
        == 141
    )
    assert [
        a["chamber"] for a in bill["actions"] if a["chamber"] not in ("House", "Senate")
    ] == []
    names = [n for n, _ in bill["sponsors"]]
    assert names[0] == "Ram Villivalam" and bill["sponsors"][0][1] == "primary"
    assert all(kind == "cosponsor" for _, kind in bill["sponsors"][1:])
    # the hyphen-joined chief sponsors and the House sponsors are separate people, and a hyphenated given name or surname stays whole
    for expected in (
        "Celina Villanueva",
        "Mike Porfirio",
        "Robert Peters",
        "Eva-Dina Delgado",
        "Kam Buckner",
        "Angelica Guerrero-Cuellar",
        "Jaime M. Andrade, Jr.",
        'Elizabeth "Lisa" Hernandez',
        "Aarón M. Ortíz",
        "Mike Simmons",
    ):
        assert expected in names, expected
    assert not [
        n
        for n in names
        if "-" in n and n not in ("Eva-Dina Delgado", "Angelica Guerrero-Cuellar")
    ]
    assert (
        len(names) == len(set(names)) == 38
    )  # 13 Senate sponsors (the chief and 12 more) and 25 House sponsors, counted by hand


def test_sponsor_free_text_rules():
    assert repo.split_names("Rep. La Shawn K. Ford and Rita Mayfield") == [
        "La Shawn K. Ford",
        "Rita Mayfield",
    ]
    assert repo.split_names("(Rep. Eva-Dina Delgado-Kam Buckner-Brad Stephens)") == [
        "Eva-Dina Delgado",
        "Kam Buckner",
        "Brad Stephens",
    ]
    assert repo.split_names("Rep. Jehan Gordon-Booth, Jr. and Mike Smith") == [
        "Jehan Gordon-Booth, Jr.",
        "Mike Smith",
    ]
    assert repo.split_names("") == []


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


# ── votes: only floor votes, outcome from the words ──────────────────────────────────────


def test_sb2111_records_exactly_its_floor_votes_and_not_its_committee_or_procedural_counts():
    raw = fixture("10400SB2111.xml")
    actions = repo.parse_bill_status(raw)["actions"]
    with_counts = [a for a in actions if re.search(r"\d{3}-\d{3}-\d{3}", a["text"])]
    assert len(with_counts) == 13  # counted on the raw text, not by the reader
    floor = [
        (a["chamber"], a["text"], repo.vote_result(a["text"]))
        for a in with_counts
        if repo.is_floor_vote(a["text"])
    ]
    assert floor == [
        ("Senate", "Third Reading - Passed; 048-004-000", "pass"),
        ("House", "Third Reading - Short Debate - Passed 072-032-000", "pass"),
        ("Senate", "House Floor Amendment No. 3 Senate Concurs 036-021-000", "pass"),
        ("Senate", "House Floor Amendment No. 4 Senate Concurs 036-021-000", "pass"),
    ]
    spaced = [re.sub(r"\s+", " ", a["text"]) for a in with_counts]
    for text in (
        "Do Pass Transportation;  013-004-000",
        "Senate Floor Amendment No. 2 Recommend Do Adopt Transportation; 018-001-000",
        "Motion to Suspend Rule 21 - Prevailed 075-039-000",
        "Do Pass / Short Debate Executive Committee; 007-001-000",
        "House Floor Amendment No. 1 Recommends Be Adopted Executive Committee; 008-004-000",
        "Approved for Consideration Rules Committee; 003-002-000",
    ):
        assert text in spaced or re.sub(r"\s+", " ", text) in spaced, text
        assert not repo.is_floor_vote(text), text


def test_a_vote_outcome_comes_from_the_words_never_from_the_counts():
    assert repo.vote_result("Third Reading - Passed; 048-004-000") == "pass"
    assert repo.vote_result("Third Reading - Lost; 050-060-001") == "fail"
    assert (
        repo.vote_result("Third Reading - Lost; 070-040-000") == "fail"
    )  # more yeas than nays but short of a supermajority
    assert repo.vote_result("Motion Failed; 036-020-000") == "fail"
    assert (
        repo.vote_result("House Floor Amendment No. 3 Senate Concurs 036-021-000")
        == "pass"
    )
    assert repo.vote_result("House Refuses to Concur 040-070-000") == "fail"
    assert repo.vote_result("Third Reading; 060-050-000") is None


def test_vote_counts_come_only_from_the_action_text():
    assert repo.vote_counts("Third Reading - Passed; 048-004-000") == (48, 4, 0)
    assert repo.vote_counts("Third Reading - Short Debate - Passed 072-032-000") == (
        72,
        32,
        0,
    )
    assert repo.vote_counts("Referred to Rules Committee") is None


# ── the listing (real rows) ──────────────────────────────────────────────────────────────


def test_the_real_listing_rows_give_name_time_and_size():
    rows = repo.parse_listing(listing_head())
    raw_rows = re.findall(
        r'(\d+/\d+/\d{4}) +(\d+:\d{2} [AP]M) +(\d+) <A HREF="[^"]+">([^<]+)</A>',
        listing_head(),
    )
    assert (
        len(rows) == len(raw_rows) >= 500
    )  # the first 64 KB: the trimmed last row is not a row
    assert rows[0] == {
        "name": "10400AM1030246.xml",
        "modified": datetime.datetime(2025, 2, 18, 23, 22),
        "size": 1568,
        "is_dir": False,
    }
    assert (rows[1]["name"], rows[1]["modified"]) == (
        "10400AM1030332.xml",
        datetime.datetime(2025, 1, 23, 23, 21),
    )
    assert not any(r["is_dir"] for r in rows)
    # a day-of-month or hour with one digit has more padding in front of it: still one row each
    assert any(r["modified"] and r["modified"].day < 10 for r in rows)


def test_the_real_listing_files_are_this_general_assemblys_regular_session_and_appointments_come_last():
    files = repo.bill_files(listing_head(), 104)
    assert len(files) == len(repo.parse_listing(listing_head()))
    assert {f["prefix"] for f in files} == {
        "AM"
    }  # the head of the listing is all appointments (alphabetical)
    assert (
        repo.bill_files(listing_head(), 103) == []
        and repo.bill_files(listing_head(), 105) == []
    )


def row(name, when="11/29/2026 11:20 PM", size="4567", folder=False):
    kind = "&lt;dir&gt;" if folder else size
    return f' {when} {kind} <A HREF="/Legislation/104/BillStatus/XML/{name}">{name}</A><br>'


def listing(*rows):
    return (
        '<html><body><pre><A HREF="/Legislation/104/BillStatus/">[To Parent Directory]</A><br><br>'
        + "".join(rows)
        + "</pre></body></html>"
    )


def test_bill_files_order_bills_first_in_number_order_and_skip_other_sessions():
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
    assert [f["name"] for f in repo.bill_files(html, 104)] == [
        "10400HB0002.xml",
        "10400HB0010.xml",
        "10400SB0002.xml",
        "10400HR0001.xml",
        "10400AM0001.xml",
    ]


def test_an_incremental_run_reads_files_changed_since_the_marker_and_a_day_before_it():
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


REAL = {
    n: fixture(n) for n in ("10400HB0001.xml", "10400HR0001.xml", "10400SB2111.xml")
}


def construct(tmp_path_factory=None):
    """The real class through its real constructor (the pacing, retry and counters are set there), on a stub jurisdiction."""
    import tempfile
    import types

    return IlRepositoryBillScraper(
        types.SimpleNamespace(
            jurisdiction_id="ocd-jurisdiction/country:us/state:il/government"
        ),
        tempfile.mkdtemp(),
    )


def run(net, **kw):
    scraper = construct()
    scraper.get = (
        net.get
    )  # the HTTP client is faked here; the real client is exercised in the local-server tests below
    scraper.warnings, scraper.infos = [], []
    scraper.warning = lambda message, *a: scraper.warnings.append(
        message % a if a else message
    )
    scraper.info = lambda message, *a, **k: scraper.infos.append(
        message % a if a else message
    )
    return list(scraper.scrape(session="104th", **kw)), scraper


def test_a_run_over_the_real_files_asks_only_the_repository_and_yields_every_bill_and_floor_vote():
    net = Net(
        listing(row("10400HB0001.xml"), row("10400SB2111.xml"), row("10400HR0001.xml")),
        REAL,
    )
    objects, scraper = run(net)
    assert all(
        u.startswith("https://ftp.ilga.gov/Legislation/104/BillStatus/XML/")
        for u in net.urls
    )
    assert [u.rsplit("/", 1)[1] for u in net.urls] == [
        "",
        "10400HB0001.xml",
        "10400SB2111.xml",
        "10400HR0001.xml",
    ]
    bills = {o.identifier: o for o in objects if o._type == "bill"}
    assert {k: v.classification for k, v in bills.items()} == {
        "HB 1": ["bill"],
        "SB 2111": ["bill"],
        "HR 1": ["resolution"],
    }
    votes = [o for o in objects if o._type == "vote_event"]
    assert [(v.start_date, v.motion_text, v.result) for v in votes] == [
        ("2025-04-10", "Third Reading - Passed; 048-004-000", "pass"),
        ("2025-10-31", "Third Reading - Short Debate - Passed 072-032-000", "pass"),
        (
            "2025-10-31",
            "House Floor Amendment No. 3 Senate Concurs 036-021-000",
            "pass",
        ),
        (
            "2025-10-31",
            "House Floor Amendment No. 4 Senate Concurs 036-021-000",
            "pass",
        ),
    ]
    raw = REAL["10400SB2111.xml"]
    for date, text in (
        ("4/10/2025", b"Third Reading - Passed; 048-004-000"),
        ("10/31/2025", b"Third Reading - Short Debate - Passed 072-032-000"),
    ):
        assert re.search(
            rb"<statusdate>"
            + date.encode()
            + rb"</statusdate><chamber>[A-Za-z]+</chamber><action>"
            + text,
            raw,
        )
    third = [v for v in votes if v.motion_text.startswith("Third Reading - Passed")][0]
    assert {c["option"]: c["value"] for c in third.counts} == {
        "yes": 48,
        "no": 4,
        "other": 0,
    }
    assert third.votes == [] and third.motion_classification == [
        "passage"
    ]  # the repository holds no named voters
    assert (
        scraper.not_recorded == 9
    )  # committee and procedural counts: counted and reported, not recorded
    assert any("9 committee or procedural" in i for i in scraper.infos)
    assert (
        len(bills["SB 2111"].sponsorships) == 38
        and len(bills["SB 2111"].actions) == 141
    )


def test_every_object_the_reader_yields_from_the_real_files_passes_the_scrape_schema():
    objects, _ = run(
        Net(
            listing(
                row("10400HB0001.xml"), row("10400SB2111.xml"), row("10400HR0001.xml")
            ),
            REAL,
        )
    )
    assert len(objects) == 3 + 4
    for obj in objects:
        obj.validate()


def test_the_run_stops_at_the_first_refusal_and_makes_no_further_request():
    for status in (403, 429, 503):
        net = Net(
            listing(
                row("10400HB0001.xml"), row("10400HB0002.xml"), row("10400HB0003.xml")
            ),
            {
                n: REAL["10400HB0001.xml"]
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
    net = Net(listing(*[row(n) for n in names]), {names[0]: REAL["10400HB0001.xml"]})
    with pytest.raises(scrapelib.HTTPError):
        run(net)
    assert len(net.urls) == 1 + 1 + 5  # the listing, the one good file, then five 404s
    net = Net(
        listing(*[row(n) for n in names[:3]]),
        {names[0]: REAL["10400HB0001.xml"], names[2]: REAL["10400HB0001.xml"]},
    )
    objects, scraper = run(net)
    assert len([o for o in objects if o._type == "bill"]) == 2 and any(
        "404" in w for w in scraper.warnings
    )


def test_a_bad_file_is_skipped_with_a_warning_and_an_unmapped_prefix_too():
    other = REAL["10400SB2111.xml"].replace(
        b"Bill Status for SB 2111", b"Bill Status for EO 16"
    )
    net = Net(
        listing(row("10400SB0001.xml"), row("10400EO0016.xml"), row("10400SB0002.xml")),
        {
            "10400SB0001.xml": b"<html>an error page</html>",
            "10400EO0016.xml": other,
            "10400SB0002.xml": REAL["10400SB2111.xml"],
        },
    )
    objects, scraper = run(net)
    assert [o.identifier for o in objects if o._type == "bill"] == ["SB 2111"]
    assert any("skipped" in w for w in scraper.warnings) and any(
        "no classification" in w for w in scraper.warnings
    )


def test_floor_vote_counts_without_pass_or_fail_wording_make_no_vote_event_and_a_warning():
    xml = REAL["10400SB2111.xml"].replace(
        b"Third Reading - Passed; 048-004-000", b"Third Reading; 048-004-000"
    )
    objects, scraper = run(
        Net(listing(row("10400SB2111.xml")), {"10400SB2111.xml": xml})
    )
    assert [o._type for o in objects].count("vote_event") == 3
    assert any("not guessed from the counts" in w for w in scraper.warnings)


def test_a_failed_vote_with_more_yeas_than_nays_is_recorded_as_failed():
    xml = REAL["10400SB2111.xml"].replace(
        b"Third Reading - Passed; 048-004-000", b"Third Reading - Lost; 070-040-001"
    )
    objects, _ = run(Net(listing(row("10400SB2111.xml")), {"10400SB2111.xml": xml}))
    assert "fail" in [v.result for v in objects if v._type == "vote_event"]


def test_a_chamber_argument_reads_only_that_chambers_files():
    net = Net(listing(row("10400HB0001.xml"), row("10400SB2111.xml")), REAL)
    run(net, chamber="upper")
    assert [u.rsplit("/", 1)[1] for u in net.urls] == ["", "10400SB2111.xml"]


def test_the_start_marker_limits_the_files_read():
    net = Net(
        listing(
            row("10400HB0001.xml", "1/1/2025 1:00 AM"),
            row("10400SB2111.xml", "11/29/2026 6:00 AM"),
        ),
        REAL,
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
    scraper = construct()
    assert repo.REQUESTS_PER_MINUTE <= 120
    # scrapelib's own throttle reads the property's setter: the frequency and the switch, not just a stored number
    assert (
        scraper.requests_per_minute == repo.REQUESTS_PER_MINUTE
        and scraper._throttled is True
    )
    assert scraper._request_frequency == 60.0 / repo.REQUESTS_PER_MINUTE


class FakeResponse:
    def __init__(self, text="", status_code=200):
        self.text = text
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def session_labels(monkeypatch, top, folders):
    """get_session_list on a fake repository: `top` is the Legislation/ listing, `folders` maps a GA number to the
    BillStatus/XML listing (a FakeResponse). Returns (labels, urls asked)."""
    import il

    seen = []

    def fake_get(url, **kwargs):
        seen.append(url)
        if url == "https://ftp.ilga.gov/Legislation/":
            return FakeResponse(top)
        ga = int(url.split("/")[4])
        return folders[ga]

    monkeypatch.setattr(il.checked_requests, "get", fake_get)
    labels = il.Illinois.get_session_list(il.Illinois.__new__(il.Illinois))
    return labels, seen


def test_the_session_list_comes_from_the_repository_listing_not_the_blocked_api(
    monkeypatch,
):
    top = listing(
        row("102", folder=True), row("104", folder=True), row("105", folder=True)
    )
    # the 105th folder holds a bill-status file: it is a session our list lacks, and is reported as such
    full = FakeResponse(listing(row("10500HB0001.xml")))
    labels, seen = session_labels(monkeypatch, top, {105: full})
    assert seen[0] == "https://ftp.ilga.gov/Legislation/"
    assert labels == [
        "102nd General Assembly (2021-2022)",
        "104th General Assembly (2025-2026)",
        "105th General Assembly",
    ]


@pytest.mark.parametrize(
    "empty",
    [
        FakeResponse(listing(), 200),  # the folder exists and lists nothing
        FakeResponse("", 404),  # there is no BillStatus/XML folder yet
        # only appointments / special-session files of another GA: no regular-session bill-status file of the 105th
        FakeResponse(listing(row("10401HB0001.xml"), row("10400HB0001.xml.bak"))),
    ],
)
def test_an_empty_undeclared_folder_is_not_a_session_yet(monkeypatch, empty):
    """OPEN-1160: the empty 105th folder must not make gate A report a session; the declared sessions come out unchanged."""
    top = listing(
        row("102", folder=True), row("104", folder=True), row("105", folder=True)
    )
    labels, seen = session_labels(monkeypatch, top, {105: empty})
    assert labels == [
        "102nd General Assembly (2021-2022)",
        "104th General Assembly (2025-2026)",
    ]
    # only the undeclared folder was looked into
    assert seen[1:] == ["https://ftp.ilga.gov/Legislation/105/BillStatus/XML/"]


def test_a_failure_reading_an_undeclared_folder_stops_the_run(monkeypatch):
    top = listing(row("104", folder=True), row("105", folder=True))
    with pytest.raises(RuntimeError):
        session_labels(monkeypatch, top, {105: FakeResponse("", 503)})


def test_the_saved_real_listing_counts_as_a_folder_with_files(monkeypatch):
    """The saved real BillStatus/XML listing head (104th) is non-empty, so an undeclared folder that returned it would be kept:
    the skip rule is not just "everything undeclared is dropped"."""
    import il

    il_cls = il.Illinois.__new__(il.Illinois)
    il_cls.legislative_sessions = []  # nothing declared: every folder is looked into
    top = listing(row("104", folder=True))

    def fake_get(url, **kwargs):
        if url.endswith("/Legislation/"):
            return FakeResponse(top)
        return FakeResponse(listing_head())

    monkeypatch.setattr(il.checked_requests, "get", fake_get)
    assert il.Illinois.get_session_list(il_cls) == ["104th General Assembly"]


def test_the_state_runs_the_repository_bill_reader_and_no_ilga_gov_scraper():
    import il

    assert il.Illinois.scrapers == {"bills": IlRepositoryBillScraper}


@pytest.mark.parametrize(
    "text",
    [
        "Resolution Not Adopted 040-070-000",
        "House Floor Amendment No. 1 Not Adopted 050-060-000",
        "House Refuses to Concur 040-070-000",
        "House Non-Concurs 040-070-000",
        "Senate Non-Concurred 030-020-000",
        "Third Reading - Lost; 070-040-000",
    ],
)
def test_negative_wording_wins_over_the_positive_word_it_contains_whatever_the_counts(
    text,
):
    assert repo.vote_result(text) == "fail"


def test_the_skip_of_an_unmapped_title_names_the_file_and_the_prefix():
    other = REAL["10400SB2111.xml"].replace(
        b"Bill Status for SB 2111", b"Bill Status for XYZ 7"
    )
    objects, scraper = run(
        Net(listing(row("10400HJ0001.xml")), {"10400HJ0001.xml": other})
    )
    assert objects == []
    assert any(
        "10400HJ0001.xml" in w and "XYZ" in w and "no classification" in w
        for w in scraper.warnings
    )


# ── the REAL class and the REAL scrapelib client, against a local server serving the saved fixtures ──────────────────────


class LocalRepository:
    """A 127.0.0.1 HTTP server that serves the saved listing and files under the repository's paths, and counts every request. `answers`
    maps a file name to a status to answer instead of the file (403, 429, 503...). No request leaves this machine."""

    def __init__(self, files, listing_html, answers=None):
        import http.server
        import threading

        outer = self
        self.requests, self.answers = [], answers or {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.requests.append(self.path)
                name = self.path.rsplit("/", 1)[1]
                status = outer.answers.get(name)
                if status:
                    self.send_response(status)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = (
                    listing_html.encode("latin-1")
                    if self.path.endswith("/BillStatus/XML/")
                    else files.get(name)
                )
                if body is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()


def real_scraper(base_url):
    scraper = construct()
    scraper.repository = base_url
    scraper.requests_per_minute = (
        0  # only for the test's speed; the production value is asserted separately
    )
    return scraper


FILES3 = {n: REAL[n] for n in ("10400HB0001.xml", "10400HR0001.xml", "10400SB2111.xml")}
LISTING3 = listing(
    row("10400HB0001.xml"), row("10400SB2111.xml"), row("10400HR0001.xml")
)


def test_the_real_constructor_sets_the_pacing_the_retry_and_the_counter():
    scraper = construct()
    assert scraper.requests_per_minute == repo.REQUESTS_PER_MINUTE
    assert (
        scraper.retry_attempts == 0
    )  # core's default (3 retries, 10/20/40 s apart) would ask a refused file four times
    assert scraper.not_recorded == 0
    assert scraper.repository == "https://ftp.ilga.gov"


def test_a_real_run_with_the_real_client_reads_all_three_files_and_counts_the_unrecorded_votes():
    with LocalRepository(FILES3, LISTING3) as server:
        scraper = real_scraper(server.url)
        objects = list(scraper.scrape(session="104th"))
    assert sorted(o.identifier for o in objects if o._type == "bill") == [
        "HB 1",
        "HR 1",
        "SB 2111",
    ]
    assert len([o for o in objects if o._type == "vote_event"]) == 4
    assert scraper.not_recorded == 9
    assert [r.rsplit("/", 1)[1] for r in server.requests] == [
        "",
        "10400HB0001.xml",
        "10400SB2111.xml",
        "10400HR0001.xml",
    ]
    assert all(
        r.startswith("/Legislation/104/BillStatus/XML/") for r in server.requests
    )


@pytest.mark.parametrize("status", [401, 403, 429, 503])
def test_a_refused_file_is_asked_exactly_once_by_the_real_client_and_ends_the_run(
    status,
):
    with LocalRepository(
        FILES3, LISTING3, answers={"10400SB2111.xml": status}
    ) as server:
        scraper = real_scraper(server.url)
        got = []
        with pytest.raises(scrapelib.HTTPError):
            for obj in scraper.scrape(session="104th"):
                got.append(obj)
    names = [r.rsplit("/", 1)[1] for r in server.requests]
    assert names == [
        "",
        "10400HB0001.xml",
        "10400SB2111.xml",
    ]  # the refused file once, the file after it never
    assert [o.identifier for o in got if o._type == "bill"] == ["HB 1"]


def test_a_missing_file_is_asked_once_and_skipped_by_the_real_client():
    names = ["10400HB0001.xml", "10400HB0002.xml", "10400SB2111.xml"]
    with LocalRepository(FILES3, listing(*[row(n) for n in names])) as server:
        scraper = real_scraper(server.url)
        objects = list(scraper.scrape(session="104th"))
    assert sorted(o.identifier for o in objects if o._type == "bill") == [
        "HB 1",
        "SB 2111",
    ]
    assert [r.rsplit("/", 1)[1] for r in server.requests].count("10400HB0002.xml") == 1


def test_the_real_client_spaces_its_requests_at_the_production_pace():
    import time

    with LocalRepository(FILES3, LISTING3) as server:
        scraper = construct()  # the production pacing, not the test shortcut
        scraper.repository = server.url
        started = time.monotonic()
        list(scraper.scrape(session="104th"))
        elapsed = time.monotonic() - started
    # 4 requests (the listing and three files) at 120 a minute: three gaps of 0.5 s at least
    assert elapsed >= 1.4
