"""OPEN-1404: Connecticut's CSV reader finds its columns whatever the header's dress.

The 2026-12-08 probe died with KeyError 'comm_code' and saved no file, so the real header is
unknown. These fixtures are written by us in the shape of CT's FTP files (comma-separated, quoted
fields, CRLF); none was fetched from CT. No test makes a live call.
"""
import os
import sys
import types
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ct.bills import CTBillScraper  # noqa: E402
from ct.events import CTEventScraper  # noqa: E402
from ct.utils import CSVColumnsError, open_csv  # noqa: E402

COMMITTEE_ROWS = (
    '"JUD","Judiciary Committee"\r\n"FIN","Finance, Revenue and Bonding Committee"\r\n'
)
EXPECTED = [
    {"comm_code": "JUD", "comm_name": "Judiciary Committee"},
    {"comm_code": "FIN", "comm_name": "Finance, Revenue and Bonding Committee"},
]


def fake(text, encoding="utf-8"):
    return types.SimpleNamespace(content=text.encode(encoding))


def read(header, rows=COMMITTEE_ROWS, **kw):
    return [dict(r) for r in open_csv(fake(header + "\r\n" + rows), **kw)]


def test_clean_header_unchanged():
    assert read('"comm_code","comm_name"') == EXPECTED


def test_bom_header_found():
    assert read('﻿"comm_code","comm_name"', required=("comm_code",)) == EXPECTED


def test_bom_header_found_after_cp1252_fallback():
    # A stray 0x96 deep in the file makes the utf-8 decode fail; the BOM then reads "ï»¿".
    raw = b'\xef\xbb\xbf"comm_code","comm_name"\r\n"JUD","Judiciary \x96 Committee"\r\n'
    rows = list(open_csv(types.SimpleNamespace(content=raw), required=("comm_code",)))
    assert rows[0]["comm_code"] == "JUD"


@pytest.mark.parametrize(
    "header",
    [
        '" comm_code ","comm_name  "',
        '"COMM_CODE","Comm_Name"',
        '"Comm_Code\t","comm_name"',
    ],
)
def test_padded_or_recased_header_found(header):
    assert read(header, required=("comm_code", "comm_name")) == EXPECTED


def test_missing_column_names_headers_and_row_count():
    with pytest.raises(CSVColumnsError) as err:
        read('"code","name"', required=("comm_code",), source="committee.csv")
    msg = str(err.value)
    assert "committee.csv" in msg
    assert "['comm_code']" in msg
    assert "'code'" in msg and "'name'" in msg
    assert "data rows read: 2" in msg


def test_empty_file_is_reported_not_silent():
    with pytest.raises(CSVColumnsError) as err:
        open_csv(fake(""), required=("comm_code",))
    assert "data rows read: 0" in str(err.value)


def test_error_shows_the_header_as_written():
    with pytest.raises(CSVColumnsError) as err:
        read('" Code ","NAME"', required=("comm_code",))
    assert "[' Code ', 'NAME']" in str(err.value)


def test_non_csv_body_shows_what_arrived():
    page = "<html><body>Service unavailable</body></html>\r\n<p>try later</p>\r\n"
    with pytest.raises(CSVColumnsError) as err:
        open_csv(fake(page), required=("comm_code",))
    assert "Service unavailable" in str(err.value)


def test_no_required_columns_is_plain_reader():
    # callers that name no columns see exactly the old behaviour
    assert read('"comm_code","comm_name"', required=()) == EXPECTED


def test_header_only_file_with_right_columns_is_fine():
    assert (
        list(open_csv(fake('"comm_code","comm_name"\r\n'), required=("comm_code",)))
        == []
    )


@pytest.mark.parametrize(
    "header", ['﻿"comm_code","comm_name"', '" COMM_CODE","comm_name "']
)
def test_committee_names_scraper_reads_odd_headers(header):
    scraper = CTBillScraper.__new__(CTBillScraper)
    scraper._committee_names = {}
    scraper.get = mock.Mock(return_value=fake(header + "\r\n" + COMMITTEE_ROWS))
    scraper.scrape_committee_names()
    assert scraper._committee_names == {
        "JUD": "Judiciary",
        "FIN": "Finance, Revenue and Bonding",
    }


def test_committee_names_scraper_error_names_the_file_and_headers():
    scraper = CTBillScraper.__new__(CTBillScraper)
    scraper._committee_names = {}
    scraper.get = mock.Mock(return_value=fake('"code","name"\r\n"JUD","x"\r\n'))
    with pytest.raises(CSVColumnsError, match=r"committee\.csv.*'code'.*rows read: 1"):
        scraper.scrape_committee_names()


def test_events_get_comm_codes_reads_odd_header():
    scraper = CTEventScraper.__new__(CTEventScraper)
    scraper.get = mock.Mock(
        return_value=fake('﻿" Comm_Code","comm_name"\r\n' + COMMITTEE_ROWS)
    )
    assert scraper.get_comm_codes() == [
        ("JUD", "Judiciary Committee"),
        ("FIN", "Finance, Revenue and Bonding Committee"),
    ]


def test_subject_and_history_readers_use_the_shared_reader():
    scraper = CTBillScraper.__new__(CTBillScraper)
    scraper._subjects = {}
    scraper._subjects = __import__("collections").defaultdict(list)
    scraper.get = mock.Mock(
        return_value=fake('﻿"BILL_NUM","Subj_Desc"\r\n"HB05001","Taxes"\r\n')
    )
    scraper.scrape_subjects()
    assert scraper._subjects == {"HB05001": ["Taxes"]}

    scraper.action_list = {}
    scraper.get = mock.Mock(
        return_value=fake(
            '"bill_num","act_date","act_desc","qual1","qual2"\r\n'
            '"HB05001","2026-02-01 00:00:00","Filed","",""\r\n'
        )
    )
    scraper.scrape_bill_history()
    assert list(scraper.action_list) == ["HB05001"]

    scraper.get = mock.Mock(return_value=fake('"num","date"\r\n"HB05001","x"\r\n'))
    with pytest.raises(CSVColumnsError, match="bill_history.csv"):
        scraper.scrape_bill_history()


def test_headers_that_collide_after_normalising_fail_loudly():
    with pytest.raises(CSVColumnsError, match="collide"):
        read('"comm_code"," COMM_CODE","comm_name"', rows='"A","B","C"\r\n')


def test_verbatim_repeated_header_parses_as_before():
    rows = read('"a","a","b"', rows='"1","2","3"\r\n')
    assert rows == [{"a": "2", "b": "3"}]


def test_every_call_site_requires_its_unconditional_columns():
    def scraper():
        s = CTBillScraper.__new__(CTBillScraper)
        s._subjects = __import__("collections").defaultdict(list)
        s._committee_names = {}
        s.action_list = {}
        return s

    bad = fake('"x","y"\r\n"1","2"\r\n')
    cases = [
        (lambda s: list(s.scrape_bill_info("2026", ["upper"])), "bill_info.csv"),
        (lambda s: s.scrape_bill_history(), "bill_history.csv"),
        (lambda s: s.scrape_subjects(), "subject.csv"),
        (lambda s: s.scrape_committee_names(), "committee.csv"),
    ]
    for call, name in cases:
        s = scraper()
        s.get = mock.Mock(return_value=bad)
        with pytest.raises(CSVColumnsError, match=name):
            call(s)
    ev = CTEventScraper.__new__(CTEventScraper)
    ev.get = mock.Mock(return_value=bad)
    with pytest.raises(CSVColumnsError, match="committee.csv"):
        ev.get_comm_codes()
