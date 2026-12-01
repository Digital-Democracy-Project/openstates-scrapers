"""OPEN-1166: South Carolina reads a roll call's motion text and result from the whole cell, not only its own text.

Prod's v107 probe sample has two SC votes with an EMPTY motion_text and result "fail", one of them yes 114 / no 0 (note b0c116b).
The scraper read `motion.text` and `result.text == "Passed"` (lxml: None for a cell with child markup, unstripped with spaces).
WHAT THESE TESTS DO NOT SHOW: the real vote-history page. No saved page is in any committed fixture, so the rows below are
CONSTRUCTED (a plain cell as the code already read, and cells with nested markup and spaces as a guess at the cause). The
real markup is confirmed when a vote-bearing page is saved.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from openstates.scrape import Bill  # noqa: E402
from sc.bills import SCBillScraper  # noqa: E402

VURL = "https://www.scstatehouse.gov/votehistory.php?key=1"
PDF = "https://www.scstatehouse.gov/votehistory/h1.pdf"


def page(motion_cell, result_cell, yeas=114, nays=0):
    return f"""<html><body><table>
<tr><th>h</th></tr><tr><th>h</th></tr>
<tr><td>2/4/2026 10:15 AM</td>{motion_cell}<td><a href="{PDF}">[H] 1</a></td>
<td>{yeas}</td><td>{nays}</td><td>0</td><td>10</td><td>0</td><td>0</td><td>{yeas + nays + 10}</td>{result_cell}</tr>
</table></body></html>"""


def run(html):
    s = SCBillScraper.__new__(SCBillScraper)
    s.warnings = []
    s.warning = lambda message, *a: s.warnings.append(message % a)
    s._seen_vote_ids = set()
    s.get = lambda url, *a, **k: type("R", (), {"text": html})()
    s.scrape_rollcall = (
        lambda vote, url: None
    )  # the roll call PDF is not what is tested
    bill = Bill("H 1", "126", "A bill", chamber="lower")
    (vote,) = list(s.scrape_vote_history(bill, VURL))
    return vote, s.warnings


def test_a_plain_cell_reads_exactly_as_before():
    vote, warnings = run(page("<td>Third reading</td>", "<td>Passed</td>"))
    assert vote.motion_text == "Third reading" and vote.result == "pass"
    assert warnings == []


def test_a_motion_in_a_nested_cell_is_not_empty():
    vote, _ = run(
        page("<td><a href='/x'><b>Third  reading</b></a></td>", "<td>Passed</td>")
    )
    assert vote.motion_text == "Third reading"


@pytest.mark.parametrize(
    "cell", ["<td><b>Passed</b></td>", "<td> Passed\n</td>", "<td>Passed&nbsp;</td>"]
)
def test_a_114_to_0_vote_whose_result_cell_is_nested_or_padded_is_a_pass(cell):
    vote, warnings = run(page("<td>Third reading</td>", cell))
    assert vote.result == "pass" and warnings == []


def test_failed_is_a_fail_without_a_warning():
    vote, warnings = run(
        page("<td>Third reading</td>", "<td>Failed</td>", yeas=40, nays=60)
    )
    assert vote.result == "fail" and warnings == []


def test_a_result_that_is_neither_is_a_fail_with_its_value_named():
    vote, warnings = run(page("<td>Third reading</td>", "<td>Tabled</td>"))
    assert vote.result == "fail"
    assert warnings == [f"unknown vote result 'Tabled' on {VURL}"]
