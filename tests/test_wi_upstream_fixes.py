"""OPEN-1180: five upstream openstates-scrapers Wisconsin fixes our fork lacked, cherry-picked unchanged.

#5930 (the subject index matches the upper-case "REG" links; an adopted amendment is not also a passage; cosponsors read),
#6040 (subjects kept per session), #5979 (a referral committee kept on the action), #6031 (adopted amendments are amendment
versions), #6045 (the Speaker named in Assembly roll calls). The sixth named in the ticket, #5829 (Assembly not-voting
members), was already in our history; it is tested here too. Upstream added no tests: the pages below are CONSTRUCTED from
the shapes in those PR descriptions (the real pages were not read), so they pin the rule, not the site's markup.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import scrapelib  # noqa: E402
import wi  # noqa: E402
from openstates.scrape import Bill, VoteEvent  # noqa: E402
from wi.actions import Categorizer  # noqa: E402
from wi.bills import WIBillScraper  # noqa: E402

BASE = "https://docs.legis.wisconsin.gov"


def make(monkeypatch, pages=None):
    monkeypatch.setattr(
        WIBillScraper, "subjects", {}
    )  # a class-level dict: never leak between tests
    scraper = WIBillScraper(wi.Wisconsin(), "/tmp/wi-upstream-fixes-test")
    scraper._sleep = lambda s: None
    scraper.warnings = []
    scraper.warning = lambda m, *a: scraper.warnings.append(m % a if a else m)
    pages = pages or {}

    def fake_get(self, url, *a, **k):
        body = pages[url]
        return types.SimpleNamespace(
            text=body if isinstance(body, str) else body.decode(),
            content=body.encode() if isinstance(body, str) else body,
        )

    monkeypatch.setattr(scrapelib.Scraper, "get", fake_get)
    return scraper


# ── #5930: the subject index ─────────────────────────────────────────────────────────────────────────────────────────

INDEX = f"{BASE}/2025/related/subject_index/index"
INDEX2 = f"{BASE}/2025/related/subject_index/index2"


def subject_pages():
    p1 = f"""<html><body>
<div class="qsSubject">Aged, see also <a href="x">Senior citizens</a></div>
<a href="/document/session/2025/REG/AB718">Assembly Bill AB718</a>
<div class="qsSubject">Roads</div>
<a href="/document/session/2025/REG/SB5">Senate Bill SB5</a>
<a href="/document/session/2025/MY6/SB1">Senate Bill SB1</a>
<a href="{INDEX2}">Down</a></body></html>"""
    # the page's first bill has no subject heading above it: it belongs to the previous page's last subject
    p2 = f"""<html><body>
<a href="/document/session/2025/REG/AB9">Assembly Bill AB9</a>
<div class="qsSubject">Schools</div>
<a href="/document/session/2025/REG/AB10">Assembly Bill AB10</a>
<a href="{INDEX2}">Down</a></body></html>"""
    return {INDEX: p1, INDEX2: p2}


def test_the_subject_index_matches_the_upper_case_REG_links(monkeypatch):
    s = make(monkeypatch, subject_pages())

    subjects = s.scrape_subjects("2025", "reg")

    # "REG" links: every regular-session bill gets its nearest heading above it, without the "see also" tail
    assert dict(subjects) == {
        "AB718": ["Aged"],
        "SB5": ["Roads"],
        "AB9": [
            "Roads"
        ],  # carried over from the previous page, whole (not its first letter)
        "AB10": ["Schools"],
    }
    # a link to another session's slug (MY6) is not this session's
    assert "SB1" not in subjects


def test_the_subject_index_is_not_walked_and_no_bill_carries_subjects(monkeypatch):
    # OPEN-1111: the walk's 259 requests used up the run's budget before any bill's votes; Ramon chose no subject tags
    pages = {
        f"{BASE}/2025/proposals/reg/sen/bill": (
            '<html><ul class="infoLinks"><li><div class="row-fluid">'
            f'<div class="span3"><a href="{BASE}/2025/proposals/reg/sen/bill/sb1">SB 1</a></div>'
            '<div class="span6"> - Relating to: roads</div></div></li></ul></html>'
        ),
        f"{BASE}/2025/proposals/reg/sen/joint_resolution": "<html></html>",
        f"{BASE}/2025/proposals/reg/sen/resolution": "<html></html>",
        f"{BASE}/2025/proposals/reg/sen/bill/sb1": history_page(
            ("01/14/2025", "Sen.", "Read first time and referred to Committee on Roads")
        ),
    }
    s = make(monkeypatch, pages)
    requested = []
    real = scrapelib.Scraper.get

    def spy(self, url, *a, **k):
        requested.append(url)
        return real(self, url, *a, **k)

    monkeypatch.setattr(scrapelib.Scraper, "get", spy)
    s.scrape_bill_history = lambda bill, url, chamber: iter(
        ()
    )  # the bill page is not what is tested

    bills = [o for o in s.scrape_chamber("upper", "2025") if isinstance(o, Bill)]

    assert [b.identifier for b in bills] == ["SB1"]
    assert bills[0].subject == []
    assert not [u for u in requested if "subject_index" in u]


# ── #5930: an adopted amendment is not a passage ─────────────────────────────────────────────────────────────────────


def labels(text):
    return Categorizer().categorize(text)["classification"]


def test_an_adopted_amendment_is_not_also_a_passage():
    assert "passage" not in (labels("Senate Amendment 1 adopted") or [])
    assert "passage" not in (labels("Assembly Amendment 2 adopted") or [])
    assert "amendment-passage" in labels("Senate Amendment 1 adopted")
    # the resolution's own "Adopted" is still one
    assert "passage" in labels("Adopted")
    # the other passage rules are untouched: the third-reading vote still is one
    assert "passage" in labels("Read a third time and passed")
    # flags=0 makes the "Adopted" rule case-sensitive, it does not remove it: a capital-A "Adopted ..." still is a passage
    assert "passage" in labels("Adopted as amended")


# ── #5930: cosponsors; #5979: the referral committee; #6031: amendment versions ──────────────────────────────────────

BILL_URL = f"{BASE}/2025/proposals/reg/asm/bill/ab1"


def history_page(*rows, links=""):
    trs = "".join(
        f'<tr class="historyRow"><td>{d} {who}</td><td>{action}</td><td></td></tr>'
        for d, who, action in rows
    )
    return (
        '<html><div class="propStatus"><h2>Introduced</h2></div>'
        f'<ul class="docLinks">{links}</ul>'
        f'<table class="history"></table><table class="history">{trs}</table></html>'
    )


def run_history(monkeypatch, *rows):
    s = make(monkeypatch, {BILL_URL: history_page(*rows)})
    bill = Bill("AB 1", "2025", "A bill", chamber="lower")
    list(s.scrape_bill_history(bill, BILL_URL, "lower"))
    return bill


def test_a_cosponsor_on_the_second_line_of_the_introduction_is_read(monkeypatch):
    bill = run_history(
        monkeypatch,
        (
            "01/14/2025",
            "Asm.",
            "Introduced by Representatives Smith and Jones;<br/>cosponsored by Senators Lee and Park",
        ),
    )

    got = sorted((sp["name"], sp["classification"]) for sp in bill.sponsorships)
    assert got == [
        ("Jones", "primary"),
        ("Lee", "cosponsor"),
        ("Park", "cosponsor"),
        ("Smith", "primary"),
    ]


def related(bill):
    return [
        [(e["name"], e["entity_type"]) for e in a["related_entities"]]
        for a in bill.actions
    ]


def test_the_referral_committee_is_kept_on_the_action(monkeypatch):
    bill = run_history(
        monkeypatch,
        (
            "01/14/2025",
            "Asm.",
            "Read first time and referred to Committee on Education",
        ),
        ("01/15/2025", "Asm.", "Referred to joint committee on Finance"),
        (
            "01/16/2025",
            "Asm.",
            "Referred to committee on Rules pursuant to Senate Rule 41",
        ),
        ("01/17/2025", "Asm.", "Read a second time"),
    )

    assert related(bill) == [
        [("Education", "organization")],
        [("Joint Committee on Finance", "organization")],
        [("Rules", "organization")],
        [],
    ]


def test_an_adopted_amendment_is_an_amendment_version_and_a_substitute_is_not(
    monkeypatch,
):
    bill = run_history(
        monkeypatch,
        (
            "02/01/2025",
            "Asm.",
            f'Assembly Amendment 1 adopted <a href="{BASE}/2025/related/amendments/ab1/aa1">Assembly Amendment 1</a>',
        ),
        (
            "02/02/2025",
            "Asm.",
            f'Assembly Substitute Amendment 1 adopted <a href="{BASE}/2025/related/amendments/ab1/asa1">Assembly Substitute Amendment 1</a>',
        ),
    )

    # each adopted amendment is one version, with its html page and its pdf as links
    assert [(v["note"], v["classification"]) for v in bill.versions] == [
        ("Assembly Amendment 1", "amendment"),
        ("Assembly Substitute Amendment 1", ""),
    ]
    assert [[l["media_type"] for l in v["links"]] for v in bill.versions] == [
        ["text/html", "application/pdf"]
    ] * 2


# ── #6045 and #5829: the Assembly roll call ──────────────────────────────────────────────────────────────────────────


def house_page(speaker_header="<strong>Speaker Vos</strong>"):
    rows = [
        ("Y", "ADAMS"),
        ("Y", "SPEAKER"),
        ("N", "BAKER"),
        ("x", "CLARK"),  # the not-voting column is marked with a lowercase x
    ]
    trs = "".join(
        f"<tr><td>{v if v == 'Y' else ''}</td><td>{v if v == 'N' else ''}</td>"
        f"<td>{v if v == 'x' else ''}</td><td>{name}</td></tr>"
        for v, name in rows
    )
    return (
        f"<html><div><p><b>x</b><b>PASSAGE</b></p>"
        f"<p>AYES - 2 NAYS - 1 NOT VOTING - 1</p></div>"
        f"<div>{speaker_header}</div><table><tbody>{trs}</tbody></table></html>"
    )


def roll(monkeypatch, page):
    url = f"{BASE}/2025/related/votes/assembly/av0010"
    s = make(monkeypatch, {url: page})
    vote = VoteEvent(
        chamber="lower",
        start_date="2025-03-13",
        motion_text="x",
        result="pass",
        classification=[],
        legislative_session="2025",
        bill="AB 1",
    )
    s.add_house_votes(vote, url)
    return sorted((v["option"], v["voter_name"]) for v in vote.votes)


def test_the_speaker_is_named_from_the_page_header_and_not_voting_members_are_kept(
    monkeypatch,
):
    assert roll(monkeypatch, house_page()) == [
        ("no", "BAKER"),
        ("not voting", "CLARK"),
        ("yes", "ADAMS"),
        ("yes", "VOS"),
    ]


def test_without_a_speaker_header_the_row_keeps_its_title(monkeypatch):
    got = roll(monkeypatch, house_page(speaker_header=""))

    assert ("yes", "SPEAKER") in got


# ── #5979: an event field is read to its closing quote ───────────────────────────────────────────────────────────────


def test_an_event_title_is_not_cut_at_an_apostrophe():
    from wi.events import WIEventScraper

    s = WIEventScraper.__new__(WIEventScraper)
    row = "title: \"Speaker's Task Force on Roads\", place: 'Room 328'"

    assert s.extract_field(row, "title") == "Speaker's Task Force on Roads"
    assert s.extract_field(row, "place") == "Room 328"
    assert s.extract_field(row, "missing") is None
