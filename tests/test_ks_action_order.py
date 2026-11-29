"""OPEN-1006: Kansas bill actions are stored oldest first.

kslegislature.gov lists a bill's history newest first, a day's actions included, 20 rows a page. The rows in
tests/fixtures/ks_open1006/site_history_rows.json are real: 17 Kansas 2025-2026 bills (the 10 probe-sample bills
SB 1 to SB 10 and the 7 bills of the 10-11 April 2026 votes) in the site's own row order, as the scraper read them
before this change (date, chamber, action). The test puts them back into history pages (20 rows a page, "Next" on
all but the last) and runs the scraper's own reader over them. No test makes a live call.
"""
import json
import math
import os
import sys
import types
from html import escape

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ks.bills import KSBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "ks_open1006", "site_history_rows.json"
)
with open(FIXTURE) as f:
    SITE = json.load(f)

CHAMBER_NAME = {"upper": "Senate", "lower": "House"}


def history_page(rows, has_next):
    body = "".join(
        '<tr class="history-row">'
        f'<td class="col-primary">{escape(text)}</td>'
        f'<td data-label="Date">{date}</td>'
        f'<td><span class="history-chamber">{CHAMBER_NAME[chamber]}</span></td>'
        "</tr>"
        for date, chamber, text in rows
    )
    nav = (
        '<nav aria-label="Pagination"><a href="?page=2">Next</a></nav>'
        if has_next
        else '<nav aria-label="Pagination"></nav>'
    )
    return f"<html><body><table>{body}</table>{nav}</body></html>"


def scrape(identifier):
    rows = SITE[identifier]["rows"]
    pages = [rows[i : i + 20] for i in range(0, len(rows), 20)]
    requested = []

    def get(url, **kwargs):
        requested.append(url)
        n = int(url.rsplit("page=", 1)[1])
        return types.SimpleNamespace(
            text=history_page(pages[n - 1], has_next=n < len(pages))
        )

    scraper = KSBillScraper.__new__(KSBillScraper)
    scraper.get = get
    scraper.logger = types.SimpleNamespace(warning=lambda *a, **k: None)
    bill = Bill(identifier, "2025-2026", "A bill", chamber=SITE[identifier]["origin"])
    scraper._parse_actions(f"/bills/{identifier}/", bill)
    return bill.actions, requested


def pair(actions, first, second):
    texts = [a["description"] for a in actions]
    return texts.index(first) < texts.index(second)


@pytest.mark.parametrize("identifier", sorted(SITE))
def test_stored_order_is_the_site_order_reversed_and_dates_never_go_down(identifier):
    actions, _ = scrape(identifier)

    site = SITE[identifier]["rows"]
    assert [(a["date"], a["description"]) for a in actions] == [
        (d, t) for d, _, t in reversed(site)
    ]
    dates = [a["date"] for a in actions]
    assert dates == sorted(dates)


@pytest.mark.parametrize("identifier", sorted(SITE))
def test_every_page_is_read_once_and_no_action_is_lost_or_added(identifier):
    actions, requested = scrape(identifier)

    assert len(actions) == len(SITE[identifier]["rows"])
    pages = math.ceil(len(SITE[identifier]["rows"]) / 20)
    assert [u.rsplit("page=", 1)[1] for u in requested] == [
        str(n) for n in range(1, pages + 1)
    ]


def test_a_bill_with_more_than_one_page_is_read_across_its_pages():
    actions, requested = scrape("HB2043")  # 32 actions: two pages

    assert len(requested) == 2
    site = SITE["HB2043"]["rows"]
    # the oldest action sits on the second page, the newest on the first
    assert actions[0]["description"] == site[-1][2]
    assert actions[-1]["description"] == site[0][2]


def test_same_day_actions_read_in_the_order_they_happened():
    # SB 1, 13 Jan 2025: prefiled, then introduced. 24 Mar 2025 (House): received and introduced, then referred.
    sb1, _ = scrape("SB1")

    assert pair(
        sb1,
        "Prefiled for Introduction on Friday, January 3, 2025",
        "Introduced",
    )
    assert pair(
        sb1,
        "Received and Introduced",
        "Referred to House Committee on Federal and State Affairs",
    )


def test_the_last_action_is_the_bills_latest():
    sb1, _ = scrape("SB1")

    assert sb1[-1]["description"] == "Died on House Calendar"
    assert sb1[-1]["date"] == max(a["date"] for a in sb1)


def test_the_classification_of_each_action_is_unchanged():
    actions, _ = scrape("SB4")

    by_text = {a["description"]: a["classification"] for a in actions}
    assert by_text[
        "Vetoed by Governor; Returned to Senate on Monday, March 24, 2025"
    ] == ["executive-veto"]
    assert by_text["Introduced"] == ["introduction"]


# Same-day sequences judged by hand against how a Kansas bill moves (not derived by reversing the rows): on one
# day a Committee of the Whole report is adopted, the bill is passed there, advanced to Emergency Final Action and
# passed; a conference report is made available and then adopted; a bill is enrolled and presented, then approved.
JUDGED_SAME_DAY = [
    (
        "SB4",
        "2025-02-27",
        [
            "Committee of the Whole - Committee Report be adopted",
            "Committee of the Whole - Be passed as amended",
            "Motion to advance to Emergency Final Action adopted",
            "Emergency Final Action - Passed as amended; Yea 80, Nay 39, Absent 6",
        ],
    ),
    (
        "SB9",
        "2025-03-26",
        [
            "Conference committee report now available",
            "Conference Committee Report was adopted; Yea 98, Nay 24, Absent 3",
        ],
    ),
    (
        "SB9",
        "2025-04-10",
        [
            "Enrolled and presented to Governor on Monday, March 31, 2025",
            "Approved by Governor on Monday, April 7, 2025",
        ],
    ),
]


@pytest.mark.parametrize("identifier,date,expected", JUDGED_SAME_DAY)
def test_judged_same_day_sequences_read_in_the_order_they_happened(
    identifier, date, expected
):
    actions, _ = scrape(identifier)

    texts = [a["description"] for a in actions if a["date"] == date]
    positions = [texts.index(t) for t in expected]
    assert positions == sorted(positions)
