"""
OPEN-1117: an empty read inside a WV generator must end cleanly with a
warning, not raise. A bare next() on an empty result inside a generator
becomes RuntimeError "generator raised StopIteration" (PEP 479) and kills the
scrape. Fakes only: no request is made.
Run directly: `python3 -m pytest scrapers/wv/tests/test_empty_reads.py`
"""
import tempfile
from types import SimpleNamespace

import lxml.html

from ..bills import WVBillScraper
from ..events import WVEventScraper

SESSIONS = [
    {"identifier": "2025", "extras": {"senate_president": "SMITH"}},
    {"identifier": "2024"},
]


def _bills(sessions=SESSIONS):
    scraper = WVBillScraper(
        {"name": "West Virginia"}, tempfile.mkdtemp(), strict_validation=False
    )
    scraper.jurisdiction = SimpleNamespace(legislative_sessions=sessions)
    scraper.warnings = []
    scraper.warning = scraper.warnings.append
    return scraper


def _events():
    scraper = WVEventScraper(
        {"name": "West Virginia"}, tempfile.mkdtemp(), strict_validation=False
    )
    scraper.warnings = []
    scraper.warning = scraper.warnings.append
    return scraper


def test_scrape_with_session_missing_from_list_ends_cleanly():
    scraper = _bills()
    scraper.scrape_chamber = lambda chamber, session: iter(())
    # list() drives the generator: the old bare next() raised RuntimeError here
    assert list(scraper.scrape(session="1999")) == []
    assert scraper.senate_president is None
    assert any("1999" in w for w in scraper.warnings)


def test_scrape_with_known_session_unchanged():
    scraper = _bills()
    seen = []
    scraper.scrape_chamber = lambda chamber, session: iter(seen.append(chamber) or ())
    list(scraper.scrape(session="2025"))
    assert scraper.senate_president == "SMITH"
    assert seen == ["upper", "lower"]
    assert scraper.warnings == []


def test_session_without_extras_has_no_president_and_no_warning():
    scraper = _bills()
    assert scraper._senate_president("2024") is None
    assert scraper.warnings == []


def test_empty_bill_id_skipped_with_warning():
    scraper = _bills()
    scraper.get = lambda url, **kw: SimpleNamespace(text="<html></html>")
    assert list(scraper.scrape_bill("2025", "upper", "  ", "t", "http://x/b")) == []
    assert scraper.warnings


def test_amendment_link_without_href_skipped_with_warning():
    from openstates.scrape import Bill

    scraper = _bills()
    bill = Bill("SB 1", legislative_session="2025", chamber="upper", title="t")
    page = lxml.html.fromstring(
        '<div><a class="billbundle">adopted one</a>'
        '<a class="billbundle" href="http://x/a b">adopted two</a></div>'
    )
    scraper.scrape_amendments(page, bill)
    assert [v["links"][0]["url"] for v in bill.versions] == ["http://x/a%20b"]
    assert len(scraper.warnings) == 1


def test_roll_call_record_link_is_not_listed_as_an_amendment_document():
    # OPEN-1752: real shapes from the 2026 regular session bill pages (SB 937, SB 972)
    from openstates.scrape import Bill

    scraper = _bills()
    bill = Bill("SB 937", legislative_session="2026", chamber="upper", title="t")
    page = lxml.html.fromstring(
        '<div><a class="billbundle" href="https://www.wvlegislature.gov/legisdocs/2026/RS/votes/senate/03-03-0315.pdf">'
        "Charnock amendments adopted Roll No 315</a>"
        '<a class="billbundle" href="https://www.wvlegislature.gov/legisdocs/chamber/2026/RS/floor_amends/sb937 sfa 3-3 adopted.htm">'
        "SFA Charnock 3-3 adopted</a></div>"
    )
    scraper.scrape_amendments(page, bill)
    assert [v["links"][0]["url"] for v in bill.versions] == [
        "https://www.wvlegislature.gov/legisdocs/chamber/2026/RS/floor_amends/sb937%20sfa%203-3%20adopted.htm"
    ]


MEETING = '<html><body><div id="wrapleftcol">{h1}{h2}{loc}{bq}</div></body></html>'


def _meeting(**parts):
    html = MEETING.format(
        h1=parts.get("h1", "<h1>Senate Finance Committee - Agenda</h1>"),
        h2=parts.get("h2", "<h2>March 12, 2099, 3:00 PM</h2>"),
        loc=parts.get("loc", "<p>Location: 208W</p>"),
        bq=parts.get("bq", "<blockquote><p>Agenda item SB 1</p></blockquote>"),
    )
    scraper = _events()
    scraper.lxmlize = lambda url: lxml.html.fromstring(html)
    return scraper, list(scraper.scrape_meeting_page("http://x/m"))


def test_meeting_page_complete_unchanged():
    scraper, events = _meeting()
    assert len(events) == 1
    assert events[0].name == "Senate Finance Committee"
    assert scraper.warnings == []


def test_meeting_page_missing_parts_end_cleanly_with_warning():
    for missing in (
        {"h1": "<h1></h1>"},
        {"h2": "<h2><b>x</b></h2>"},
        {"loc": ""},
        {"bq": ""},
    ):
        scraper, events = _meeting(**missing)
        assert events == [], missing
        assert len(scraper.warnings) == 1, missing
