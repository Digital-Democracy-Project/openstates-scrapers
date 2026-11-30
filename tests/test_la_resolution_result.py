"""OPEN-1120: Louisiana Senate simple resolutions (SR) pass by a majority of those voting.

The roll-call PDFs do not say whether a vote passed, so scrape_vote decides: a bill or a concurrent or joint resolution
(Senate Rule 12.10: majority of the members elected) needs more yeas than nays and absent together; a simple
resolution (SR, Senate Rule 12.10(C): a majority present and voting) needs more yeas than nays, absent members not counting
against it. The counts below are the stored 2026 votes (yes, no, absent) read from the replica on 2026-11-30; the
PDF reader is replaced by a body with that many names, as in test_la_vote_keys.py, so no request leaves the test.
The House simple resolution (HR) rule is NOT changed here: House Rule 8.11 is silent on it (custom page read pending), so HR
keeps the bill rule (HR 383, 52-22 with 31 absent, stored "fail" while the clerk's line says adopted, is the pending case).
"""
import os
import sys
from unittest import mock

import lxml.html
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from la.bills import LABillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402


def result_of(identifier, yes, no, absent, motion="FINAL CONSIDERATION (#1899)"):
    """The result for both spellings of the identifier: the page's own ("SR93", what the scraper holds when it
    reads the votes, as the la_open795 fixtures print "HB123", "HCR15") and the importer's later one ("SR 93")."""
    spaced = identifier
    unspaced = identifier.replace(" ", "")
    results = {_result(i, yes, no, absent, motion) for i in (unspaced, spaced)}
    assert len(results) == 1, (identifier, results)
    return results.pop()


def _result(identifier, yes, no, absent, motion):
    names = lambda prefix, n: "\n".join(f"{prefix}{i}" for i in range(n))  # noqa: E731
    body = lxml.html.fromstring(
        "<html><body>Date: 6/1/2026\nYEAS\n%s\nTotal\n--\nNAYS\n%s\nTotal\n--\nABSENT\n%s\nTotal\n</body></html>"
        % (names("Y", yes), names("N", no), names("A", absent))
    )
    scraper = LABillScraper(jurisdiction="x", datadir="/tmp")
    scraper.urlretrieve = mock.Mock()
    scraper.pdf_to_lxml = mock.Mock(return_value=body)
    bill = Bill(identifier, "2026", "x", chamber="lower")
    (vote,) = scraper.scrape_vote(
        bill,
        "House Vote on X, " + motion,
        "https://legis.la.gov/legis/ViewDocument.aspx?d=1",
    )
    assert (
        vote.counts[0]["value"],
        vote.counts[1]["value"],
        vote.counts[2]["value"],
    ) == (yes, no, absent)
    return vote.result


@pytest.mark.parametrize(
    "identifier,yes,no,absent",
    [
        ("SR 12", 20, 10, 9),  # constructed: Senate simple resolution
        ("SR 13", 30, 8, 1),  # constructed
    ],
)
def test_a_senate_simple_resolution_with_more_yeas_than_nays_passes(
    identifier, yes, no, absent
):
    assert result_of(identifier, yes, no, absent) == "pass"


@pytest.mark.parametrize(
    "identifier,yes,no,absent",
    [
        ("SR 14", 12, 20, 7),  # constructed: lost
        ("SR 12", 30, 30, 5),  # constructed: a tie is not a majority
    ],
)
def test_a_senate_simple_resolution_without_more_yeas_than_nays_fails(
    identifier, yes, no, absent
):
    assert result_of(identifier, yes, no, absent) == "fail"


@pytest.mark.parametrize(
    "identifier,yes,no,absent,motion",
    [
        (
            "HB 310",
            50,
            49,
            6,
            "FINAL PASSAGE (#396)",
        ),  # real bills lost with yeas > nays
        ("HB 284", 48, 47, 10, "FINAL PASSAGE (#513)"),
        ("SB 65", 19, 17, 3, "FINAL PASSAGE (#333)"),
        ("SB 208", 46, 45, 14, "ADOPT CONFERENCE REPORT (#1795)"),
        (
            "HR 383",
            52,
            22,
            31,
            "FINAL CONSIDERATION (#1899)",
        ),  # real: House rule pending, keeps the bill rule
        ("HR 360", 51, 39, 15, "FINAL CONSIDERATION (#1892)"),  # real
        ("HR 307", 49, 45, 11, "FINAL CONSIDERATION (#1885)"),  # real
        (
            "HCR 98",
            46,
            39,
            20,
            "FINAL CONSIDERATION (#1302)",
        ),  # real: concurrent resolutions keep the bill rule
        ("HCR 119", 47, 45, 13, "FINAL CONSIDERATION (#1808)"),  # real
        ("SCR 12", 20, 10, 15, "FINAL CONSIDERATION (#1)"),  # constructed
        (
            "HJR 5",
            40,
            20,
            45,
            "FINAL PASSAGE (#1)",
        ),  # constructed: joint resolutions are not simple resolutions
        ("SJR 5", 40, 20, 45, "FINAL PASSAGE (#1)"),  # constructed
    ],
)
def test_a_bill_or_house_or_concurrent_or_joint_resolution_keeps_the_members_majority_rule(
    identifier, yes, no, absent, motion
):
    assert result_of(identifier, yes, no, absent, motion) == "fail"


def test_a_bill_with_yeas_over_everyone_else_still_passes():
    assert result_of("HB 100", 60, 30, 10, "FINAL PASSAGE (#1)") == "pass"


def test_a_motion_on_a_simple_resolution_that_nobody_opposed_passes():
    # real: SR 93's co-authors motion, 13 yeas, no nays, 26 absent (stored "fail" before)
    assert result_of("SR 93", 13, 0, 26, "CO-AUTHORS (#614)") == "pass"


def test_the_same_motion_on_a_concurrent_resolution_keeps_the_bill_rule():
    # real: HCR 9's co-authors motion, 13 yeas, no nays, 25 absent
    assert result_of("HCR 9", 13, 0, 25, "CO-AUTHORS (#15)") == "fail"
