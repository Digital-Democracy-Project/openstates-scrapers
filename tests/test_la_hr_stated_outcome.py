"""OPEN-1120: a Louisiana simple House resolution (HR) takes its result from the clerk's stated outcome.

No rule text says how an HR is adopted (House Rule 8.11 and the Custom and Usage page are silent), but the House
clerk's history line for the roll call states it: "Read by title, roll called, yeas 52, nays 22. The resolution was
adopted." On the replica (2026-11-30) all 89 HR passage roll calls of 2026 had one on the vote's day (83 adopted,
6 rejected, none against the yeas and nays). So the result is the legislature's stated outcome, not a computed
rule; without such a line the vote keeps the bill rule. The page is the real HR 171 page (la_open902), the lines
are real history texts of HR 383, HR 386, HR 3 and HCR 98; the PDF reader is replaced as in the neighbouring tests.
"""
import os
import sys
from unittest import mock

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from la.bills import LABillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "la_open902", "bill_HR171.html"
)


def scraper():
    s = LABillScraper(jurisdiction="x", datadir="/tmp")
    s.start_year = "2026"
    return s


def history(*rows):
    body = "".join(
        f"<tr><td>{d}</td><td>H</td><td>1</td><td>{t}</td><td></td></tr>"
        for d, t in rows
    )
    return lxml.html.fromstring(
        "<html><body><table><tr><th>Date</th><th>Chamber</th><th>Journal</th><th>Action</th></tr>"
        + body
        + "</table></body></html>"
    )


def result_of(identifier, yes, no, absent, outcomes, motion="FINAL CONSIDERATION (#1)"):
    names = lambda p, n: "\n".join(f"{p}{i}" for i in range(n))  # noqa: E731
    body = lxml.html.fromstring(
        "<html><body>Date: 6/1/2026\nYEAS\n%s\nTotal\n--\nNAYS\n%s\nTotal\n--\nABSENT\n%s\nTotal\n</body></html>"
        % (names("Y", yes), names("N", no), names("A", absent))
    )
    s = scraper()
    s.urlretrieve = mock.Mock()
    s.pdf_to_lxml = mock.Mock(return_value=body)
    bill = Bill(identifier, "2026", "x", chamber="lower")
    (vote,) = s.scrape_vote(
        bill,
        "House Vote on X, " + motion,
        "https://legis.la.gov/legis/ViewDocument.aspx?d=1",
        outcomes,
    )
    return vote.result


ADOPTED = {"2026-06-01": "adopted"}
REJECTED = {"2026-06-01": "rejected"}


def test_the_real_hr_page_states_its_outcome():
    page = lxml.html.fromstring(open(FIXTURE, encoding="utf-8").read())
    assert scraper().stated_outcomes(page) == {"2026-05-11": "adopted"}


def test_the_outcome_lines_read_adopted_and_rejected():
    page = history(
        (
            "06/01",
            "Read by title, roll called, yeas 52, nays 22. The resolution was adopted.",
        ),
        (
            "05/13",
            "Read by title, amended, roll called, yeas 45, nays 46. The resolution was rejected.",
        ),
        ("05/12", "Read by title, amended, ordered engrossed."),
        (
            "05/18",
            "Read third time by title, roll called on final passage, yeas 46, nays 39.  Failed to pass.",
        ),
    )
    assert scraper().stated_outcomes(page) == {
        "2026-06-01": "adopted",
        "2026-05-13": "rejected",
    }


def test_a_day_with_two_different_outcomes_states_none():
    page = history(
        (
            "06/01",
            "Read by title, roll called, yeas 52, nays 22. The resolution was adopted.",
        ),
        (
            "06/01",
            "Read by title, roll called, yeas 10, nays 60. The resolution was rejected.",
        ),
    )
    assert scraper().stated_outcomes(page) == {}


def test_hr_383_takes_adopted_though_the_counts_alone_fail_it():
    assert result_of("HR383", 52, 22, 31, ADOPTED) == "pass"
    assert result_of("HR 383", 52, 22, 31, ADOPTED) == "pass"
    assert (
        result_of("HR383", 52, 22, 31, None) == "fail"
    )  # no line: the bill rule, as before


def test_a_rejected_hr_fails_and_the_stated_outcome_is_the_one_used():
    assert result_of("HR386", 41, 45, 19, REJECTED) == "fail"
    assert result_of("HR3", 45, 46, 14, REJECTED) == "fail"
    assert (
        result_of("HR386", 60, 20, 5, REJECTED) == "fail"
    )  # constructed: the stated outcome wins over the counts


def test_the_outcome_is_used_only_for_an_hr_passage_vote():
    # a Senate or concurrent resolution, a bill, and a House resolution's non-passage motion keep their rule
    assert result_of("HCR98", 46, 39, 20, ADOPTED) == "fail"
    assert result_of("SR93", 13, 0, 26, REJECTED, "ADOPT (#1)") == "pass"
    assert result_of("HB310", 50, 49, 6, ADOPTED) == "fail"
    assert result_of("HR12", 13, 0, 25, ADOPTED, "CO-AUTHORS (#15)") == "fail"


def test_a_vote_on_another_day_does_not_take_the_outcome():
    assert result_of("HR383", 52, 22, 31, {"2026-05-31": "adopted"}) == "fail"
