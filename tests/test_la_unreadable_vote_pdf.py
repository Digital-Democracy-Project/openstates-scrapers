"""OPEN-1819: one unreadable Louisiana vote PDF must not stop the whole run.

An unreadable or truncated vote PDF converts to empty text and lxml raises
ParserError("Document is empty"). The scraper skips that one vote with a warning and carries
on. The PDF converter and the download are replaced; no request leaves the test.
"""
import os
import sys
from unittest import mock

import lxml.etree
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from la import bills as la_bills  # noqa: E402
from la.bills import LABillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

BAD_URL = "https://legis.la.gov/legis/ViewDocument.aspx?d=1"
GOOD_URL = "https://legis.la.gov/legis/ViewDocument.aspx?d=2"
PAGE = (
    "<html><body>"
    f'<a href="{BAD_URL}">House Vote on HB 1, FINAL PASSAGE (#1)</a>'
    f'<a href="{GOOD_URL}">House Vote on HB 1, FINAL PASSAGE (#2)</a>'
    "</body></html>"
)
GOOD_TEXT = "<html><body>Date: 5/29/2026\nYEAS\nSmith\nNAYS\nDoe\nTotal\n</body></html>"


def run(monkeypatch, texts, caplog):
    """Scrape the two votes; texts maps a PDF address to the text the converter returns."""
    temp_paths = []

    def urlretrieve(url, path):
        temp_paths.append(path)
        scraper.current = url

    scraper = LABillScraper(jurisdiction="x", datadir="/tmp")
    scraper.get = mock.Mock(return_value=mock.Mock(text=PAGE))
    scraper.urlretrieve = urlretrieve
    monkeypatch.setattr(
        la_bills, "convert_pdf", lambda path, type: texts[scraper.current]
    )
    bill = Bill("HB 1", "2026", "x", chamber="lower")
    votes = list(
        scraper.scrape_votes(bill, "https://legis.la.gov/legis/BillDocs.aspx?i=1")
    )
    return scraper, votes, temp_paths


def test_unreadable_pdf_is_skipped_and_the_next_vote_is_scraped(monkeypatch, caplog):
    with caplog.at_level("WARNING"):
        scraper, votes, temp_paths = run(
            monkeypatch, {BAD_URL: "", GOOD_URL: GOOD_TEXT}, caplog
        )
    assert [v.dedupe_key for v in votes] == [GOOD_URL]
    assert f"BAD VOTE: unreadable PDF {BAD_URL}" in caplog.text
    assert scraper.unreadable_vote_pdfs == 1
    assert len(temp_paths) == 2
    assert not any(os.path.exists(p) for p in temp_paths)


def test_two_good_pdfs_count_nothing(monkeypatch, caplog):
    scraper, votes, _ = run(
        monkeypatch, {BAD_URL: GOOD_TEXT, GOOD_URL: GOOD_TEXT}, caplog
    )
    assert len(votes) == 2
    assert scraper.unreadable_vote_pdfs == 0


def test_other_errors_still_stop_the_run(monkeypatch, caplog):
    temp_paths = []
    scraper = LABillScraper(jurisdiction="x", datadir="/tmp")
    scraper.urlretrieve = lambda url, path: temp_paths.append(path)

    def broken(path, type):
        raise ValueError("not a parser error")

    monkeypatch.setattr(la_bills, "convert_pdf", broken)
    bill = Bill("HB 1", "2026", "x", chamber="lower")
    with pytest.raises(ValueError):
        list(scraper.scrape_vote(bill, "House Vote on HB 1, FINAL PASSAGE", BAD_URL))
    # the temp file is removed on this path too
    assert not os.path.exists(temp_paths[0])
    assert scraper.unreadable_vote_pdfs == 0


def test_empty_text_really_raises_parser_error():
    # the premise: pdf_to_lxml on empty text raises the error the scraper catches
    with mock.patch.object(la_bills, "convert_pdf", return_value=""):
        with pytest.raises(lxml.etree.ParserError):
            LABillScraper(jurisdiction="x", datadir="/tmp").pdf_to_lxml("x")


def test_the_run_ends_with_one_line_giving_the_skipped_count(caplog):
    scraper = LABillScraper(jurisdiction="x", datadir="/tmp")
    scraper.jurisdiction = mock.Mock(
        legislative_sessions=[
            {
                "identifier": "2026",
                "start_date": "2026-03-09",
                "extras": {"session_id": "26RS"},
            }
        ]
    )
    scraper._get_bill_abbreviations = mock.Mock(return_value={"upper": [], "lower": []})
    scraper.unreadable_vote_pdfs = (
        7  # left over from an earlier run: reset at the start
    )
    with caplog.at_level("INFO"):
        assert list(scraper.scrape(session="2026")) == []
    assert "LA: 0 vote PDFs skipped as unreadable" in caplog.text
