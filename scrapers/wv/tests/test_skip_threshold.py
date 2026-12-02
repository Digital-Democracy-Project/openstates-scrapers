"""
OPEN-1118: after the OPEN-1117 empty-read guards, a site-wide layout change must
not end as a successful run with no data. The guards count what they skip; at
the end of the scrape the run raises when more than MAX_SKIPPED_*_SHARE of the
meeting pages dated this year or later (bills) were skipped. Pages that return silently
(Error, test, unparseable date, last year's meeting) are not counted; a current page with
no h2 is (OPEN-1119).
Below the limit a skip only warns. Fakes only: no request is made.
Run directly: `python3 -m pytest scrapers/wv/tests/test_skip_threshold.py`
"""
import datetime
import tempfile
from types import SimpleNamespace

import lxml.html

from ..bills import MAX_SKIPPED_BILL_SHARE, WVBillScraper
from ..events import MAX_SKIPPED_PAGE_SHARE, WVEventScraper

GOOD = (
    '<html><body><div id="wrapleftcol"><h1>Senate Finance Committee - Agenda</h1>'
    "<h2>March 12, 2099, 3:00 PM</h2><p>Location: 208W</p>"
    "<blockquote><p>Agenda item SB 1</p></blockquote></div></body></html>"
)
# the site changed: the committee name and the date are gone, the h2 is still there
BROKEN = GOOD.replace("<h1>Senate Finance Committee - Agenda</h1>", "")


def _events(pages):
    """An event scraper whose committee crawl reads the given meeting pages."""
    scraper = WVEventScraper(
        {"name": "West Virginia"}, tempfile.mkdtemp(), strict_validation=False
    )
    scraper.warnings = []
    scraper.warning = scraper.warnings.append
    scraper.lxmlize = lambda url: lxml.html.fromstring(pages[url])

    def committees(chamber, url):
        if chamber == "Senate":
            for page_url in pages:
                yield from scraper.scrape_meeting_page(page_url)

    scraper.scrape_committees = committees
    scraper.scrape_interim_schedules = lambda: iter(())
    return scraper


def _run(scraper):
    """Drive scrape() to the end; return (events written, error or None)."""
    out, error = [], None
    try:
        for event in scraper.scrape():
            out.append(event)
    except RuntimeError as e:
        error = e
    return out, error


def _pages(good, broken):
    pages = {f"http://x/g{i}": GOOD.replace("Finance", f"Fin{i}") for i in range(good)}
    pages.update({f"http://x/b{i}": BROKEN for i in range(broken)})
    return pages


def test_events_over_the_limit_raises_at_the_end_and_keeps_what_was_read():
    scraper = _events(_pages(good=2, broken=2))  # 2 of 4 = 50%
    out, error = _run(scraper)
    assert error is not None and "2 of 4" in str(error)
    assert len(out) == 2  # yielded before the raise
    assert (scraper.meeting_pages_read, scraper.meeting_pages_skipped) == (4, 2)


def test_events_missing_location_guard_is_counted_too():
    no_location = GOOD.replace("<p>Location: 208W</p>", "")
    pages = {"http://x/g": GOOD, "http://x/n1": no_location, "http://x/n2": no_location}
    scraper = _events(pages)
    out, error = _run(scraper)
    assert error is not None and "2 of 3" in str(error)
    assert scraper.meeting_pages_skipped == 2


def test_events_zero_from_n_pages_raises():
    scraper = _events(_pages(good=0, broken=3))
    out, error = _run(scraper)
    assert out == [] and error is not None and "3 of 3" in str(error)


def _silent(page_html):
    """Three copies of one page that the scraper returns from without a warning."""
    scraper = _events({f"http://x/s{i}": page_html for i in range(3)})
    out, error = _run(scraper)
    assert out == [] and error is None, error
    assert scraper.warnings == []
    assert scraper.meeting_pages_read == 0 and scraper.meeting_pages_skipped == 0


def test_events_last_years_meetings_in_early_january_do_not_raise():
    # every meeting listed is from last year: nothing is current-year, nothing is counted
    last_year = datetime.date.today().year - 1
    _silent(GOOD.replace("2099", str(last_year)))


def test_events_error_page_does_not_raise():
    _silent("<html><body><div>Error</div></body></html>")


NO_H2 = '<html><body><div id="wrapleftcol"><h1>x</h1></div></body></html>'


def test_events_error_page_without_h2_does_not_count():
    # an Error page has no h2 either: it is told apart by the Error check, not counted
    _silent('<html><body><div>Error</div><div id="wrapleftcol"></div></body></html>')


def test_events_test_page_does_not_raise():
    _silent(GOOD.replace("March 12, 2099, 3:00 PM", "test, test"))


def test_events_unparseable_date_does_not_raise():
    _silent(GOOD.replace("March 12, 2099, 3:00 PM", "Date to be decided"))


def test_events_interim_schedule_events_do_not_matter():
    # no meeting pages at all, but the interim schedule gives events: no raise
    scraper = _events({})
    scraper.scrape_interim_schedules = lambda: iter(["interim event"])
    out, error = _run(scraper)
    assert out == ["interim event"] and error is None


def test_events_interim_events_do_not_hide_a_broken_layout():
    scraper = _events(_pages(good=0, broken=3))
    scraper.scrape_interim_schedules = lambda: iter(["interim event"])
    out, error = _run(scraper)
    assert out == ["interim event"] and error is not None


def test_events_every_current_page_without_h2_raises():
    scraper = _events({f"http://x/n{i}": NO_H2 for i in range(5)})
    out, error = _run(scraper)
    assert out == [] and error is not None and "5 of 5" in str(error)
    assert (scraper.meeting_pages_read, scraper.meeting_pages_skipped) == (5, 5)


def test_events_a_few_pages_without_h2_below_the_limit_only_warn():
    pages = _pages(good=19, broken=0)
    pages["http://x/n"] = NO_H2  # 1 of 20
    scraper = _events(pages)
    out, error = _run(scraper)
    assert error is None and len(out) == 19
    assert any("skipped 1 of 20" in w for w in scraper.warnings)


def test_events_no_h2_pages_count_with_the_other_skips_in_one_share():
    pages = _pages(good=2, broken=1)
    pages["http://x/n"] = NO_H2  # 2 of 4 together
    out, error = _run(_events(pages))
    assert error is not None and "2 of 4" in str(error)


def test_events_no_h2_pages_do_not_dilute_or_hide_noise():
    pages = {"http://x/n": NO_H2}
    pages.update(
        {
            f"http://x/e{i}": "<html><body><div>Error</div></body></html>"
            for i in range(30)
        }
    )
    out, error = _run(_events(pages))
    assert error is not None and "1 of 1" in str(error)


def _committee(list_year, meeting_html):
    """The real scrape_committee_page: a committee page with no h2 of its own and
    one agenda row dated list_year, whose meeting page is meeting_html."""
    committee = (
        '<html><body><div id="wrapleftcol"><h1>Finance</h1></div><table><tr><td>'
        f'<a href="http://x/agendas.cfm">March 12, {list_year}</a></td></tr></table></body></html>'
    )
    pages = {"http://x/c": committee, "http://x/agendas.cfm": meeting_html}
    scraper = _events(pages)
    out = list(scraper.scrape_committee_page("http://x/c"))
    return scraper, out


def test_events_committee_page_without_h2_and_last_years_rows_count_nothing():
    # early January: the committee page has no h2 and its rows are last year's:
    # the row filter keeps them from ever reaching the meeting page
    scraper, out = _committee(datetime.date.today().year - 1, NO_H2)
    assert out == [] and scraper.meeting_pages_read == 0


def test_events_committee_row_dated_this_year_with_no_h2_counts():
    scraper, out = _committee(datetime.date.today().year, NO_H2)
    assert out == []
    assert (scraper.meeting_pages_read, scraper.meeting_pages_skipped) == (1, 1)


def test_events_h2_without_text_counts_as_a_skipped_page():
    scraper = _events(
        {"http://x/a": GOOD.replace("March 12, 2099, 3:00 PM", "<b>x</b>")}
    )
    out, error = _run(scraper)
    assert error is not None and "1 of 1" in str(error)


def test_events_noise_pages_do_not_dilute_a_broken_layout():
    # 3 broken current-year pages plus many silent ones: still 100% of the counted pages
    pages = _pages(good=0, broken=3)
    pages.update(
        {
            f"http://x/e{i}": "<html><body><div>Error</div></body></html>"
            for i in range(30)
        }
    )
    out, error = _run(_events(pages))
    assert error is not None and "3 of 3" in str(error)


def test_events_future_dated_pages_count_like_current_year_ones():
    # the scraper keeps meetings dated this year or later, so a broken future-dated
    # page is a skip and a good one is a read (the pages here are dated 2099)
    scraper = _events(_pages(good=1, broken=1))
    out, error = _run(scraper)
    assert (scraper.meeting_pages_read, scraper.meeting_pages_skipped) == (2, 1)


def test_events_below_the_limit_warns_and_succeeds():
    scraper = _events(_pages(good=19, broken=1))  # 1 of 20 = 5%
    out, error = _run(scraper)
    assert error is None and len(out) == 19
    assert any("skipped 1 of 20" in w for w in scraper.warnings)


def test_events_exactly_at_the_limit_passes():
    scraper = _events(_pages(good=9, broken=1))  # 1 of 10 = 10%, not over
    out, error = _run(scraper)
    assert error is None and len(out) == 9


def test_events_no_meeting_pages_does_not_raise():
    scraper = _events({})
    out, error = _run(scraper)
    assert out == [] and error is None
    assert scraper.warnings == []


def test_events_counters_reset_on_every_scrape():
    scraper = _events(_pages(good=1, broken=0))
    _run(scraper)
    _run(scraper)
    assert scraper.meeting_pages_read == 1


def test_events_limit_is_ten_percent():
    assert MAX_SKIPPED_PAGE_SHARE == 0.10


# ---- bills.py: the empty-bill-id guard -------------------------------------


def _bills(ids):
    scraper = WVBillScraper(
        {"name": "West Virginia"}, tempfile.mkdtemp(), strict_validation=False
    )
    scraper.jurisdiction = SimpleNamespace(legislative_sessions=[])
    scraper.warnings = []
    scraper.warning = scraper.warnings.append
    scraper.get = lambda url, **kw: SimpleNamespace(text="<html></html>")

    def chamber(chamber, session):
        for i, bill_id in enumerate(ids):
            yield from scraper.scrape_bill(
                session, chamber, bill_id, "t", f"http://x/b{i}"
            )

    scraper.scrape_chamber = chamber
    return scraper


def _run_bills(scraper):
    out, error = [], None
    try:
        for bill in scraper.scrape(chamber="upper", session="2025"):
            out.append(bill)
    except RuntimeError as e:
        error = e
    return out, error


def test_bills_over_the_limit_raises_at_the_end_and_keeps_what_was_read():
    scraper = _bills(["SB 1", "SB 2", " ", ""])  # 2 of 4
    out, error = _run_bills(scraper)
    assert error is not None and "2 of 4" in str(error)
    assert len(out) == 2


def test_bills_zero_from_n_raises():
    out, error = _run_bills(_bills([" ", " "]))
    assert out == [] and error is not None and "2 of 2" in str(error)


def test_bills_below_the_limit_warns_and_succeeds():
    scraper = _bills([f"SB {i}" for i in range(1, 20)] + [" "])  # 1 of 20
    out, error = _run_bills(scraper)
    assert error is None and len(out) == 19
    assert any("skipped 1 of 20" in w for w in scraper.warnings)


def test_bills_none_read_does_not_raise():
    out, error = _run_bills(_bills([]))
    assert out == [] and error is None


def test_bills_limit_is_ten_percent():
    assert MAX_SKIPPED_BILL_SHARE == 0.10
