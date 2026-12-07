"""OPEN-1346: an Alaska run given bill_no= reads only the bills asked for ("SSCR 1" or "SSCR1", one or a comma list).

The list page is fixtures/ak_open1188/range_list_cut.html (eight real rows of https://www.akleg.gov/basis/Bill/Range/34) plus
an SSCR 1 row built in the same shape (the real page was not fetched for this test: link text with spaces, as the other rows).
No live calls: the fake site serves saved pages and scrape_bill is replaced by a recorder.
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ak.bills import AKBillScraper  # noqa: E402
from openstates.exceptions import EmptyScrape  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "ak_open1188")
SSCR_ROW = """<tr  class="Senate">
        <td class="billRoot"><nobr><a href="/basis/Bill/Detail/34?Root=SSCR   1">SSCR   1</a></nobr></td>
        <td class="col02">SPECIAL SESSION CONCURRENT RESOLUTION</td>
        <td class="col03">SENATE RULES<BR></td>
        <td></td>
        <td class="col04">ADOPTED</td>
        <td class="col05">03/19/2025</td>
</tr>
"""
LIST = (
    open(os.path.join(FIX, "range_list_cut.html"))
    .read()
    .replace("</table>", SSCR_ROW + "</table>")
)
ALL = ["HB1", "HB20", "HB4", "HCR31", "HCR4", "SB1", "SB2", "SB3", "SSCR1"]
CONFERENCE = (
    '<html><a href="/basis/Committee/Details/34?code=X">'
    "CONFERENCE COMMITTEE ON SSCR 1 (SSCR1)</a></html>"
)


def run(**kw):
    """(calls made to scrape_bill as (chamber, bill_id, bill_type, url, conference), the scraper)."""
    s = AKBillScraper.__new__(AKBillScraper)
    s.warnings = []
    s.warning = lambda m, *a: s.warnings.append(m % a if a else m)
    s.info = lambda *a, **k: None
    calls = []
    s.get = lambda url, **k: types.SimpleNamespace(
        text=CONFERENCE if "Committee" in url else LIST
    )
    s.scrape_bill = lambda chamber, session, bill_id, bill_type, url, cc: iter(
        calls.append((chamber, bill_id, bill_type, url, cc)) or []
    )
    list(s.scrape(session="34", **kw))
    return calls, s


@pytest.mark.parametrize("typed", ["SSCR 1", "SSCR1", "sscr1", " sscr  1 "])
def test_one_bill_in_any_spelling_reads_exactly_that_bill(typed):
    calls, s = run(bill_no=typed)
    assert [c[1] for c in calls] == ["SSCR1"]
    assert not s.warnings
    assert calls[0][2] == "concurrent resolution"
    assert calls[0][3].endswith("Root=SSCR1")


def test_conference_committee_flag_is_still_set_for_the_one_bill():
    calls, _ = run(bill_no="SSCR 1")
    assert calls[0][4] is True
    calls, _ = run(bill_no="HB 1")
    assert calls[0][4] is False


def test_a_comma_list_reads_each_listed_bill_once():
    calls, _ = run(bill_no="HB 4, SB1")
    assert sorted(c[1] for c in calls) == ["HB4", "SB1"]


def test_no_bill_no_reads_every_bill_as_before():
    calls, _ = run()
    assert sorted(c[1] for c in calls) == ALL
    calls, _ = run(bill_no="")
    assert len(calls) == len(ALL)


def test_an_unknown_id_reads_nothing_and_is_logged_not_widened():
    calls, s = run(bill_no="HB999")
    assert calls == []
    assert any("HB999" in w and "not found" in w for w in s.warnings)


def test_one_unknown_in_a_list_is_logged_and_the_rest_still_read():
    calls, s = run(bill_no="SSCR1,HB999")
    assert [c[1] for c in calls] == ["SSCR1"]
    assert [w for w in s.warnings if "HB999" in w] and not any(
        "SSCR1" in w for w in s.warnings
    )


def test_bill_no_ignores_start_so_a_quiet_window_does_not_hide_the_bill():
    # start in the future would skip every bill (EmptyScrape) on a plain run
    with pytest.raises(EmptyScrape):
        run(start="2026-12-01T00:00:00")
    calls, _ = run(bill_no="SB1", start="2026-12-01T00:00:00")
    assert [c[1] for c in calls] == ["SB1"]


@pytest.mark.parametrize("junk", [",", " ", " , ,"])
def test_a_bill_no_that_names_no_bill_reads_nothing_not_the_whole_session(junk):
    calls, s = run(bill_no=junk)
    assert calls == []
    assert any("names no bill" in w for w in s.warnings)
