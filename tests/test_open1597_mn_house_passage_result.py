"""OPEN-1597: a Minnesota House passage vote takes its result from the bill's own action line.

HF 24 (67-66) and HF 25 (67-65) were stored "pass" by yeas > nays, but the House needs a majority of all its
members and the legislature's history says "Bill was not passed". The action lines below are the real stored
ones (Mac replica, 2026-12-11) and the saved real bill page of tests/fixtures/mn_open1367.
"""
import datetime
import os
import sys
import types

import lxml.html
import pytest
import requests
import scrapelib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mn.vote_events import (  # noqa: E402
    MNVoteScraper,
    passage_result_from_actions,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "mn_open1367")
VOTE_DAY = datetime.date(2025, 3, 13)


def _bill_page(rows, senate_rows=()):
    def table(chamber, rows_):
        body = "".join(
            f"""<tr><td>{date}</td><td><div class="row"><div class="col">
        {text}
    </div><div class="action_item col"><span> pg. <a href="https://x/gotopage.pl?number=744">744</a></span></div></div></td></tr>"""
            for date, text in rows_
        )
        return f'<div class="{chamber}"><table class="actions">{body}</table></div>'

    return (
        "<html><body>"
        + table("house", rows)
        + table("senate", senate_rows)
        + "</body></html>"
    )


# HF 24, real action lines and dates
HF24 = [
    (
        "02/06/2025",
        "Introduction and first reading, referred to Health Finance and Policy",
    ),
    ("02/17/2025", "Committee report, to adopt"),
    ("02/17/2025", "Second reading"),
    ("03/13/2025", "Third reading"),
    ("03/13/2025", "Bill was not passed"),
]


def _doc(rows, senate_rows=()):
    return lxml.html.fromstring(_bill_page(rows, senate_rows))


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Bill was not passed", "fail"),
        ("Bill was not passed as amended", "fail"),
        ("Bill was passed", "pass"),
        ("Bill was passed as amended", "pass"),
        ("Bill was repassed as amended by the Senate", "pass"),
        ("Bill was repassed as amended by Conference", "pass"),
        ("Senate adopted conference committee report, bill repassed", "pass"),
        ("Third reading", None),
        ("Motion for reconsideration passage", None),
        ("Comm report: To pass as amended and re-refer to Rules", None),
    ],
)
def test_real_action_wordings(text, expected):
    doc = _doc([("03/13/2025", text)])
    assert passage_result_from_actions(doc, VOTE_DAY) == expected


def test_hf24_not_passed_line_gives_fail():
    assert passage_result_from_actions(_doc(HF24), VOTE_DAY) == "fail"


def test_other_days_and_the_senate_table_are_not_read():
    # a pass line on another day, and a Senate-table "Third reading Passed" on the vote day, do not count
    doc = _doc(
        [("03/12/2025", "Bill was passed"), ("03/13/2025", "Third reading")],
        senate_rows=[("03/13/2025", "Third reading Passed")],
    )
    assert passage_result_from_actions(doc, VOTE_DAY) is None


def test_a_day_whose_actions_disagree_is_not_decided():
    doc = _doc(
        [("03/13/2025", "Bill was passed"), ("03/13/2025", "Bill was not passed")]
    )
    assert passage_result_from_actions(doc, VOTE_DAY) is None


def test_saved_real_page_hf2184_passed_on_its_vote_day():
    with open(os.path.join(FIXTURES, "HF2184.html")) as f:
        doc = lxml.html.fromstring(f.read())
    assert passage_result_from_actions(doc, datetime.date(2025, 4, 7)) == "pass"
    assert passage_result_from_actions(doc, datetime.date(2025, 3, 12)) is None


def _house_page(rows):
    panels = ""
    for desc, amendment, yes, no, date in rows:
        panels += f"""<div class="collapsible-panel"><div class="panel-header"><table><tbody><tr>
<td>HF24</td><td>{desc}</td><td>{amendment}</td><td>{yes}</td><td>{no}</td>
<td><a href="#">744</a></td><td>{date}</td></tr></tbody></table></div>
<div class="panel-content"><table><tr><td>Ann</td></tr></table><table><tr><td>Bob</td></tr></table></div></div>"""
    return f"<html><body>{panels}</body></html>"


def _scrape(vote_rows, bill_page=None, fail=None):
    """Run scrape_votes with a fake get(); returns the events and the urls read."""
    urls = []
    votes_page = _house_page(vote_rows)

    def fake_get(url):
        urls.append(url)
        if "Votes/Details" in url:
            return types.SimpleNamespace(text=votes_page)
        if fail:
            raise fail
        return types.SimpleNamespace(text=bill_page)

    scraper = MNVoteScraper.__new__(MNVoteScraper)
    scraper.get = fake_get
    scraper.warning = lambda *a, **k: None
    votes = list(scraper.scrape_votes("2025-2026", "HF 24", "HF0024"))
    return votes, urls


PASSAGE = "MOTIONS AND RESOLUTIONS<br>Passage"


def test_hf24_and_hf25_tallies_become_fail():
    for yes, no in [(67, 66), (67, 65)]:
        votes, urls = _scrape(
            [(PASSAGE, "<br>", yes, no, "03/13/2025")], _bill_page(HF24)
        )
        assert [v.result for v in votes] == ["fail"]
        assert (yes, no) == tuple(c["value"] for c in votes[0].counts)
    # the bill page is the revisor page of the session's biennium, House view
    assert urls[1] == "https://www.revisor.mn.gov/bills/94/2025/0/HF/24?body=House"


def test_a_real_passage_stays_pass():
    page = _bill_page(
        [("03/13/2025", "Third reading"), ("03/13/2025", "Bill was passed")]
    )
    votes, _ = _scrape([(PASSAGE, "<br>", 100, 34, "03/13/2025")], page)
    assert [v.result for v in votes] == ["pass"]


def test_no_action_line_keeps_the_tally():
    votes, _ = _scrape(
        [(PASSAGE, "<br>", 90, 40, "03/13/2025")],
        _bill_page([("03/13/2025", "Third reading")]),
    )
    assert [v.result for v in votes] == ["pass"]


def _http_error():
    response = requests.Response()
    response.status_code = 500
    response.url = "https://www.revisor.mn.gov/x"
    return scrapelib.HTTPError(response)


@pytest.mark.parametrize(
    "err", [requests.exceptions.ConnectionError("boom"), _http_error()]
)
def test_unreadable_bill_page_keeps_the_tally(err):
    votes, _ = _scrape([(PASSAGE, "<br>", 90, 40, "03/13/2025")], fail=err)
    assert [v.result for v in votes] == ["pass"]


def test_page_is_read_once_per_bill_and_only_for_tally_passes():
    rows = [
        (PASSAGE, "<br>", 67, 66, "03/13/2025"),
        (PASSAGE, "<br>", 60, 70, "03/14/2025"),  # tally fail: never read for
        (
            "MOTIONS AND RESOLUTIONS<br>Amendment",
            "H0024A1<br>Smith",
            80,
            50,
            "03/13/2025",
        ),
        (
            "MOTIONS AND RESOLUTIONS<br>Niska motion Suspension of Rules",
            "<br>",
            80,
            50,
            "03/13/2025",
        ),
        (PASSAGE, "<br>", 70, 60, "03/13/2025"),
    ]
    votes, urls = _scrape(rows, _bill_page(HF24))
    assert [u for u in urls if "revisor" in u] == [urls[1]] and len(urls) == 2
    assert [v.result for v in votes] == ["fail", "fail", "pass", "pass", "fail"]


def test_identity_of_the_event_does_not_depend_on_the_result():
    # the importer finds the stored row by dedupe_key / identifier: the same row is updated, not duplicated
    a, _ = _scrape([(PASSAGE, "<br>", 67, 66, "03/13/2025")], _bill_page(HF24))
    b, _ = _scrape(
        [(PASSAGE, "<br>", 67, 66, "03/13/2025")],
        _bill_page([("03/13/2025", "Bill was passed")]),
    )
    assert (a[0].identifier, a[0].dedupe_key) == (b[0].identifier, b[0].dedupe_key)
    assert a[0].dedupe_key == "2025-2026-HF 24-03/13/2025-Passage-744"
    assert (a[0].result, b[0].result) == ("fail", "pass")


def test_a_tally_fail_passage_vote_reads_no_bill_page():
    # yes <= no can never pass, so there is nothing to check
    votes, urls = _scrape([(PASSAGE, "<br>", 66, 67, "03/13/2025")], _bill_page(HF24))
    assert [v.result for v in votes] == ["fail"]
    assert len(urls) == 1 and "Votes/Details" in urls[0]


@pytest.mark.parametrize(
    "text",
    [
        "Motion to reconsider passed",
        "Amendment passed",
        "Referred to Rules, passed over",
    ],
)
def test_other_passed_motions_are_not_bill_passage(text):
    assert passage_result_from_actions(_doc([("03/13/2025", text)]), VOTE_DAY) is None


def test_no_wording_on_the_day_warns_and_keeps_the_tally():
    warnings = []
    page = _bill_page([("03/13/2025", "Third reading")])
    votes = _scrape_votes_with_warnings(page, warnings)
    assert [v.result for v in votes] == ["pass"]
    assert len(warnings) == 1 and "HF 24" in warnings[0]


def _scrape_votes_with_warnings(bill_page, warnings):
    votes_page = _house_page([(PASSAGE, "<br>", 90, 40, "03/13/2025")])
    scraper = MNVoteScraper.__new__(MNVoteScraper)
    scraper.get = lambda url: types.SimpleNamespace(
        text=votes_page if "Votes/Details" in url else bill_page
    )
    scraper.warning = warnings.append
    return list(scraper.scrape_votes("2025-2026", "HF 24", "HF0024"))
