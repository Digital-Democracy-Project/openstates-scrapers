"""OPEN-1002: Kansas votes are labelled from the Action column of the votes list.

kslegislature.gov/<biennium>/votes/fragment/ lists every roll call with the action it was ("Conference Committee Report
was adopted;", "Motion to concur with amendments failed;"). The roll call's own page carries only the bill's short title,
so the scraper labelled every vote "passage". The rule is the "ks" block of scrapers/config/motion_classification.yaml.
The list (20 rows of 2026-04-10/11, an end-of-session day) and a roll-call page (SB 430, cut to the elements the scraper
reads) are the site's own pages, read 2026-11-29 (fixtures/ks_open1002).
"""
import os
import re
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
import pytest  # noqa: E402

from classify_motion import classify_motion, yes_is_against  # noqa: E402
from ks.votes import KSVoteScraper  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "ks_open1002")


def read(name):
    with open(os.path.join(FIXTURES, name)) as fh:
        return fh.read()


def run(list_html):
    """Run the votes scraper over a saved list page, every row's roll-call page being the saved one.
    Returns (votes, urls requested)."""
    scraper = KSVoteScraper.__new__(KSVoteScraper)
    scraper.jurisdiction = types.SimpleNamespace(
        legislative_sessions=[{"identifier": "2025-2026"}]
    )
    scraper.warning = lambda *a, **k: None
    urls = []

    def get(url, **kwargs):
        urls.append(url)
        if "/votes/fragment/" in url:
            # the saved list is page 1 of the real list; the page after it is empty here
            rows = list_html if "page=1&" in url else "<html></html>"
            return types.SimpleNamespace(text=rows)
        return types.SimpleNamespace(text=read("vote_page_SB430_trimmed.html"))

    scraper.get = get
    return list(scraper.scrape(session="2025-2026")), urls


def as_bills(html):
    """These tests read the Action wording, and every row is given the one saved roll-call page (a bill's title). A resolution
    row (HCR 5008, SCR 1616, ...) would be judged on that bill title since OPEN-1609, so the row's measure is made a bill here:
    the title rule has its own tests (test_open1609_ks_resolutions_concurrence_reports.py)."""
    return re.sub(r">\s*[HS]C?R \d+", ">HB 2000", html)


# the list's 20 rows in page order: (Action as printed, label)
LIST_ROWS = [
    ("Conference Committee Report was adopted;", ["passage"]),
    (
        "Motion to not adopt Conference Committee Report passed; (Bill is killed)",
        ["passage"],
    ),
    ("Motion to concur with amendments failed;", []),  # OPEN-1609: never replaces the passage vote
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    (
        "Emergency Final Action - Adopted as amended by Required 2/3 Majority;",
        ["passage"],
    ),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Motion to advance to Emergency Final Action failed;", []),
    ("Motion to override veto prevailed;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Conference Committee Report was adopted;", ["passage"]),
]


def test_each_saved_list_row_is_labelled_from_its_action():
    votes, _ = run(as_bills(read("votes_list_page1.html")))

    assert len(votes) == 20
    assert [v.motion_classification for v in votes] == [
        labels for _, labels in LIST_ROWS
    ]


def test_the_expected_table_is_the_saved_list():
    # the table above is the list's own Action column, not something the rule produced
    html = read("votes_list_page1.html")
    cells = re.findall(r'<td data-label="Action">\s*(.*?)\s*</td>', html, re.S)
    assert [re.sub(r"\s+", " ", c) for c in cells] == [a for a, _ in LIST_ROWS]


def test_the_votes_scraper_reads_no_page_it_did_not_read_before():
    _, urls = run(read("votes_list_page1.html"))

    # the list's pages (the saved one links to a second, empty here) and one page per roll call: no bill history
    assert len(urls) == 22
    assert sum("/votes/fragment/" in u for u in urls) == 2
    assert sum("/vote/?apn=" in u for u in urls) == 20
    assert all("history" not in u for u in urls)


def test_a_row_without_an_action_stays_unlabelled():
    html = re.sub(
        r'<td data-label="Action">.*?</td>',
        "",
        read("votes_list_page1.html"),
        count=1,
        flags=re.S,
    )

    votes, _ = run(as_bills(html))

    assert votes[0].motion_classification == []
    assert [v.motion_classification for v in votes[1:]] == [l for _, l in LIST_ROWS[1:]]


@pytest.mark.parametrize(
    "text,expected",
    [
        # a final vote on the bill, passed or failed
        ("Final Action - Passed;", ["passage"]),
        ("Final Action - Passed as amended;", ["passage"]),
        ("Final Action - Substitute passed as amended;", ["passage"]),
        ("Final Action - Failed;", ["passage"]),
        ("Emergency Final Action - Passed as amended;", ["passage"]),
        (
            "Emergency Final Action - Adopted as amended by Required 2/3 Majority;",
            ["passage"],
        ),
        # a conference or concurrence vote decides the bill when it is the last one
        ("Conference Committee Report was adopted;", ["passage"]),
        ("Concurred with amendments;", ["passage"]),
        ("Concurred with amendments in conference;", ["passage"]),
        # OPEN-1609: a concurrence that failed is not the chamber's vote on the bill (it sends the bill to conference)
        ("Motion to concur with amendments failed;", []),
        # a whole-bill veto override
        ("Motion to override veto prevailed;", ["passage"]),
        # constructed (no line-item wording is in the saved sample): an override that names a line item is not passage
        ("Motion to override line item veto prevailed;", []),
        ("Motion to override veto of line items prevailed;", []),
        # the report's rejection: a vote on the bill with the direction reversed (yes_is_against, see below)
        (
            "Motion to not adopt Conference Committee Report passed; (Bill is killed)",
            ["passage"],
        ),
        # constructed (not in the saved sample): the same motion lost
        ("Motion to not adopt Conference Committee Report failed;", ["passage"]),
        # the Senate's roll call passing one bill on the consent calendar
        ("Consent Calendar Passed", ["passage"]),
        # not counted: a confirmation of an appointment (not a bill), the motion that moves a bill to its vote, an
        # amendment, anything no rule names, no text
        ("Final Action - Appointment confirmed;", []),
        ("Motion to advance to Emergency Final Action failed;", []),
        ("Committee of the Whole - Amendment by Rep. Smith was rejected;", []),
        ("Committee of the Whole - Be passed as amended;", []),
        ("Referred to Committee on Taxation;", []),
        ("", []),
    ],
)
def test_the_ks_wordings(text, expected):
    assert classify_motion("ks", text) == expected


NOT_ADOPT = "Motion to not adopt Conference Committee Report"


def test_only_the_reports_rejection_is_marked_yes_is_against():
    votes, _ = run(as_bills(read("votes_list_page1.html")))

    marked = [
        action
        for vote, (action, _) in zip(votes, LIST_ROWS)
        if vote.extras.get("ddp_yes_is_against")
    ]
    assert len(marked) == 1 and marked[0].startswith(NOT_ADOPT)


def test_yes_is_against_covers_the_motion_whichever_way_it_went():
    assert yes_is_against("ks", NOT_ADOPT + " passed; (Bill is killed)")
    assert yes_is_against("ks", NOT_ADOPT + " failed;")
    assert not yes_is_against("ks", "Conference Committee Report was adopted;")
    assert not yes_is_against("ks", "Motion to concur with amendments failed;")
    assert not yes_is_against("ks", "")


# the 100 rows of five pages read across the session (page 20, 35, 50, 62, 72 of 75; 16 days of 2025 and 2026): the
# wording of each row, numbers and names taken out, and the label it must get
REGULAR_SESSION_PAGES = [20, 35, 50, 62, 72]
WORDING_LABELS = {
    "Final Action - Passed as amended;": ["passage"],
    "Emergency Final Action - Passed as amended;": ["passage"],
    "Final Action - Passed;": ["passage"],
    "Concurred with amendments;": ["passage"],
    "Emergency Final Action - Passed;": ["passage"],
    "Final Action - Appointment confirmed;": [],
    "Emergency Final Action - Substitute passed;": ["passage"],
    "Consent Calendar Passed": ["passage"],
    "Committee of the Whole - Amendment by was rejected;": [],  # the member is not in the cell text
    "Conference Committee Report was adopted;": ["passage"],
    "Motion to override veto prevailed;": ["passage"],
    "Emergency Final Action - Adopted;": ["passage"],
    "Final Action - Substitute passed as amended;": ["passage"],
    "Emergency Final Action - Substitute passed as amended;": ["passage"],
    "Concurred with amendments in conference;": ["passage"],
    "Emergency Final Action - Substitute adopted;": ["passage"],
    "Final Action - Adopted as amended by required N/N Majority;": ["passage"],
    "Final Action - Adopted;": ["passage"],
    "Final Action - Substitute passed;": ["passage"],
}


def normal(action):
    return re.sub(r"\d+", "N", action)


def regular_session_rows():
    for page in REGULAR_SESSION_PAGES:
        html = read(f"votes_list_page{page}.html")
        votes, _ = run(as_bills(html))
        actions = [
            re.sub(
                r"\s+", " ", row.xpath("string(.//td[@data-label='Action'])")
            ).strip()
            for row in lxml.html.fromstring(html).xpath("//tr[@data-href]")
        ]
        assert len(votes) == len(actions) == 20
        yield from zip(actions, votes)


def test_every_regular_session_row_gets_the_label_its_wording_names():
    rows = list(regular_session_rows())

    assert len(rows) == 100
    assert {normal(a) for a, _ in rows} == set(
        WORDING_LABELS
    )  # no wording the table does not know
    for action, vote in rows:
        assert vote.motion_classification == WORDING_LABELS[normal(action)], action
    assert sum(v.motion_classification == ["passage"] for _, v in rows) == 87


def test_the_regular_session_has_no_committee_or_other_committee_of_the_whole_roll_call():
    # what the read showed: the votes list holds floor Final Action, concurrence, consent calendar, conference and
    # veto roll calls, and Committee of the Whole only for amendments
    rows = list(regular_session_rows())

    assert not [
        a
        for a, _ in rows
        if "committee of the whole" in a.lower() and "amendment" not in a.lower()
    ]
    assert not [
        a
        for a, _ in rows
        if a.lower().startswith("committee") and "amendment by" not in a.lower()
    ]
