"""OPEN-1508: a Louisiana roll call titled only "<bill> BY <author> (#n)" is passage when the history states it.

The Senate sometimes titles its passage roll call "SB 243 BY KLEINPETER (#67)" instead of "FINAL PASSAGE", so the
title alone says nothing. The vote is labelled passage only when the bill's history, on the same chamber and day,
states a passage vote with the same yeas and nays. Texts, tallies and history lines are the real ones (Mac replica,
2026 Regular Session): SB 243 Senate 31-0 on 03/18, SB 317 Senate 37-0 on 03/24, HB 782 House 100-1 on 04/07, and
the counter-example HB 681 Senate #839 36-0 on 05/13 (the history states 35-0; FINAL PASSAGE #840 is 35-0).
"""
import os
import sys
from unittest import mock

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from la.bills import LABillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402


def scraper():
    s = LABillScraper(jurisdiction="x", datadir="/tmp")
    s.start_year = "2026"
    return s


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


SB243 = ("03/18", "S", "Rules suspended.  Read by title, passed by a vote of 31 yeas and 0 nays, and sent to the House.  Motion to reconsider tabled.")  # fmt: skip
SB317 = ("03/24", "S", "Read by title, passed by a vote of 37 yeas and 0 nays, and sent to the House.  Motion to reconsider tabled.")  # fmt: skip
HB681 = ("05/13", "S", "Rules suspended. Read by title, passed by a vote of 35 yeas and 0 nays, and ordered returned to the House.  Motion to reconsider tabled.")  # fmt: skip
HB782 = ("04/07", "H", "Read third time by title, amended, roll called on final passage, yeas 100, nays 1. The bill, having received two-thirds vote of the elected members, was finally passed, title adopted, ordered to the Senate.")  # fmt: skip


def label(who, motion, date, yes, no, rows, outcomes=None):
    """Classification of the vote the scraper builds from a roll call PDF with these tallies."""
    names = lambda p, n: "\n".join(f"{p}{i}" for i in range(n))  # noqa: E731
    body = lxml.html.fromstring(
        "<html><body>Date: %s/2026\nYEAS\n%s\nTotal\n--\nNAYS\n%s\nTotal\n--\nABSENT\n%s\nTotal\n</body></html>"
        % (date, names("Y", yes), names("N", no), names("A", 3))
    )
    s = scraper()
    s.urlretrieve = mock.Mock()
    s.pdf_to_lxml = mock.Mock(return_value=body)
    chamber = "Senate" if who[0] == "S" else "House"
    bill = Bill(who[1], "2026", "x", chamber="upper")
    (vote,) = s.scrape_vote(
        bill,
        f"{chamber} Vote on X, {motion}",
        "https://legis.la.gov/legis/ViewDocument.aspx?d=1",
        None,
        s.stated_passage_votes(history(*rows)),
    )
    return vote.motion_classification


def test_sb243_senate_by_author_is_passage():
    assert label("S SB 243", "SB 243 BY KLEINPETER (#67)", "3/18", 31, 0, [SB243]) == [
        "passage"
    ]


def test_sb317_senate_by_author_is_passage():
    assert label("S SB 317", "SB 317 BY REESE (#146)", "3/24", 37, 0, [SB317]) == [
        "passage"
    ]


def test_hb681_senate_839_is_not_passage_when_the_history_states_other_numbers():
    assert label("S HB 681", "HB 681 BY HILFERTY (#839)", "5/13", 36, 0, [HB681]) == []


def test_hb782_house_by_author_is_passage_when_the_house_line_states_it():
    # the House clerk words the line "roll called on final passage, yeas 100, nays 1." (real HB 782, 2026-04-07)
    assert label("H HB 782", "HB 782 BY BRASS (#340)", "4/7", 100, 1, [HB782]) == [
        "passage"
    ]


def test_a_house_line_with_other_numbers_gives_no_label():
    assert label("H HB 782", "HB 782 BY BRASS (#340)", "4/7", 99, 1, [HB782]) == []


def test_a_failed_house_passage_roll_call_is_still_the_passage_vote():
    # the real House line of HB 385, 2026-04-21 ("roll called on final passage, yeas 38, nays 62. Failed to pass."), with
    # a "<bill> BY <author>" title and a roll call of the same tally (HB 385's own stored roll call reads 37-63, a
    # separate one-vote difference, and is titled FINAL PASSAGE). OPEN-1510 sets the result; the label is passage.
    hb385 = ("04/21", "H", "Read third time by title, amended, roll called on final passage, yeas 38, nays 62. Failed to pass.")  # fmt: skip
    assert label("H HB 385", "HB 385 BY SOMEONE (#633)", "4/21", 38, 62, [hb385]) == [
        "passage"
    ]


def test_no_history_line_means_no_label():
    assert label("S SB 243", "SB 243 BY KLEINPETER (#67)", "3/18", 31, 0, []) == []


def test_a_stated_line_of_another_day_or_chamber_does_not_count():
    other_day = ("03/19", "S", SB243[2])
    other_house = ("03/18", "H", SB243[2])
    for row in (other_day, other_house):
        assert (
            label("S SB 243", "SB 243 BY KLEINPETER (#67)", "3/18", 31, 0, [row]) == []
        )


def test_other_texts_are_untouched_by_a_stated_line():
    # a motion that is not passage stays unlabelled even with a matching stated line that day
    assert label("S SB 243", "PASS TO THIRD READING (#9)", "3/18", 31, 0, [SB243]) == []
    assert label("S SB 243", "FINAL PASSAGE (#9)", "3/18", 12, 1, []) == ["passage"]


def test_a_house_line_of_another_day_or_chamber_does_not_count():
    other_day = ("04/08", "H", HB782[2])
    other_senate = ("04/07", "S", HB782[2])
    for row in (other_day, other_senate):
        assert label("H HB 782", "HB 782 BY BRASS (#340)", "4/7", 100, 1, [row]) == []
