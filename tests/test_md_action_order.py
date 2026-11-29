"""OPEN-1014: Maryland stores each bill's actions oldest first by date.

The bill page lists a hearing notice dated before the first reading it follows ("Hearing 1/28 at 11:00 a.m." dated
2026-01-13 under "First Reading" of 2026-01-14), so 69 of 2,677 stored Maryland bills step backwards (2 run in
descending order, 67 are mixed). The bill keeps the actions oldest first, and a day keeps the page's order (stable
sort), as Iowa (OPEN-894), Maine (OPEN-839), Hawaii (OPEN-823) and Wyoming (OPEN-780) do.

The rows are the actions stored for three real bills, read from the Mac replica 2026-11-29, in the order stored (which
is the page's order; SB 10 is cut to 13 of its 15 actions): SB 10 of 2026 (a bill that went through both chambers and was signed), SB 206 of 2026 (the plain
case) and SB 2100 of the 2026 special session (two actions, in descending order). They are rebuilt into the page's
history table (chamber, date, text). The saved HTML page itself is not in the repo.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import lxml.html  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

from md.bills import MDBillScraper  # noqa: E402

SIDE = {"upper": "Senate", "lower": "House", "executive": "Post Passage"}

# (chamber, date, text) as stored, in stored order
SB10 = [
    ("upper", "2025-10-17", "Pre-filed"),
    ("upper", "2026-01-14", "First Reading Judicial Proceedings"),
    ("upper", "2026-01-13", "Hearing 1/28 at 11:00 a.m."),
    ("upper", "2026-03-20", "Favorable with Amendments Report by Judicial Proceedings"),
    ("upper", "2026-03-20", "Second Reading Passed with Amendments"),
    ("upper", "2026-03-23", "Third Reading Passed"),
    ("lower", "2026-03-24", "Referred Environment and Transportation"),
    ("lower", "2026-03-25", "Hearing 3/31 at 1:00 p.m."),
    ("lower", "2026-03-31", "Hearing 4/01 at 1:00 p.m."),
    ("lower", "2026-04-09", "Favorable Report by Environment and Transportation"),
    ("lower", "2026-04-13", "Third Reading Passed"),
    ("upper", "2026-04-13", "Returned Passed"),
    ("executive", "2026-05-12", "Approved by the Governor - Chapter 534"),
]
SB206 = [
    ("upper", "2025-09-30", "Pre-filed"),
    ("upper", "2026-01-14", "First Reading Judicial Proceedings"),
    ("upper", "2026-01-13", "Hearing 1/28 at 11:00 a.m."),
]
SB2100 = [
    ("upper", "2026-08-03", "First Reading Education, Energy, and the Environment"),
    ("upper", "2026-08-02", "Hearing 8/03 at 12:00 p.m."),
]


def history_table(rows, with_version_link=False):
    """The page's detailsHistory table: chamber, date, (empty), text; a version row has only a link."""
    trs = []
    for chamber, date, text in rows:
        y, m, d = date.split("-")
        trs.append(
            f"<tr><td>{SIDE[chamber]}</td><td>{m}/{d}/{y}</td><td></td><td>{text}</td></tr>"
        )
    if with_version_link:
        trs.insert(
            1,
            '<tr><td></td><td></td><td></td><td><a href="https://mgaleg.maryland.gov/2026RS/bills/sb/sb0010f.pdf">'
            "Text - First Reader</a></td></tr>",
        )
    return lxml.html.fromstring(
        '<html><body><table id="detailsHistory"><tbody>'
        + "".join(trs)
        + "</tbody></table></body></html>"
    )


def dates(rows, **kw):
    bill = Bill("SB 10", "2026RS", "A bill", chamber="upper")
    MDBillScraper.scrape_bill_actions(None, bill, history_table(rows, **kw))
    return [(a["date"], a["description"]) for a in bill.actions]


def test_the_saved_bills_step_backwards_as_the_page_lists_them():
    # what the ticket measured: each sequence has an action dated before the one before it
    for rows in (SB10, SB206, SB2100):
        days = [d for _, d, _ in rows]
        assert any(b < a for a, b in zip(days, days[1:]))


def test_a_hearing_notice_dated_before_the_first_reading_is_stored_before_it():
    assert dates(SB206) == [
        ("2025-09-30", "Pre-filed"),
        ("2026-01-13", "Hearing 1/28 at 11:00 a.m."),
        ("2026-01-14", "First Reading Judicial Proceedings"),
    ]


def test_a_bill_listed_in_descending_order_is_stored_oldest_first():
    assert dates(SB2100) == [
        ("2026-08-02", "Hearing 8/03 at 12:00 p.m."),
        ("2026-08-03", "First Reading Education, Energy, and the Environment"),
    ]


def test_a_whole_bill_is_oldest_first_and_a_day_keeps_the_pages_order():
    out = dates(SB10)

    days = [d for d, _ in out]
    assert days == sorted(days)
    assert len(out) == len(SB10)  # nothing dropped or added
    # 2026-03-20 and 2026-04-13 each have two actions, in the order the page listed them
    assert [t for d, t in out if d == "2026-03-20"] == [
        "Favorable with Amendments Report by Judicial Proceedings",
        "Second Reading Passed with Amendments",
    ]
    assert [t for d, t in out if d == "2026-04-13"] == [
        "Third Reading Passed",
        "Returned Passed",
    ]


def test_each_action_keeps_its_own_chamber_and_label_after_the_sort():
    bill = Bill("SB 206", "2026RS", "A bill", chamber="upper")
    MDBillScraper.scrape_bill_actions(None, bill, history_table(SB10))

    by_text = {a["description"]: a for a in bill.actions}
    assert by_text["Pre-filed"]["classification"] == ["introduction"]
    assert by_text["Referred Environment and Transportation"]["classification"] == [
        "referral-committee"
    ]
    assert by_text["Approved by the Governor - Chapter 534"]["classification"] == [
        "executive-signature"
    ]
    assert by_text["Hearing 3/31 at 1:00 p.m."]["classification"] == []


def test_a_bill_already_in_date_order_is_unchanged():
    ordered = sorted(
        SB10, key=lambda r: r[1]
    )  # stable: the same day keeps SB10's order
    assert [d for d, _ in dates(ordered)] == [d for d, _ in dates(SB10)]
    assert dates(ordered) == dates(SB10)


def test_a_version_link_row_adds_no_action_and_does_not_disturb_the_order():
    assert dates(SB10, with_version_link=True) == dates(SB10)
