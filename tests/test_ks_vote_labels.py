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

import pytest  # noqa: E402

from classify_motion import classify_motion  # noqa: E402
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


# the list's 20 rows in page order: (Action as printed, label)
LIST_ROWS = [
    ("Conference Committee Report was adopted;", ["passage"]),
    ("Motion to not adopt Conference Committee Report passed; (Bill is killed)", []),
    ("Motion to concur with amendments failed;", ["passage"]),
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
    votes, _ = run(read("votes_list_page1.html"))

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

    votes, _ = run(html)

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
        ("Motion to concur with amendments failed;", ["passage"]),
        # a whole-bill veto override
        ("Motion to override veto prevailed;", ["passage"]),
        # constructed (no line-item wording is in the saved sample): an override that names a line item is not passage
        ("Motion to override line item veto prevailed;", []),
        ("Motion to override veto of line items prevailed;", []),
        # not counted: the report's rejection (direction reversed), the motion that moves a bill to its vote, an
        # amendment, anything no rule names, no text
        (
            "Motion to not adopt Conference Committee Report passed; (Bill is killed)",
            [],
        ),
        ("Motion to advance to Emergency Final Action failed;", []),
        ("Committee of the Whole - Amendment by Rep. Smith was rejected;", []),
        ("Committee of the Whole - Be passed as amended;", []),
        ("Referred to Committee on Taxation;", []),
        ("", []),
    ],
)
def test_the_ks_wordings(text, expected):
    assert classify_motion("ks", text) == expected
