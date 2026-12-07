"""OPEN-1371: Texas vote events carry a number the broker can order same-day votes by.

The House journal prints "(Record N)" on every roll call, rising through the session; tx/votes.py parsed it but
stored nothing, so a bill's second-reading and third-reading votes of one day (73 bill-chambers, 140 events
labelled passage on the 892 replica) could not be told apart. The Senate journal prints no Record number (the
real page below: "Yeas 31, Nays 0."), so each of its votes is numbered by its place among the day's votes.

The two real pages in tests/fixtures/tx_open1371 are the probe samples of 2026-12-03 (89R House day 1, 89R Senate
01-14). The other journals are built from the paragraph shapes tx/votes.py documents ("SB 186 was passed by (Record
2040): 122 Yeas, 17 Nays, ..."); the 29 journal pages behind the 36 same-day groups were not saved.
"""
import collections
import logging
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402

from tx.votes import TXVoteScraper, clean_journal, votes  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "tx_open1371")
HOUSE_KEY = "house-rollcall-num"
SENATE_KEY = "senate-rollcall-num"


class _Resp:
    def __init__(self, text):
        self.text = text


def para(text):
    return f'<div class="textpara">{text}</div><br>'


def journal(*paragraphs):
    # the closing paragraph is there because the scanners read the paragraph that follows a vote
    paragraphs = paragraphs + ("The House adjourned.",)
    return "<html><body>" + "".join(para(p) for p in paragraphs) + "</body></html>"


def house_day(date, *paragraphs):
    return journal(f"The House met at 10 a.m. {date}", *paragraphs)


def scraper_for(html_by_url):
    scraper = TXVoteScraper.__new__(TXVoteScraper)
    scraper._seen_vote_keys = set()
    scraper._senate_members = []
    scraper._journal_votes_numbered = collections.Counter()
    scraper.logger = logging.getLogger("tx-test")
    scraper.get = lambda url: _Resp(html_by_url[url])
    scraper.get_session_start_date_string = lambda session: "2025-08-15"
    return scraper


def house_url(name="89C2DAY05FINAL.HTM"):
    return "https://journals.house.texas.gov/HJRNL/892/HTML/" + name


def senate_url(name="89S2SJ09-02-F.HTM"):
    return "https://journals.senate.texas.gov/SJRNL/892/HTML/" + name


def scrape_house(html, url=None, scraper=None, session="892", part="89C2"):
    url = url or house_url()
    scraper = scraper or scraper_for({url: html})
    return list(scraper.scrape_journal(url, "lower", session, part))


def scrape_senate(html, url=None, scraper=None, session="892", part="89S2"):
    url = url or senate_url()
    scraper = scraper or scraper_for({url: html})
    return list(scraper.scrape_journal(url, "upper", session, part))


def real_page(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return handle.read()


def test_real_house_page_stores_its_record_number():
    events = scrape_house(
        real_page("89RDAY01FINAL.HTM"),
        "https://journals.house.texas.gov/HJRNL/89R/HTML/89RDAY01FINAL.HTM",
        session="89R",
        part="89R",
    )
    assert [e.extras for e in events] == [{HOUSE_KEY: "1"}]
    assert '"identifier": "HR 1"' in events[0].bill


def test_real_senate_page_has_no_record_so_the_vote_is_numbered_by_place():
    events = scrape_senate(
        real_page("89RSJ01-14-F.HTM"),
        "https://journals.senate.texas.gov/SJRNL/89R/HTML/89RSJ01-14-F.HTM",
        session="89R",
        part="89R",
    )
    assert [e.extras for e in events] == [{SENATE_KEY: "1"}]


def test_second_and_third_reading_of_one_bill_on_one_day_get_different_numbers():
    html = house_day(
        "Tuesday, August 26, 2025",
        "<b>HB 8</b> was passed to engrossment by (Record 211):  71 Yeas, 63 Nays, 2 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
        "<b>HB 8</b> was passed by (Record 240):  78 Yeas, 58 Nays, 2 Present, not voting.",
        "Yeas &#x2014; Alders; Allen.",
    )
    events = scrape_house(html)
    numbers = [int(e.extras[HOUSE_KEY]) for e in events]
    assert numbers == [211, 240]
    # ordering by number puts the final vote last
    last = max(events, key=lambda e: int(e.extras[HOUSE_KEY]))
    assert last.counts[0]["value"] == 78


def bill_of(vote):
    return re.search(r'"identifier": "([^"]+)"', vote.bill).group(1)


def test_votes_come_out_in_journal_order_not_scanner_order():
    # one paragraph of each kind the four scanners read, in a journal order that is not the order the
    # scanners run in (roll calls first, then voice votes, then short counts, then local calendar entries)
    root = lxml.html.fromstring(
        journal(
            "The House met at 10 a.m.",
            "<b>HB 8</b> was passed to engrossment by (Record 211):  71 Yeas, 63 Nays, 0 Present, not voting.",
            "Yeas &#x2014; Alders.",
            "<b>SB 2474</b> (Hinojosa)",
            "Relating to civil and administrative penalties.",
            '(viva voce vote) (30-1) "Nay" Middleton (29-2) "Nay" Middleton',
            "<b>SB 422</b> (Cook - no) (135 - 3 - 1)",
            "<b>HB 9</b> was read second time. The motion prevailed by a viva voce vote.",
            "All Members are deemed to have voted Yea except as follows:",
            "<b>HB 10</b> was passed by (Record 240):  78 Yeas, 58 Nays, 0 Present, not voting.",
            "Yeas &#x2014; Alders.",
        )
    )
    clean_journal(root, logging.getLogger("tx-test"))
    events = list(votes(root, "892", "lower"))
    assert [(bill_of(v), v.extras.get(HOUSE_KEY)) for v in events] == [
        ("HB 8", "211"),
        ("SB 2474", None),
        ("SB 2474", None),
        ("SB 422", None),
        ("HB 9", None),
        ("HB 10", "240"),
    ]


def test_a_house_voice_vote_has_no_number():
    html = house_day(
        "Tuesday, August 26, 2025",
        "<b>HB 9</b> was read second time. The motion prevailed by a viva voce vote.",
        "All Members are deemed to have voted Yea except as follows:",
        "An end paragraph.",
    )
    events = scrape_house(html)
    assert [e.extras for e in events] == [{}]


def test_senate_votes_are_numbered_in_the_order_the_journal_prints_them():
    html = journal(
        "<b>HB 15</b> on third reading",
        "The bill was read third time and was passed by the following vote:  Yeas 22, Nays 5.",
        "<b>HB 27</b> on third reading",
        "The bill was read third time and was passed by the following vote:  Yeas 26, Nays 1.",
        "<b>HB 15</b> motion to reconsider",
        "The bill was read third time and was passed by the following vote:  Yeas 18, Nays 9.",
    )
    events = scrape_senate(html)
    assert [(e.extras[SENATE_KEY], e.counts[0]["value"]) for e in events] == [
        ("1", 22),
        ("2", 26),
        ("3", 18),
    ]


def test_senate_numbering_continues_into_the_days_continuation_file():
    first = journal(
        "<b>HB 4</b> on third reading",
        "The bill was read third time and was passed by the following vote:  Yeas 18, Nays 8.",
    )
    second = journal(
        "<b>HB 4</b> on third reading",
        "The bill was read third time and was passed by the following vote:  Yeas 17, Nays 10.",
    )
    scraper = scraper_for(
        {
            senate_url("89S2SJ08-22-F.HTM"): first,
            senate_url("89S2SJ08-22-F1.HTM"): second,
        }
    )
    a = scrape_senate(None, senate_url("89S2SJ08-22-F.HTM"), scraper)
    b = scrape_senate(None, senate_url("89S2SJ08-22-F1.HTM"), scraper)
    assert [e.extras[SENATE_KEY] for e in a + b] == ["1", "2"]


def test_the_same_journal_read_twice_gives_one_event_and_no_number_gap():
    html = journal(
        "<b>HB 15</b> on third reading",
        "The bill was read third time and was passed by the following vote:  Yeas 22, Nays 5.",
        "<b>HB 27</b> on third reading",
        "The bill was read third time and was passed by the following vote:  Yeas 26, Nays 1.",
    )
    scraper = scraper_for({senate_url(): html})
    again = scrape_senate(None, None, scraper) + scrape_senate(None, None, scraper)
    assert [e.extras[SENATE_KEY] for e in again] == ["1", "2"]


def test_scrape_reads_the_days_f_file_before_its_f1_file(monkeypatch):
    # the production loop (TXVoteScraper.scrape) decides the order; nothing here calls the files in order by hand
    first = journal(
        "<b>HB 4</b> on third reading",
        "The bill was read third time and was passed by the following vote:  Yeas 18, Nays 8.",
    )
    second = journal(
        "<b>HB 4</b> on third reading",
        "The bill was read third time and was passed by the following vote:  Yeas 17, Nays 10.",
    )
    pages = {
        senate_url("89S2SJ08-22-F.HTM"): first,
        senate_url("89S2SJ08-22-F1.HTM"): second,
    }
    scraper = scraper_for(pages)
    asked = []

    def get(url):
        asked.append(url)
        return _Resp(pages[url])

    scraper.get = get
    scraper.warning = lambda *args, **kwargs: None
    events = list(scraper.scrape("892", "upper", url_match="89S2SJ08-22"))
    assert [u.rsplit("/", 1)[1] for u in dict.fromkeys(asked)] == [
        "89S2SJ08-22-F.HTM",
        "89S2SJ08-22-F1.HTM",
    ]
    assert [(e.extras[SENATE_KEY], e.counts[0]["value"]) for e in events] == [
        ("1", 18),
        ("2", 17),
    ]
