"""OPEN-1147: a Kansas history row for a scheduled hearing (no Date cell) is skipped quietly; any other dateless row
still warns.

The v110 probe (10 bills) logged 18 lines "No date found for action row Hearing: <weekday, date, time, room> event for
SBn". The warning fires only for a row with no Date cell, so those rows are calendar entries that carry their date in
their text. The 17 real bills in tests/fixtures/ks_open1006 (every dated row of each) hold no row reading "Hearing:",
and the hearings calendar is read by ks/events.py. The hearing row below is CONSTRUCTED from the logged shape (no saved
page holds one); no test makes a live call.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ks.bills import KSBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

HEARING = "Hearing: Tuesday, January 14, 2025, 9:30 AM, Room 546-S event for SB1 in 2025-2026"  # constructed


def run(rows_html):
    warnings = []
    page = (
        f"<html><body><table>{rows_html}</table>"
        '<nav aria-label="Pagination"></nav></body></html>'
    )
    scraper = KSBillScraper.__new__(KSBillScraper)
    scraper.get = lambda url, **kw: types.SimpleNamespace(text=page)
    scraper.logger = types.SimpleNamespace(
        warning=lambda m, *a, **k: warnings.append(m)
    )
    bill = Bill("SB 1", "2025-2026", "A bill", chamber="upper")
    scraper._parse_actions("/bills/SB1/", bill)
    return bill.actions, warnings


def dated(text, date="2025-01-14"):
    return (
        f'<tr class="history-row"><td class="col-primary">{text}</td>'
        f'<td data-label="Date">{date}</td>'
        '<td><span class="history-chamber">Senate</span></td></tr>'
    )


def dateless(text):
    return f'<tr class="history-row"><td class="col-primary">{text}</td></tr>'


def test_a_dateless_hearing_row_is_skipped_without_a_warning_and_the_actions_stay():
    actions, warnings = run(dateless(HEARING) + dated("Introduced"))

    assert [a["description"] for a in actions] == ["Introduced"]
    assert warnings == []


def test_another_dateless_row_still_warns_and_is_skipped():
    actions, warnings = run(dateless("Referred to a committee") + dated("Introduced"))

    assert [a["description"] for a in actions] == ["Introduced"]
    assert warnings == [
        "No date found for action row Referred to a committee for SB 1 in 2025-2026"
    ]


def test_a_dated_row_is_kept_even_if_its_text_starts_with_hearing():
    actions, warnings = run(dated("Hearing: waived"))

    assert [a["description"] for a in actions] == ["Hearing: waived"]
    assert warnings == []
