"""OPEN-1138: Illinois' public file repository (https://ftp.ilga.gov/), the route the legislature itself names for automated
clients: ilga.gov blocks them on purpose ("Automated Request Blocked"), and this repository is "synchronized nightly from ILGA
production systems". Plain HTTPS on 443.

What the repository carries for bills (read by Onboard New States, 2026-12-01; `Legislation/<GA>/BillStatus/XML/`, one XML file per
bill, resolution or amendment, e.g. `10400HB0001.xml`):

    <xml><title/> <shortdesc/> <sponsor><sponsorhead1/><sponsors/>[<sponsorhead2/><altsponsors/>]</sponsor> <lastaction/>
    <synopsis>...</synopsis> <actions> statusdate, chamber, action  (a FLAT run of repeated triples) </actions></xml>

Vote COUNTS appear only inside an action's text ("Third Reading - Passed; 048-004-000"); the repository holds no named voters.

Tested on the byte-exact saved files (tests/fixtures/il_open1138/: HB 1, HR 1, SB 2111 and the head of the listing, 2026-12-01). Not settled
by any saved file: the listing's clock zone (a one-day re-read margin covers it), the title forms of joint resolutions and constitutional
amendments, and the appointment (AM) and executive-order (EO) files.
"""
import datetime
import re

import lxml.etree
import lxml.html

REPOSITORY = "https://ftp.ilga.gov"
# At most about two requests a second, one run at a time (OPEN-1138): the repository is small-scale infrastructure.
REQUESTS_PER_MINUTE = 120
# A refusal, throttle or outage ends the run at once; other errors on single files are skipped, but never more than this many in a row.
STOP_STATUSES = (401, 403, 429, 503)
MAX_CONSECUTIVE_ERRORS = 5
# OPEN-1558: a 503 (an outage, not a refusal) is waited out this many seconds, once per entry, before the same request is asked again;
# a 503 after the last wait ends the run exactly as before. 401, 403 and 429 are never retried.
RETRY_503_WAITS = (30, 60, 120)
# The listing's times are the server's own clock, whose zone is not stated: re-read files changed in the day before the marker too.
LISTING_MARGIN = datetime.timedelta(days=1)

# <GA><session suffix><type><number>.xml, e.g. 10400HB0001.xml; suffix 00 is the regular session
FILE_RE = re.compile(
    r"(?P<ga>\d{3})(?P<suffix>\d{2})(?P<prefix>[A-Z]+)(?P<number>\d+)\.xml",
    re.IGNORECASE,
)
# a classic IIS directory-listing row: "11/29/2026 11:20 PM       10156 <A HREF="/path/name.xml">name.xml</A>"
LISTING_ROW_RE = re.compile(
    r"(?P<date>\d{1,2}/\d{1,2}/\d{4})\s+(?P<time>\d{1,2}:\d{2}\s*[AP]M)\s+(?P<size>&lt;dir&gt;|<dir>|\d+)\s*"
    r"<A\s+HREF=\"(?P<href>[^\"]+)\">(?P<name>[^<]+)</A>",
    re.IGNORECASE,
)

# the order bills are read in: bills first, then resolutions, then the rest, so a bounded probe sample is made of bills
PREFIX_ORDER = (
    "HB",
    "SB",
    "HR",
    "SR",
    "HJ",
    "SJ",
    "HC",
    "SC",
)  # the FILE name's prefix (HJ, SJ, HC, SC are listed by Onboard New States)

# the identifier's prefix in the XML title ("Bill Status for HB 1") -> the classification. HB, SB (HB 1) and HR (HR 1) are seen in saved
# files; the joint-resolution and constitutional-amendment forms are not (no such file saved yet): both the file-name and the long form are
# listed, and a title with another prefix is skipped with a warning, never guessed.
CLASSIFICATION = {
    "HB": "bill",
    "SB": "bill",
    "HR": "resolution",
    "SR": "resolution",
    "HJ": "joint resolution",
    "SJ": "joint resolution",
    "HJR": "joint resolution",
    "SJR": "joint resolution",
    "HC": "constitutional amendment",
    "SC": "constitutional amendment",
    "HJRCA": "constitutional amendment",
    "SJRCA": "constitutional amendment",
}

VOTE_COUNTS_RE = re.compile(r"(?P<yes>\d{3})-(?P<no>\d{3})-(?P<present>\d{3})")


def ordinal(n):
    suffix = (
        "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    )
    return f"{n}{suffix}"


def ga_number(session):
    """The General Assembly number of a session identifier ("104th" -> 104), or None for a special session ("100th-special")."""
    match = re.fullmatch(r"(\d+)(?:st|nd|rd|th)", session or "")
    return int(match.group(1)) if match else None


def general_assembly_folders(listing_html):
    """The General Assembly numbers (folders named by number) in the `Legislation/` listing."""
    return sorted(
        {
            int(row["name"].strip("/"))
            for row in parse_listing(listing_html)
            if row["is_dir"] and row["name"].strip("/").isdigit()
        }
    )


def parse_listing(html):
    """[{"name", "modified": naive datetime or None, "size": int or None, "is_dir"}] for the rows of an IIS directory listing."""
    rows = []
    for match in LISTING_ROW_RE.finditer(html):
        clock = re.sub(r"\s+", " ", match.group("time").upper())
        try:
            modified = datetime.datetime.strptime(
                f"{match.group('date')} {clock}", "%m/%d/%Y %I:%M %p"
            )
        except ValueError:
            modified = None
        size = match.group("size")
        name = match.group("name").strip()
        rows.append(
            {
                "name": name,
                "modified": modified,
                "size": int(size) if size.isdigit() else None,
                "is_dir": not size.isdigit(),
            }
        )
    return rows


def bill_files(listing_html, ga, since=None):
    """The bill-status files of one General Assembly's regular session in the order to read them, newest-changed filtered by `since`
    (a naive datetime marker, or None for all): [{"name", "identifier"-prefix, "number", "modified"}]."""
    files = []
    for row in parse_listing(listing_html):
        match = FILE_RE.fullmatch(row["name"])
        if (
            row["is_dir"]
            or not match
            or int(match.group("ga")) != ga
            or match.group("suffix") != "00"
        ):
            continue
        if (
            since is not None
            and row["modified"] is not None
            and row["modified"] < since - LISTING_MARGIN
        ):
            continue
        files.append(
            {
                "name": row["name"],
                "prefix": match.group("prefix").upper(),
                "number": int(match.group("number")),
                "modified": row["modified"],
            }
        )

    def key(f):
        order = (
            PREFIX_ORDER.index(f["prefix"])
            if f["prefix"] in PREFIX_ORDER
            else len(PREFIX_ORDER)
        )
        return (order, f["prefix"], f["number"])

    return sorted(files, key=key)


# OPEN-1314: the bill TEXT is in the type folders next to BillStatus (`Legislation/<GA>/<folder>/`), one legacy `.htm` per printing, measured
# on the real HB listing (8,803 files, 5,847 bills, 2026-12-05): `<GA>00<type><number>.htm` is the introduced text (every bill has one),
# then `eng` (engrossed, 792), `enr` (enrolled, 484), `ren` (re-enrolled, 1), `ham###` / `sam###` (House / Senate amendment, 1,263 / 412),
# `gms` (governor's message, 3) and `avm###` (amendatory veto motion, 1). The bill-status XML names none of them, so the listing is the
# only record of which printings exist. The folder is not always the file prefix: HJ -> HJR, SJ -> SJR, HC -> HJRCA, SC -> SJRCA.
TEXT_FOLDERS = {
    "HB": "HB",
    "SB": "SB",
    "HR": "HR",
    "SR": "SR",
    "HJ": "HJR",
    "SJ": "SJR",
    "HC": "HJRCA",
    "SC": "SJRCA",
}
TEXT_FILE_RE = re.compile(
    r"(?P<ga>\d{3})(?P<suffix>\d{2})(?P<prefix>[A-Z]+)(?P<number>\d+)"
    r"(?P<kind>eng|enr|ren|gms|ham\d+|sam\d+|avm\d+)?\.htm",
    re.IGNORECASE,
)
_KIND_NAMES = {
    "": "Introduced",
    "eng": "Engrossed",
    "enr": "Enrolled",
    "ren": "Re-Enrolled",
}
_AMENDMENT_NAMES = {"ham": "House Amendment", "sam": "Senate Amendment"}
# a printing of the bill itself is a version; the governor's message and an amendatory veto motion are documents about it
_DOCUMENT_NAMES = {"gms": "Governor's Message", "avm": "Amendatory Veto Motion"}
_KIND_RANK = {
    "": 0,
    "ham": 1,
    "sam": 2,
    "eng": 3,
    "enr": 4,
    "ren": 5,
    "gms": 6,
    "avm": 7,
}


def text_listing_url(repository, ga, prefix):
    """The type folder of a bill-status file prefix (e.g. HJ -> .../Legislation/104/HJR/), or None for a prefix with no known folder."""
    folder = TEXT_FOLDERS.get(prefix.upper())
    return f"{repository}/Legislation/{ga}/{folder}/" if folder else None


def parse_text_listing(html, ga):
    """{(PREFIX, number): [{"name", "kind" ("", "eng", "ham001"...)}]} for the regular-session printings in a type folder's listing,
    each bill's in a fixed order (introduced, House then Senate amendments, engrossed, enrolled, re-enrolled, then the documents). The
    order is not a claim about which text is latest: core ranks a version by its note ("Introduced", "House Amendment 001",
    "Engrossed"..., `version_ordering.note_stage`) and drops amendment papers from the lineage by their text (ddp_states/il.py), never by
    the order the links were added; the listing's file times are mutable, so they are not read."""
    found = {}
    for row in parse_listing(html):
        match = TEXT_FILE_RE.fullmatch(row["name"])
        if (
            row["is_dir"]
            or not match
            or int(match.group("ga")) != ga
            or match.group("suffix") != "00"
        ):
            continue
        kind = (match.group("kind") or "").lower()
        key = (match.group("prefix").upper(), int(match.group("number")))
        found.setdefault(key, []).append({"name": row["name"], "kind": kind})
    for printings in found.values():
        printings.sort(
            key=lambda p: (_KIND_RANK[p["kind"].rstrip("0123456789")], p["kind"])
        )
    return found


def text_link(printing):
    """("version" | "document", note) for one printing from `parse_text_listing`."""
    kind = printing["kind"]
    letters = kind.rstrip("0123456789")
    number = kind[len(letters) :]
    if letters in _DOCUMENT_NAMES:
        return "document", f"{_DOCUMENT_NAMES[letters]} {number}".strip()
    if letters in _AMENDMENT_NAMES:
        return "version", f"{_AMENDMENT_NAMES[letters]} {number}"
    return "version", _KIND_NAMES[kind]


def _text(element, tag):
    found = element.find(tag) if element is not None else None
    return " ".join("".join(found.itertext()).split()) if found is not None else ""


def to_iso_date(value):
    return datetime.datetime.strptime(value.strip(), "%m/%d/%Y").strftime("%Y-%m-%d")


SUFFIXES = {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv"}
# a suffix that opens a comma piece and is followed by the dash that separates two chief sponsors: "Edgar González, Jr.-Michael Crawford"
# (or "Jr. - Michael Crawford") splits at the comma into "Edgar González" and "Jr.-Michael Crawford" (OPEN-1027)
SUFFIX_THEN_DASH = re.compile(r"^(jr\.?|sr\.?|ii|iii|iv)\s*-\s*(?=\S)", re.IGNORECASE)


def split_names(text):
    """Person names from the sponsor free text, as the repository prints it (HB 1: "Rep. La Shawn K. Ford and Rita Mayfield"; SB 2111:
    "Sen. Ram Villivalam-Celina Villanueva-Mike Porfirio-Robert Peters, Adriane L. Johnson, ... and Mike Simmons" and, for the other
    chamber, "(Rep. Eva-Dina Delgado-Kam Buckner-..., Jaime M. Andrade, Jr., ...)"). Titles and the wrapping parentheses are dropped; commas
    and "and" separate people; a suffix ("Jr.", with or without the dot, also when a dash follows it) stays with its person; a hyphen is a separator between people only when each side holds
    at least two words, so "Eva-Dina Delgado" and "Jehan Gordon-Booth" stay whole."""
    text = (text or "").strip().strip("()").strip()
    text = re.sub(r"\b(Reps?|Sens?|Representatives?|Senators?)\.?\s+", "", text)
    pieces = [
        p.strip() for p in re.split(r",\s*(?:and\s+)?|\s+and\s+", text) if p.strip()
    ]
    merged = []
    for piece in pieces:
        with_dash = SUFFIX_THEN_DASH.match(piece) if merged else None
        if merged and piece.lower().strip(".") in {x.strip(".") for x in SUFFIXES}:
            merged[-1] += ", " + piece
        elif with_dash:
            # the suffix belongs to the person before it; what follows the dash is the next person
            merged[-1] += ", " + with_dash.group(1)
            merged.append(piece[with_dash.end() :].strip())
        else:
            merged.append(piece)
    names = []
    for piece in merged:
        parts = piece.split("-")
        current = parts[0]
        for i, part in enumerate(parts[1:], start=1):
            # words after this hyphen up to the next one: a new person needs at least two, and so does the person it follows
            if (
                len(current.split(",")[0].split()) >= 2
                and len(part.split(",")[0].split()) >= 2
            ):
                names.append(current.strip())
                current = part
            else:
                current += "-" + part
        names.append(current.strip())
    return [n for n in names if n]


# Characters XML 1.0 forbids (every control character except tab, line feed and carriage return). The repository's files are single-byte
# (ISO-8859-1 declared), so removing these bytes never cuts into a character. HB 3350 holds a raw code 2 and was skipped as "not XML" (OPEN-1589).
INVALID_XML_BYTES = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def parse_bill_status(xml_bytes):
    """One bill-status file as a dict: identifier, prefix, title, sponsors [(name, "primary"|"cosponsor")], actions [{date, chamber,
    text}] (the flat statusdate/chamber/action triples), synopsis. Raises ValueError for a file that is not a bill status."""
    try:
        root = lxml.etree.fromstring(INVALID_XML_BYTES.sub(b"", xml_bytes))
    except lxml.etree.XMLSyntaxError as e:
        raise ValueError(f"not XML: {e}") from e
    title = _text(root, "title")
    match = re.search(
        r"Bill Status for\s+(?P<prefix>[A-Za-z]+)\s*(?P<number>\d+)", title
    )
    if not match:
        raise ValueError(f"no 'Bill Status for <bill>' in the title {title!r}")
    prefix = match.group("prefix").upper()
    sponsor = root.find("sponsor")
    sponsors = []
    if sponsor is not None:
        # the first name listed under the first head is the chief sponsor; the rest, and the second head's (the other chamber's), co-sponsor
        for tag in ("sponsors", "altsponsors"):
            for name in split_names(_text(sponsor, tag)):
                sponsors.append((name, "primary" if not sponsors else "cosponsor"))
    actions = []
    block = root.find("actions")
    children = list(block) if block is not None else []
    for i in range(0, len(children) - 2, 3):
        triple = children[i : i + 3]
        if [c.tag for c in triple] != ["statusdate", "chamber", "action"]:
            raise ValueError(
                f"actions are not statusdate/chamber/action triples at element {i} ({[c.tag for c in triple]})"
            )
        actions.append(
            {
                "date": to_iso_date("".join(triple[0].itertext())),
                "chamber": " ".join("".join(triple[1].itertext()).split()),
                "text": " ".join("".join(triple[2].itertext()).split()),
            }
        )
    return {
        "prefix": prefix,
        "number": int(match.group("number")),
        "identifier": f"{prefix} {int(match.group('number'))}",
        "title": _text(root, "shortdesc") or title,
        "sponsors": sponsors,
        "actions": actions,
        "synopsis": _text(root.find("synopsis"), "SynopsisText"),
    }


def action_chamber(label):
    return {"house": "lower", "senate": "upper"}.get((label or "").strip().lower())


def vote_counts(action_text):
    """(yes, no, present) from the counts an action's text carries ("Third Reading - Passed; 048-004-000"), or None."""
    match = VOTE_COUNTS_RE.search(action_text or "")
    return (
        (int(match.group("yes")), int(match.group("no")), int(match.group("present")))
        if match
        else None
    )


FAIL_WORDS = re.compile(
    r"\b(lost|failed|defeated|not adopted|refuses? to concur|non-?concur(?:s|red)?)\b",
    re.IGNORECASE,
)
PASS_WORDS = re.compile(r"\b(passed|adopted|concurs|concurred)\b", re.IGNORECASE)
# The actions that carry counts are of three kinds: committee votes ("Do Pass Transportation;  013-004-000", "House Floor Amendment No. 2
# Recommends Be Adopted Executive Committee;  008-004-000", "Approved for Consideration Rules Committee;  003-002-000"), procedural
# motions ("Motion to Suspend Rule 21 - Prevailed 075-039-000") and floor votes. Only the floor votes are recorded here: third reading
# and the concurrence vote, and a resolution's adoption. The committee and procedural ones are counted and reported, never guessed.
FLOOR_VOTE = re.compile(
    r"^(Third Reading\b|Resolution Adopted\b|.*\bConcurs?\b|.*\bConcurred\b|.*\bRefuses? to Concur\b)",
    re.IGNORECASE,
)


# OPEN-1027: the Senate committee's vote on the House's amendment ("House Floor Amendment No. 3 Motion To Concur Recommended Do Adopt
# Executive; 013-000-000") contains the word "Concur", but it is the committee's recommendation, not the chamber's concurrence vote:
# it is a tally-only committee vote (COMMITTEE_VOTE below). Only this exact wording is taken out of the floor family: the floor
# "Motion to Concur Recommends Be Adopted" and every other concurrence stay as they were.
COMMITTEE_CONCUR_DO_ADOPT = re.compile(
    r"^(?:(?:House|Senate) (?:Floor|Committee) Amendment No\. \d+ )?Motion To Concur Recommended Do Adopt\b",
    re.IGNORECASE,
)


def is_floor_vote(action_text):
    text = (action_text or "").strip()
    return (
        bool(FLOOR_VOTE.search(text))
        and not COMMITTEE_CONCUR_DO_ADOPT.match(text)
        and vote_counts(action_text) is not None
    )


# OPEN-1608: a committee's vote on a bill carries only its tally here (no names), in one of these shapes (every committee text with counts
# in the 104th General Assembly on the Mac replica, 2026-12-17): "Do Pass / Short Debate Executive Committee; 012-000-000",
# "Do Pass Transportation;  013-004-000", "House Floor Amendment No. 1 Recommends Be Adopted Rules Committee; 008-004-000",
# "Senate Floor Amendment No. 2 Recommend Do Adopt Transportation; 018-001-000", "Approved for Consideration Rules Committee; 005-000-000",
# "Motion To Concur Recommended Do Adopt Judiciary; 008-000-000" (OPEN-1027), "Be Adopted Public Health; 017-000-000", "Reported Back To Executive; 011-000-000", "Motion Do Pass - Lost Judiciary - Civil Committee;
# 003-014-001". Anything else with counts (a motion to suspend a rule, "Motion Prevailed", a reconsideration, a committee amendment's
# adoption) is still counted and not recorded.
COMMITTEE_VOTE = re.compile(
    r"^(?P<lead>(?:(?:House|Senate) (?:Floor|Committee) Amendment No\. \d+ )?"
    r"(?:(?:Motion To Concur Recommended Do Adopt|Recommends? Be Adopted|Recommend Do Adopt|Recommends? Do Pass|Do Pass|Be Adopted|Approved for Consideration|Reported Back To)"
    r"(?: as Amended)?(?: / (?:Short|Standard) Debate)?|Motion Do Pass - Lost))"
    r"\s+(?P<name>\S.*?)(?:\s+Committee)?\s*;\s*" + VOTE_COUNTS_RE.pattern + r"\s*$",
    re.IGNORECASE,
)


def committee_vote(action_text):
    """(committee name, "pass" or "fail") for a committee's tally-only vote, or None for any other text. The result is the committee's own
    wording (a do-pass or adopt recommendation passed; "Motion Do Pass - Lost" failed), never read off the counts."""
    text = " ".join((action_text or "").split())
    match = COMMITTEE_VOTE.match(text)
    if match is None or is_floor_vote(text):
        return None
    return match.group("name"), (
        "fail" if FAIL_WORDS.search(match.group("lead")) else "pass"
    )


def vote_result(action_text):
    """ "pass" or "fail" from the words of the action text, or None. The counts are never used to guess the outcome: a vote that needs a
    supermajority can fail with more yeas than nays, and the repository says what happened in words."""
    if FAIL_WORDS.search(action_text or ""):
        return "fail"
    if PASS_WORDS.search(action_text or ""):
        return "pass"
    return None
