"""OPEN-1604: a Missouri bill with a blank title is saved with a fallback title, not an error.

A scheduled run died after 2 h 30 min with `'' is too short ... instance['title']` because one
bill reached the saver with an empty title (the saver strips every string, then the Bill schema
needs at least one character). The Senate path took its title from the page header unstripped;
the House path caught only a missing LongTitle element, not a whitespace-only one.

The Senate tests change the saved SB 1010 page of tests/fixtures/mo_open848 (a real senate.mo.gov
page) and the House tests change the saved HB 2885 file of tests/fixtures/mo_2026. No test makes a
live call. Each bill is run through the saver's own whitespace clean and the real schema check.
"""
import logging
import os
import re
import sys
from unittest import mock

import lxml.etree
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mo.bills import MOBillScraper, NO_TITLE_TEXT  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from openstates.scrape.base import clean_whitespace  # noqa: E402

TESTS = os.path.dirname(__file__)
SENATE = os.path.join(TESTS, "fixtures", "mo_open848")
HOUSE = os.path.join(TESTS, "fixtures", "mo_2026")
URL = (
    "https://www.senate.mo.gov/BillTracking/Bills/BillInformation?year=2026&billid=166"
)
HEADER = re.compile(r'(<div class="main-header-description"[^>]*>)[^<]*(</div>)')
SUMMARY = re.compile(r'(<div class="text-content--preformatted"[^>]*>)[^<]*(</div>)')
REAL_TITLE = (
    "Modifies provisions relating to child protection, including child abuse and "
    "endangering a child"
)


def read(folder, name):
    with open(os.path.join(folder, name), "rb") as f:
        return f.read()


def validated(bill):
    """What the saver does: clean the whitespace, then check the schema."""
    clean_whitespace(bill)
    bill.validate()
    return bill


def senate_bill(header=None, summary=None, no_summary_card=False):
    """SB 1010 from its saved page, with the header and/or summary text replaced."""
    page = read(SENATE, "SB1010.html").decode("utf-8")
    if header is not None:
        page = HEADER.sub(lambda m: m.group(1) + header + m.group(2), page)
    if summary is not None:
        page = SUMMARY.sub(lambda m: m.group(1) + summary + m.group(2), page)
    if no_summary_card:
        page = page.replace('aria-controls="billSummaryBody"', 'aria-controls="x"')
    s = MOBillScraper(jurisdiction="x", datadir="/tmp")
    s._session_id = "2026"

    def get(url, **kwargs):
        handler = re.search(r"handler=(\w+)", url)
        if handler:
            data = read(SENATE, "SB1010_%s.html" % handler.group(1))
        else:
            data = page.encode("utf-8")
        return mock.Mock(content=data, text=data.decode("utf-8"))

    with mock.patch.object(s, "get", side_effect=get):
        (bill,) = list(s._parse_senate_billpage(URL, "SB 1010", "", "2026"))
    return bill


def house_bill(long_title=None, official=None, number="HB 2885"):
    """HB 2885 from its saved file, with LongTitle (and/or the bill string) replaced."""
    xml = read(HOUSE, "HB2885.xml").decode("utf-8")
    if long_title is not None:
        xml = re.sub(r"<LongTitle>.*?</LongTitle>", long_title, xml)
    if official is not None:
        xml = xml.replace(
            "<CurrentBillString>HB 2885", "<CurrentBillString>" + official
        )
    s = MOBillScraper(jurisdiction="x", datadir="/tmp")
    out = list(
        s.parse_house_bill(
            lxml.etree.fromstring(xml.encode("utf-8")), number, "2026", "R", "2026"
        )
    )
    return [o for o in out if isinstance(o, Bill)]


def titles(bill):
    return [t["title"] for t in bill.other_titles]


def test_senate_normal_page_keeps_its_exact_title():
    bill = validated(senate_bill())
    assert bill.title == REAL_TITLE
    assert titles(bill) == [REAL_TITLE]


@pytest.mark.parametrize("header", ["", "   \n\t  "])
def test_senate_blank_header_takes_the_summary_text(header):
    bill = validated(senate_bill(header=header))
    assert bill.title.startswith(
        "SB 1010 - Under this act, a child shall not be considered"
    )
    assert titles(bill) == []  # no real header, so no alternate title is added


@pytest.mark.parametrize("header", ["", "   \n\t  "])
def test_senate_blank_header_and_blank_summary_take_the_fallback(header):
    bill = validated(senate_bill(header=header, summary="  "))
    assert bill.title == NO_TITLE_TEXT
    assert titles(bill) == []


def test_senate_blank_header_and_no_summary_card_take_the_fallback():
    bill = validated(senate_bill(header="", no_summary_card=True))
    assert bill.title == NO_TITLE_TEXT


def test_senate_header_with_spaces_around_it_is_stripped_only():
    bill = validated(senate_bill(header="  " + REAL_TITLE + " \n"))
    assert bill.title == REAL_TITLE


def test_senate_blank_header_logs_one_warning_naming_the_bill(caplog):
    with caplog.at_level(logging.WARNING):
        senate_bill(header="  ")
    blank = [r for r in caplog.records if "Blank title" in r.getMessage()]
    assert len(blank) == 1
    assert "SB 1010" in blank[0].getMessage() and URL in blank[0].getMessage()


def test_senate_normal_page_logs_no_blank_title_warning(caplog):
    with caplog.at_level(logging.WARNING):
        senate_bill()
    assert not [r for r in caplog.records if "Blank title" in r.getMessage()]


def test_senate_other_errors_are_not_swallowed():
    page_without_lr = (
        read(SENATE, "SB1010.html").decode("utf-8").replace("LR Number", "LR Num")
    )
    s = MOBillScraper(jurisdiction="x", datadir="/tmp")
    s._session_id = "2026"
    data = page_without_lr.encode("utf-8")
    with mock.patch.object(
        s, "get", return_value=mock.Mock(content=data, text=page_without_lr)
    ):
        with pytest.raises(IndexError):
            list(s._parse_senate_billpage(URL, "SB 1010", "", "2026"))


def test_house_normal_title_is_unchanged():
    (bill,) = house_bill()
    validated(bill)
    assert bill.title == (
        "Requires all proceeds from boating registrations to be deposited in the water "
        "patrol division fund and used exclusively for the water patrol division"
    )
    assert titles(bill) == ["HB 2885"]


@pytest.mark.parametrize(
    "blank", ["<LongTitle> </LongTitle>", "<LongTitle>\n\t </LongTitle>"]
)
def test_house_whitespace_only_long_title_takes_the_fallback(blank, caplog):
    with caplog.at_level(logging.WARNING):
        (bill,) = house_bill(long_title=blank)
    assert validated(bill).title == NO_TITLE_TEXT
    blank_logs = [r for r in caplog.records if "Blank title" in r.getMessage()]
    assert len(blank_logs) == 1 and "HB 2885" in blank_logs[0].getMessage()


def test_house_missing_long_title_still_takes_the_fallback():
    (bill,) = house_bill(long_title="<LongTitle></LongTitle>")
    assert validated(bill).title == NO_TITLE_TEXT


def test_house_empty_cdata_long_title_keeps_the_existing_blank_title_rules():
    # an empty CDATA section is the one way the text node is '': kept as before this change,
    # bills 1-20 are appropriations bills and the others are skipped (not a new skip)
    xml_blank = "<LongTitle><![CDATA[]]></LongTitle>"
    (approp,) = house_bill(long_title=xml_blank, number="HB 7", official="HB 7")
    assert validated(approp).title == "Appropriations Bill"
    assert house_bill(long_title=xml_blank) == []


def test_house_official_title_is_stripped_and_a_blank_one_adds_no_alternate_title():
    (bill,) = house_bill(official="HB 2885  ")
    assert titles(bill) == ["HB 2885"]
    (bill,) = house_bill(official="  ")
    assert titles(bill) == []
