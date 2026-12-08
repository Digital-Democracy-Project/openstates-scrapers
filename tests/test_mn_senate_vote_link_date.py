"""OPEN-1397: a Minnesota Senate vote action with no journal link reused the last page link seen on ANY earlier action.
HF 3615's Senate vote of 2026-03-23 (41-26) got the 2026-03-18 page-50 link, no names matched, counts only.
Now a link is reused only from an action of the same date; otherwise counts only and a warning.

No saved action HTML for HF 3615 exists, so the fixture is a minimal table of action rows reproducing it
(same cell layout the scraper reads). No test makes a live call."""
import os
import sys
from unittest import mock

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mn.bills import MNBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

LINK = "https://www.senate.mn/journals/gotopage?session=ls94&number=50"


def _row(date, text, link=None):
    a = f'<a href="{link}">Journal page 50</a>' if link else ""
    return f"<tr><td>{date}</td><td><div><div class='action_item'>{text} {a}</div></div></td></tr>"


def _table(rows):
    return lxml.html.fromstring(f"<table>{''.join(rows)}</table>")


def _scraper():
    s = MNBillScraper.__new__(MNBillScraper)
    s.logger = mock.Mock()
    s.warning = mock.Mock()
    s.get = mock.Mock(side_effect=AssertionError("live request"))
    return s


def _bill():
    b = Bill("HF 3615", "2025-2026", "t", chamber="lower")
    b.add_source("https://www.revisor.mn.gov/bills/bill.php?f=HF3615")
    return b


HF3615 = [
    _row("03/18/2026", "Senate Rules and Legislative Administration, referred", LINK),
    _row("03/23/2026", "Third reading Passed, vote: 41-26"),
]


def test_vote_on_a_later_date_does_not_reuse_the_earlier_link():
    s = _scraper()
    _, votes = s.process_actions_table(_bill(), _table(HF3615), "upper")
    assert len(votes) == 1
    v = votes[0].as_dict()
    assert {c["option"]: c["value"] for c in v["counts"]} == {"yes": 41, "no": 26}
    assert v["votes"] == []
    assert all(
        "20260318050" not in x["url"] and "journal" not in x["url"]
        for x in v["sources"]
    )
    assert [x["url"] for x in v["sources"]] == [
        "https://www.revisor.mn.gov/bills/bill.php?f=HF3615"
    ]
    s.get.assert_not_called()
    msg = s.warning.call_args[0][0]
    assert "HF 3615" in msg and "2026-03-23" in msg and "no same-day" in msg


def test_vote_with_no_page_links_at_all_is_counts_only():
    s = _scraper()
    _, votes = s.process_actions_table(_bill(), _table([HF3615[1]]), "upper")
    assert len(votes) == 1 and votes[0].counts
    s.get.assert_not_called()


def test_same_day_link_is_still_reused():
    s = _scraper()
    s.get = mock.Mock(side_effect=RuntimeError("would fetch journal"))
    rows = [_row("03/23/2026", "Referred to the calendar", LINK), HF3615[1]]
    _, votes = s.process_actions_table(_bill(), _table(rows), "upper")
    # the same-day link is chosen, so the scraper tries the journal fetch (stubbed to fail here)
    assert s.get.call_count == 1
    assert votes == []


def _link_less_vote(action_text):
    # Mirrors tests/test_mn_motion_rules.py::_senate_vote: the action text is the motion, the row holds the count.
    row = lxml.html.fromstring(
        '<tr><td>x</td><td><div class="action_item">vote: 41-26</div></td></tr>'
    )
    vote = _scraper().extract_vote_from_action(
        _bill(),
        {"action_date": "2026-03-23", "action_text": action_text},
        "upper",
        row,
        [],
    )
    assert vote.counts and not vote.votes  # the counts-only path
    return vote.motion_classification


def test_counts_only_vote_is_passage_for_third_reading_passed():
    # the HF 3615 case
    assert _link_less_vote("Third reading Passed") == ["passage"]


def test_counts_only_vote_that_is_not_a_passage_is_not_stored_as_passage():
    # same classifier as the normal path; the broker counts the latest passage-labelled vote
    for text in (
        "Rule 3.1 suspended",
        "Amendment offered, adopted",
        "Senate concurred and repassed",
        "Reconsidered, Third reading Passed",
    ):
        assert "passage" not in _link_less_vote(text), text
