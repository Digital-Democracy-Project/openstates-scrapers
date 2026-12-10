"""OPEN-1510: a Louisiana passage roll call is stored with the verdict the legislature recorded.

The roll call PDF has names and counts only. The House clerk's history line for the same chamber and day states the
verdict ("not having received two-thirds vote of the elected members, failed to pass"). Texts and tallies are the real
ones (2026 Regular Session): HB 527 #283 68-29 on 04/01, HB 646 #1133 62-23 on 05/11, SB 123 #1582 63-34 on 05/27,
and HB 231 House #219 87-7 on 03/31 (finally passed).
"""
import os
import sys
from unittest import mock

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from la.bills import LABillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

H527 = ("04/01", "H", "Read third time by title, amended, roll called on final passage, yeas 68, nays 29. The bill, not having received two-thirds vote of the elected members, failed to pass.")  # fmt: skip
H646 = ("05/11", "H", "Read third time by title, roll called on final passage, yeas 62, nays 23.  The bill, not having received two-thirds vote of the elected members, failed to pass.  Motion to reconsider pending.")  # fmt: skip
S123 = ("05/27", "H", "Read third time by title, amended, roll called on final passage, yeas 63, nays 34. The bill, not having received two-thirds vote of the elected members, failed to pass. Motion to reconsider pending.")  # fmt: skip
H231 = ("03/31", "H", "Read third time by title, roll called on final passage, yeas 87, nays 7. Finally passed, title adopted, ordered to the Senate.")  # fmt: skip


def history(*rows):
    body = "".join(
        f"<tr><td>{d}</td><td>{c}</td><td>1</td><td>{t}</td><td></td></tr>"
        for d, c, t in rows
    )
    return lxml.html.fromstring(
        "<html><body><table><tr><th>Date</th><th>Chamber</th><th>Journal</th><th>Action</th></tr>"
        + body
        + "</table></body></html>"
    )


def result(identifier, motion, date, yes, no, other, rows):
    names = lambda p, n: "\n".join(f"{p}{i}" for i in range(n))  # noqa: E731
    body = lxml.html.fromstring(
        "<html><body>Date: %s/2026\nYEAS\n%s\nTotal\n--\nNAYS\n%s\nTotal\n--\nABSENT\n%s\nTotal\n</body></html>"
        % (date, names("Y", yes), names("N", no), names("A", other))
    )
    s = LABillScraper(jurisdiction="x", datadir="/tmp")
    s.start_year = "2026"
    s.urlretrieve = mock.Mock()
    s.pdf_to_lxml = mock.Mock(return_value=body)
    bill = Bill(identifier, "2026", "x", chamber="lower")
    (vote,) = s.scrape_vote(
        bill,
        f"House Vote on X, {motion}",
        "https://legis.la.gov/legis/ViewDocument.aspx?d=1",
        None,
        None,
        s.stated_verdicts(history(*rows)),
    )
    return vote.result


def test_hb527_recorded_failed_is_fail():
    assert result("HB 527", "FINAL PASSAGE (#283)", "4/1", 68, 29, 8, [H527]) == "fail"


def test_hb646_recorded_failed_is_fail():
    assert (
        result("HB 646", "FINAL PASSAGE (#1133)", "5/11", 62, 23, 20, [H646]) == "fail"
    )


def test_sb123_house_recorded_failed_is_fail():
    assert (
        result("SB 123", "FINAL PASSAGE (#1582)", "5/27", 63, 34, 8, [S123]) == "fail"
    )


def test_no_history_line_keeps_the_computed_result():
    assert result("HB 527", "FINAL PASSAGE (#283)", "4/1", 68, 29, 8, []) == "pass"


def test_a_line_with_other_tallies_or_another_day_does_not_count():
    other_day = ("04/02", "H", H527[2])
    assert (
        result("HB 527", "FINAL PASSAGE (#283)", "4/1", 68, 29, 8, [other_day])
        == "pass"
    )
    assert result("HB 527", "FINAL PASSAGE (#283)", "4/1", 69, 29, 7, [H527]) == "pass"


def test_finally_passed_stays_pass_and_only_passage_votes_take_the_verdict():
    assert result("HB 231", "FINAL PASSAGE (#219)", "3/31", 87, 7, 11, [H231]) == "pass"
    assert result("HB 527", "AMENDMENT (#9)", "4/1", 68, 29, 8, [H527]) == "pass"


def test_two_lines_with_one_tally_and_different_verdicts_give_no_verdict():
    passed = ("04/01", "H", H231[2].replace("yeas 87, nays 7", "yeas 68, nays 29"))
    assert (
        result("HB 527", "FINAL PASSAGE (#283)", "4/1", 68, 29, 8, [H527, passed])
        == "pass"
    )


def test_a_finally_passed_line_overrides_a_computed_fail():
    # 40 yeas against 30 nays and 40 absent computes fail; the clerk's line says finally passed
    line = ("03/31", "H", H231[2].replace("yeas 87, nays 7", "yeas 40, nays 30"))
    assert (
        result("HB 231", "FINAL PASSAGE (#219)", "3/31", 40, 30, 40, [line]) == "pass"
    )
