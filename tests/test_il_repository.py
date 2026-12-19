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
from il import repository_bills  # noqa: E402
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


def test_a_raw_control_character_is_dropped_so_the_bill_is_read_not_skipped():
    """HB 3350's file had a raw character code 2 (XML 1.0 forbids it): the reader skipped the bill as 'not XML' (OPEN-1589).
    The file here is the real HB 1 with that defect put into its title line and its synopsis."""
    raw = fixture("10400HB0001.xml")
    broken = raw.replace(b"HEMP CANNABINOIDS", b"HEMP CANN\x02ABINOIDS", 1).replace(
        b"<SynopsisText>     Creates",
        b"<SynopsisText>\x00\x08\x0b\x0c\x0e\x1f     Creates",
        1,
    )
    assert broken != raw and b"\x02" in broken
    assert repo.parse_bill_status(broken) == repo.parse_bill_status(raw)


def test_tab_newline_carriage_return_and_other_characters_are_left_alone():
    raw = fixture("10400HB0001.xml")
    odd = raw.replace(b"<reference>New Act", b"<reference>New\tAct\r\n\xe9", 1)
    assert odd != raw
    assert repo.INVALID_XML_BYTES.sub(b"", odd) == odd
    assert repo.parse_bill_status(odd) == repo.parse_bill_status(raw)


def test_a_file_that_is_still_not_xml_after_the_clean_up_is_refused():
    with pytest.raises(ValueError, match="not XML"):
        repo.parse_bill_status(b"<xml><title>Bill Status for HB 1\x02</title>")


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


# OPEN-1027: a suffix followed by the dash between two chief sponsors. The strings are rebuilt from the sponsor names stored for the
# 104th General Assembly (the repository's raw text is not stored): HB 4248 stored "Edgar González" and "Jr.-Michael Crawford" next to
# each other, which is what the comma split of "Edgar González, Jr.-Michael Crawford" gives; ilga.gov prints it "Edgar González, Jr. - Michael Crawford".
@pytest.mark.parametrize(
    "text, expected",
    [
        (  # HB 4248: Jr. then a dash then the next chief sponsor
            "Rep. Maura Hirschauer-Kam Buckner-Edgar González, Jr.-Michael Crawford, Suzanne M. Ness",
            [
                "Maura Hirschauer",
                "Kam Buckner",
                "Edgar González, Jr.",
                "Michael Crawford",
                "Suzanne M. Ness",
            ],
        ),
        (  # the same with the spaced dash ilga.gov prints
            "Edgar González, Jr. - Michael Crawford",
            ["Edgar González, Jr.", "Michael Crawford"],
        ),
        (  # Sr. with and without the dot
            "Sen. Pat Ray, Sr.-Mattie Hunter-Dan Swanson",
            ["Pat Ray, Sr.", "Mattie Hunter", "Dan Swanson"],
        ),
        (
            "Pat Ray, Sr-Mattie Hunter",
            ["Pat Ray, Sr", "Mattie Hunter"],
        ),
        (  # SB 2801 / HB 5151: II and III, a roman numeral, no dot
            "Sen. Elgie R. Sims, Jr.-Mattie Hunter-Bob Morgan, Napoleon Harris, III-Rachel Ventura",
            [
                "Elgie R. Sims, Jr.",
                "Mattie Hunter",
                "Bob Morgan",
                "Napoleon Harris, III",
                "Rachel Ventura",
            ],
        ),
        (  # a multi-sponsor line with a suffix in the middle (dash after it) and at the end (no dash)
            "Rep. Curtis J. Tarver, II-Edgar González, Jr.-Theresa Mah, Ann M. Williams, Jaime M. Andrade, Jr.",
            [
                "Curtis J. Tarver, II",
                "Edgar González, Jr.",
                "Theresa Mah",
                "Ann M. Williams",
                "Jaime M. Andrade, Jr.",
            ],
        ),
        (  # the person after the dash has a hyphenated name, or a suffix of their own
            "Rep. Li Arellano, Jr.-Jehan Gordon-Booth-Michael J. Coffey, Jr., Mary Edly-Allen",
            [
                "Li Arellano, Jr.",
                "Jehan Gordon-Booth",
                "Michael J. Coffey, Jr.",
                "Mary Edly-Allen",
            ],
        ),
        (  # a hyphenated given name after the dash stays whole
            "Rep. Dan Swanson, Jr.-Eva-Dina Delgado, Kam Buckner",
            ["Dan Swanson, Jr.", "Eva-Dina Delgado", "Kam Buckner"],
        ),
    ],
)
def test_suffix_then_dash_keeps_the_suffix_with_the_person_before_it(text, expected):
    assert repo.split_names(text) == expected
    assert not [n for n in repo.split_names(text) if re.match(r"^(Jr|Sr|I+)\.?-", n)]


@pytest.mark.parametrize(
    "text, expected",
    [  # no suffix-dash: unchanged
        ("Mary Smith-Jones, Rita Mayfield", ["Mary Smith-Jones", "Rita Mayfield"]),
        (
            "Rep. Jehan Gordon-Booth-Debbie Meyers-Martin",
            ["Jehan Gordon-Booth", "Debbie Meyers-Martin"],
        ),
        (  # a suffix with no dash, in the middle and at the end
            "Maurice A. West, II, Marcus C. Evans, Jr. and Napoleon Harris III",
            ["Maurice A. West, II", "Marcus C. Evans, Jr.", "Napoleon Harris III"],
        ),
        (  # a suffix as the very first piece is not a person to attach to
            "Jr.-Michael Crawford",
            ["Jr.-Michael Crawford"],
        ),
    ],
)
def test_names_without_a_suffix_dash_are_unchanged(text, expected):
    assert repo.split_names(text) == expected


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


TEXT_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "il_open1314")


def text_fixture(name):
    with open(os.path.join(TEXT_DIR, name), "rb") as f:
        return f.read().decode("latin-1")


def empty_folder():
    return '<html><body><pre><A HREF="/Legislation/104/">[To Parent Directory]</A><br><br></pre></body></html>'


# the real HB folder listing (rows of bills 1 to 100), the real small folders, and empty SB and HR folders
TEXT_LISTINGS_DEFAULT = {
    "HB": text_fixture("HB-listing-bills-1-to-100.html"),
    "SB": empty_folder(),
    "HR": empty_folder(),
}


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


def raise_status(url, status):
    response = type(
        "R",
        (),
        {"status_code": status, "url": url, "text": "", "reason": "x", "headers": {}},
    )()
    raise scrapelib.HTTPError(response)


def paths(urls):
    """The requested URLs as paths under /Legislation/104/, e.g. 'BillStatus/XML/10400HB0001.xml' or 'HB/'."""
    return [u.split("/Legislation/104/")[1] for u in urls]


class Net:
    """The repository, as fakes: a listing and files; anything else answers 404; an optional status per file."""

    def __init__(self, listing_html, files, statuses=None, text_listings=None):
        self.listing_html, self.files, self.statuses, self.urls = (
            listing_html,
            files,
            statuses or {},
            [],
        )
        # OPEN-1314: the type folders' listings, by folder name (the real HB one by default; the other folders are empty)
        self.text_listings = (
            TEXT_LISTINGS_DEFAULT if text_listings is None else text_listings
        )

    def get(self, url, **kw):
        self.urls.append(url)
        if url.endswith("/BillStatus/XML/"):
            return Resp(text=self.listing_html)
        folder = re.fullmatch(r".*/Legislation/104/([A-Z]+)/", url)
        if folder:
            if self.text_listings.get(folder.group(1)) is None:
                raise_status(url, 404)
            return Resp(text=self.text_listings[folder.group(1)])
        name = url.rsplit("/", 1)[1]
        status = self.statuses.get(name)
        if status or name not in self.files:
            raise_status(url, status or 404)
        return Resp(content=self.files[name])


REAL = {
    n: fixture(n) for n in ("10400HB0001.xml", "10400HR0001.xml", "10400SB2111.xml")
}


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """OPEN-1558: no test sleeps; the seconds the reader would have waited are collected here."""
    slept = []
    monkeypatch.setattr(repository_bills, "sleep", slept.append)
    return slept


class FlakyNet(Net):
    """Net, except that the named file (or folder, by its name, e.g. 'HB/') answers the given statuses in turn first, then the real answer."""

    def __init__(self, *args, flaky, **kw):
        super().__init__(*args, **kw)
        self.flaky = {k: list(v) for k, v in flaky.items()}

    def get(self, url, **kw):
        key = url.rsplit("/", 1)[1] or url.rsplit("/", 2)[1] + "/"
        if self.flaky.get(key):
            self.urls.append(url)
            raise_status(url, self.flaky[key].pop(0))
        return super().get(url, **kw)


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


def is_committee(o):
    """OPEN-1608: the committee events (tally-only) among a run's objects; the floor events are everything else."""
    return o._type == "vote_event" and o.motion_classification == ["committee-passage"]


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
    assert all(u.startswith("https://ftp.ilga.gov/Legislation/104/") for u in net.urls)
    assert paths(
        net.urls
    ) == [  # OPEN-1314: each type folder's listing is read once, after the first bill of that type
        "BillStatus/XML/",
        "BillStatus/XML/10400HB0001.xml",
        "HB/",
        "BillStatus/XML/10400SB2111.xml",
        "SB/",
        "BillStatus/XML/10400HR0001.xml",
        "HR/",
    ]
    bills = {o.identifier: o for o in objects if o._type == "bill"}
    assert {k: v.classification for k, v in bills.items()} == {
        "HB 1": ["bill"],
        "SB 2111": ["bill"],
        "HR 1": ["resolution"],
    }
    votes = [o for o in objects if o._type == "vote_event" and not is_committee(o)]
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
        scraper.not_recorded == 1
    )  # the motion to suspend a rule: counted and reported, not recorded (OPEN-1608: the 8 committee votes are recorded)
    assert any("1 procedural vote(s)" in i for i in scraper.infos)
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
    assert (
        len(objects) == 3 + 4 + 8
    )  # 3 bills, 4 floor votes, 8 committee votes (OPEN-1608)
    for obj in objects:
        obj.validate()


def test_the_run_stops_at_the_first_refusal_and_makes_no_further_request():
    for status in (401, 403, 429):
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
        assert paths(net.urls) == [
            "BillStatus/XML/",
            "BillStatus/XML/10400HB0001.xml",
            "HB/",
            "BillStatus/XML/10400HB0002.xml",
        ]


def test_a_missing_file_is_skipped_but_five_in_a_row_stop_the_run():
    names = [f"10400HB{n:04d}.xml" for n in range(1, 8)]
    net = Net(listing(*[row(n) for n in names]), {names[0]: REAL["10400HB0001.xml"]})
    with pytest.raises(scrapelib.HTTPError):
        run(net)
    # the listing, the one good file and its type folder, then five 404s
    assert len(net.urls) == 1 + 1 + 1 + 5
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
    assert [o._type for o in objects if not is_committee(o)].count("vote_event") == 3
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
    assert paths(net.urls) == [
        "BillStatus/XML/",
        "BillStatus/XML/10400SB2111.xml",
        "SB/",
    ]


def test_the_start_marker_limits_the_files_read():
    net = Net(
        listing(
            row("10400HB0001.xml", "1/1/2025 1:00 AM"),
            row("10400SB2111.xml", "11/29/2026 6:00 AM"),
        ),
        REAL,
    )
    run(net, start="2026-11-29T12:00:00")
    assert paths(net.urls) == [
        "BillStatus/XML/",
        "BillStatus/XML/10400SB2111.xml",
        "SB/",
    ]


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


PROBE_TOP = listing(
    row("102", folder=True), row("104", folder=True), row("105", folder=True)
)
DECLARED_LABELS = [
    "102nd General Assembly (2021-2022)",
    "104th General Assembly (2025-2026)",
]


@pytest.mark.parametrize("status", [404, 500, 502, 503, 504])
def test_an_undeclared_folder_answering_404_or_5xx_is_skipped_with_a_warning(
    monkeypatch, caplog, status
):
    """OPEN-1396: the probe's real shape (a Legislation/ listing naming 105 and a 500 for Legislation/105/BillStatus/XML/)
    must give the declared sessions, not raise."""
    with caplog.at_level("WARNING", logger="openstates"):
        labels, seen = session_labels(
            monkeypatch, PROBE_TOP, {105: FakeResponse("", status)}
        )
    assert labels == DECLARED_LABELS
    assert seen[1:] == ["https://ftp.ilga.gov/Legislation/105/BillStatus/XML/"]
    assert any(
        "105th" in r.getMessage() and str(status) in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.parametrize("status", [401, 403, 429, 400, 410])
def test_a_refusal_or_throttle_on_an_undeclared_folder_still_stops_the_run(
    monkeypatch, status
):
    with pytest.raises(RuntimeError, match=str(status)):
        session_labels(monkeypatch, PROBE_TOP, {105: FakeResponse("", status)})


def test_a_connection_error_on_an_undeclared_folder_still_stops_the_run(monkeypatch):
    import il

    def fake_get(url, **kwargs):
        if url.endswith("/Legislation/"):
            return FakeResponse(PROBE_TOP)
        raise ConnectionError("reset")

    monkeypatch.setattr(il.checked_requests, "get", fake_get)
    with pytest.raises(ConnectionError):
        il.Illinois.get_session_list(il.Illinois.__new__(il.Illinois))


def test_declared_folders_are_never_asked_so_a_5xx_there_cannot_matter(monkeypatch):
    labels, seen = session_labels(monkeypatch, listing(row("104", folder=True)), {})
    assert labels == ["104th General Assembly (2025-2026)"]
    assert seen == ["https://ftp.ilga.gov/Legislation/"]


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
                folder = re.fullmatch(r"/Legislation/104/([A-Z]+)/", self.path)
                if self.path.endswith("/BillStatus/XML/"):
                    body = listing_html.encode("latin-1")
                elif folder:
                    body = TEXT_LISTINGS_DEFAULT.get(folder.group(1), "").encode(
                        "latin-1"
                    )
                else:
                    body = files.get(name)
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
    assert len([o for o in objects if o._type == "vote_event"]) == 4 + 8
    assert len([o for o in objects if is_committee(o)]) == 8
    assert scraper.not_recorded == 1
    assert [r.split("/Legislation/104/")[1] for r in server.requests] == [
        "BillStatus/XML/",
        "BillStatus/XML/10400HB0001.xml",
        "HB/",
        "BillStatus/XML/10400SB2111.xml",
        "SB/",
        "BillStatus/XML/10400HR0001.xml",
        "HR/",
    ]


@pytest.mark.parametrize("status", [401, 403, 429])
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
    names = [r.split("/Legislation/104/")[1] for r in server.requests]
    assert names == [
        "BillStatus/XML/",
        "BillStatus/XML/10400HB0001.xml",
        "HB/",
        "BillStatus/XML/10400SB2111.xml",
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
    # 7 requests (the listing, three files and three type folders) at 120 a minute: six gaps of 0.5 s at least
    assert elapsed >= 2.9


# ── OPEN-1314: version links from the type folders' listings ───────────────────────────────────────────────────────────
# Fixtures in fixtures/il_open1314/ are byte-exact reads of ftp.ilga.gov on 2026-12-05 (public data; plain GETs): the first 16,429 bytes of
# Legislation/104/HB/ (every row of bills HB 1 to HB 100, in the listing's own order) and the whole HJR, HJRCA, SJR and SJRCA folders.
TEXT_SHA256 = {
    "HB-listing-bills-1-to-100.html": "b41094192278fa529a275ab8fa417f7a795658c13130849e44fe5e403af08168",
    "HJR-listing.html": "a37d00ff927868350fc35b9c0912f949748271c8bf5a7eb642dc042d3fc94bb5",
    "HJRCA-listing.html": "6733fe11a6691bc8a110da90bffd95798c938a5cc052f0944942c53573f28049",
    "SJR-listing.html": "9e1caf6016703b985f59e6781c019119a73808a086b67a23ba10bb6ab89611fb",
    "SJRCA-listing.html": "3f8e0e28143a7db54341a6c134cb0b9bed07858e626bd8d7505c3aa38f75f7c5",
}
BASE = "https://ftp.ilga.gov/Legislation/104/HB/"


@pytest.mark.parametrize("name", TEXT_SHA256)
def test_the_text_listing_fixtures_are_the_saved_pages_byte_for_byte(name):
    with open(os.path.join(TEXT_DIR, name), "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == TEXT_SHA256[name]


def test_the_real_hb_listing_gives_every_bill_its_introduced_text_and_the_printings_the_names_say():
    raw = text_fixture("HB-listing-bills-1-to-100.html")
    parsed = repo.parse_text_listing(raw, 104)
    # the expectation comes from the raw file names by a different route (a regex over the bytes), not from the parser
    names = re.findall(r'HREF="/Legislation/104/HB/(10400HB\d{4}[a-z0-9]*\.htm)"', raw)
    assert len(names) == 154
    assert sorted(n["name"] for p in parsed.values() for n in p) == sorted(names)
    assert sorted(k[1] for k in parsed) == list(range(1, 101))
    assert all(
        p[0]["kind"] == "" for p in parsed.values()
    )  # the earliest printing is the introduced text
    assert sum(1 for p in parsed.values() if any(x["kind"] for x in p)) == 22


def test_the_real_hb_22_has_six_printings_in_a_fixed_order_not_the_listings_file_times():
    parsed = repo.parse_text_listing(
        text_fixture("HB-listing-bills-1-to-100.html"), 104
    )
    assert [repo.text_link(p) for p in parsed[("HB", 22)]] == [
        ("version", "Introduced"),
        ("version", "House Amendment 001"),
        ("version", "Senate Amendment 001"),
        ("version", "Senate Amendment 002"),
        ("version", "Engrossed"),
        ("version", "Enrolled"),
    ]
    # the order does not follow the file times (the real HB 22 listing dates the Senate amendments after the engrossed text)
    raw = text_fixture("HB-listing-bills-1-to-100.html")
    assert re.search(r"4/9/2025\s+5:39 PM\s+\d+\s+<A[^>]*>10400HB0022eng\.htm", raw)
    assert re.search(r"5/26/2025\s+2:27 PM\s+\d+\s+<A[^>]*>10400HB0022sam001\.htm", raw)


def test_the_real_folders_hold_the_prefixes_the_folder_map_says():
    for fixture_name, folder in (
        ("HJR-listing.html", "HJR"),
        ("HJRCA-listing.html", "HJRCA"),
        ("SJR-listing.html", "SJR"),
        ("SJRCA-listing.html", "SJRCA"),
    ):
        raw = text_fixture(fixture_name)
        hrefs = re.findall(
            r'HREF="/Legislation/104/([A-Z]+)/(10400[A-Z]+\d+\.htm)"', raw
        )
        assert hrefs and {h[0] for h in hrefs} == {folder}
        for prefix in {re.match(r"10400([A-Z]+)", h[1]).group(1) for h in hrefs}:
            assert repo.text_listing_url("https://x", 104, prefix) == (
                f"https://x/Legislation/104/{folder}/"
            )
    assert repo.text_listing_url("https://x", 104, "EO") is None


def test_governors_messages_and_veto_motions_are_documents_and_re_enrolled_is_a_version():
    # (the file times below are the real ones; the order asserted is the fixed one, not the times)
    # the rows are the real HB 2568 rows (and HB 111's governor's message) from the full listing read on 2026-12-05
    rows = "".join(
        f' {when} 1234 <A HREF="/Legislation/104/HB/{n}">{n}</A><br>'
        for when, n in (
            ("2/4/2025 10:01 PM", "10400HB2568.htm"),
            ("10/14/2025 12:19 PM", "10400HB2568avm001.htm"),
            ("8/8/2025 1:25 PM", "10400HB2568gms.htm"),
            ("10/29/2025 12:09 PM", "10400HB2568ren.htm"),
            ("5/31/2025 8:37 PM", "10400HB2568enr.htm"),
        )
    )
    parsed = repo.parse_text_listing(rows, 104)
    assert [repo.text_link(p) for p in parsed[("HB", 2568)]] == [
        ("version", "Introduced"),
        ("version", "Enrolled"),
        ("version", "Re-Enrolled"),
        ("document", "Governor's Message"),
        ("document", "Amendatory Veto Motion 001"),
    ]


def test_other_sessions_and_unknown_file_kinds_are_not_read_as_printings():
    rows = "".join(
        f' 1/9/2025 4:07 PM 100 <A HREF="/Legislation/104/HB/{n}">{n}</A><br>'
        for n in (
            "10400HB0001.htm",
            "10300HB0002.htm",
            "10401HB0003.htm",
            "10400HB0004zzz.htm",
            "10400HB0005.pdf",
        )
    )
    assert list(repo.parse_text_listing(rows, 104)) == [("HB", 1)]


def test_hb_1_from_the_real_files_carries_its_introduced_text_as_a_version_link():
    objects, _ = run(Net(listing(row("10400HB0001.xml")), REAL))
    bill = [o for o in objects if o._type == "bill"][0]
    assert [(v["note"], v["links"]) for v in bill.versions] == [
        (
            "Introduced",
            [{"url": BASE + "10400HB0001.htm", "media_type": "text/html"}],
        )
    ]
    assert bill.documents == []
    bill.validate()


def test_a_bill_with_amendments_and_a_final_text_gets_all_of_them_in_the_fixed_order():
    xml = REAL["10400HB0001.xml"].replace(
        b"Bill Status for HB 1 ", b"Bill Status for HB 22"
    )
    objects, _ = run(Net(listing(row("10400HB0022.xml")), {"10400HB0022.xml": xml}))
    bill = [o for o in objects if o._type == "bill"][0]
    assert [
        (v["note"], v["links"][0]["url"].rsplit("/", 1)[1]) for v in bill.versions
    ] == [
        ("Introduced", "10400HB0022.htm"),
        ("House Amendment 001", "10400HB0022ham001.htm"),
        ("Senate Amendment 001", "10400HB0022sam001.htm"),
        ("Senate Amendment 002", "10400HB0022sam002.htm"),
        ("Engrossed", "10400HB0022eng.htm"),
        ("Enrolled", "10400HB0022enr.htm"),
    ]
    bill.validate()


def test_a_hundred_real_bills_all_get_text_links_and_only_inside_the_hb_folder():
    scraper = construct()
    scraper.get = Net("", {}).get
    scraper.warning = lambda *a: None
    with_links = 0
    for number in range(1, 101):
        printings = scraper.text_printings(104, "HB", number)
        assert printings and printings[0]["url"] == f"{BASE}10400HB{number:04d}.htm"
        assert all(p["url"].startswith(BASE) for p in printings)
        with_links += 1
    assert with_links == 100


def test_each_type_folder_is_read_once_however_many_bills_it_holds():
    names = [f"10400HB{n:04d}.xml" for n in range(1, 4)]
    net = Net(
        listing(*[row(n) for n in names]), {n: REAL["10400HB0001.xml"] for n in names}
    )
    run(net)
    assert paths(net.urls).count("HB/") == 1


@pytest.mark.parametrize("status", [401, 403, 429])
def test_a_refusal_on_a_type_folder_stops_the_run_like_any_other_request(status):
    net = Net(
        listing(row("10400HB0001.xml"), row("10400HB0002.xml")),
        {n: REAL["10400HB0001.xml"] for n in ("10400HB0001.xml", "10400HB0002.xml")},
    )
    original = net.get

    def get(url, **kw):
        if url.endswith("/HB/"):
            net.urls.append(url)
            raise_status(url, status)
        return original(url, **kw)

    net.get = get
    with pytest.raises(scrapelib.HTTPError):
        run(net)
    assert paths(net.urls) == [
        "BillStatus/XML/",
        "BillStatus/XML/10400HB0001.xml",
        "HB/",
    ]


def test_a_folder_that_cannot_be_read_is_a_warning_and_the_bills_are_still_recorded():
    net = Net(
        listing(row("10400HB0001.xml"), row("10400HB0002.xml")),
        {n: REAL["10400HB0001.xml"] for n in ("10400HB0001.xml", "10400HB0002.xml")},
        text_listings={},  # every folder answers 404
    )
    objects, scraper = run(net)
    bills = [o for o in objects if o._type == "bill"]
    assert len(bills) == 2 and all(b.versions == [] for b in bills)
    assert [w for w in scraper.warnings if "no text links" in w] == [
        "https://ftp.ilga.gov/Legislation/104/HB/ answered 404: no text links for this folder"
    ]
    assert paths(net.urls).count("HB/") == 1  # asked once, not once per bill


def test_a_real_run_with_the_real_client_asks_the_type_folder_and_stores_the_link():
    with LocalRepository(FILES3, LISTING3) as server:
        scraper = real_scraper(server.url)
        objects = list(scraper.scrape(session="104th"))
    hb1 = [o for o in objects if o._type == "bill" and o.identifier == "HB 1"][0]
    assert [v["links"][0]["url"] for v in hb1.versions] == [
        f"{server.url}/Legislation/104/HB/10400HB0001.htm"
    ]


def test_an_unclassified_prefix_makes_no_folder_request_and_no_extra_warning():
    other = REAL["10400SB2111.xml"].replace(
        b"Bill Status for SB 2111", b"Bill Status for EO 16"
    )
    net = Net(listing(row("10400EO0016.xml")), {"10400EO0016.xml": other})
    objects, scraper = run(net)
    assert objects == [] and paths(net.urls) == [
        "BillStatus/XML/",
        "BillStatus/XML/10400EO0016.xml",
    ]
    assert not any("text folder" in w for w in scraper.warnings)


def test_every_note_the_reader_emits_is_placed_by_cores_stage_table_in_the_lifecycle_order():
    # core ranks a version by its note, not by the order links were added; this pins that the notes we emit (the real HB 22's
    # six printings) are ones it places, introduced before the amendments, before engrossed, before enrolled
    from openstates.utils.version_ordering import note_stage

    parsed = repo.parse_text_listing(
        text_fixture("HB-listing-bills-1-to-100.html"), 104
    )
    notes = [repo.text_link(p)[1] for p in parsed[("HB", 22)]]
    stages = [note_stage(n)[0] for n in notes]
    assert stages == sorted(stages) and len(set(stages)) == 4


TWO = {n: REAL["10400HB0001.xml"] for n in ("10400HB0001.xml", "10400HB0002.xml")}
TWO_LISTING = listing(row("10400HB0001.xml"), row("10400HB0002.xml"))


def test_a_503_on_a_bill_file_is_waited_out_and_asked_again_then_the_run_goes_on(waits):
    net = FlakyNet(TWO_LISTING, TWO, flaky={"10400HB0002.xml": [503]})
    objects, scraper = run(net)
    assert len([o for o in objects if o._type == "bill"]) == 2
    assert waits == [30]
    assert paths(net.urls).count("BillStatus/XML/10400HB0002.xml") == 2
    assert any("answered 503: waiting 30 s" in w for w in scraper.warnings)


def test_three_503s_in_a_row_are_waited_out_with_growing_waits_and_the_fourth_attempt_succeeds(
    waits,
):
    net = FlakyNet(TWO_LISTING, TWO, flaky={"10400HB0002.xml": [503, 503, 503]})
    objects, _ = run(net)
    assert len([o for o in objects if o._type == "bill"]) == 2
    assert waits == [30, 60, 120]


def test_four_503s_in_a_row_still_stop_the_run_after_three_waits_and_nothing_is_skipped(
    waits,
):
    net = FlakyNet(
        listing(row("10400HB0001.xml"), row("10400HB0002.xml"), row("10400HB0003.xml")),
        {**TWO, "10400HB0003.xml": REAL["10400HB0001.xml"]},
        flaky={"10400HB0002.xml": [503, 503, 503, 503]},
    )
    with pytest.raises(scrapelib.HTTPError) as caught:
        run(net)
    assert caught.value.response.status_code == 503
    assert waits == [30, 60, 120]
    assert paths(net.urls).count("BillStatus/XML/10400HB0002.xml") == 4
    assert "BillStatus/XML/10400HB0003.xml" not in paths(net.urls)


@pytest.mark.parametrize("status", [401, 403, 429])
def test_a_refusal_is_never_waited_out(status, waits):
    net = FlakyNet(TWO_LISTING, TWO, flaky={"10400HB0002.xml": [status]})
    with pytest.raises(scrapelib.HTTPError):
        run(net)
    assert waits == []
    assert paths(net.urls).count("BillStatus/XML/10400HB0002.xml") == 1


def test_a_404_is_skipped_as_before_and_never_waited_out(waits):
    net = Net(TWO_LISTING, {"10400HB0001.xml": REAL["10400HB0001.xml"]})
    objects, scraper = run(net)
    assert len([o for o in objects if o._type == "bill"]) == 1
    assert waits == []
    assert paths(net.urls).count("BillStatus/XML/10400HB0002.xml") == 1


def test_a_503_on_the_bill_listing_and_on_a_type_folder_is_waited_out_too(waits):
    net = FlakyNet(TWO_LISTING, TWO, flaky={"XML/": [503], "HB/": [503]})
    objects, _ = run(net)
    assert len([o for o in objects if o._type == "bill"]) == 2
    assert waits == [30, 30]


def test_a_type_folder_that_keeps_answering_503_still_stops_the_run(waits):
    net = FlakyNet(TWO_LISTING, TWO, flaky={"HB/": [503] * 4})
    with pytest.raises(scrapelib.HTTPError):
        run(net)
    assert waits == [30, 60, 120]


def test_a_503_that_never_clears_is_asked_four_times_by_the_real_client_then_ends_the_run(
    waits,
):
    with LocalRepository(FILES3, LISTING3, answers={"10400SB2111.xml": 503}) as server:
        scraper = real_scraper(server.url)
        got = []
        with pytest.raises(scrapelib.HTTPError):
            for obj in scraper.scrape(session="104th"):
                got.append(obj)
    names = [r.split("/Legislation/104/")[1] for r in server.requests]
    assert names == [
        "BillStatus/XML/",
        "BillStatus/XML/10400HB0001.xml",
        "HB/",
        "BillStatus/XML/10400SB2111.xml",
        "BillStatus/XML/10400SB2111.xml",
        "BillStatus/XML/10400SB2111.xml",
        "BillStatus/XML/10400SB2111.xml",
    ]
    assert waits == [30, 60, 120]
    assert [o.identifier for o in got if o._type == "bill"] == ["HB 1"]
