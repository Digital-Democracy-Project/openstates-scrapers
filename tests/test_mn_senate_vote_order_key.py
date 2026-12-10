"""OPEN-1518: Minnesota Senate vote events carry an order key and a roll call listed twice is stored once.

The broker breaks a tie between two same-day passage votes of one chamber with the number in an extras key that ends
"rollcall-num" (OPEN-685), and keeps both when a vote has none. Minnesota's votes had none, so 12 Senate bills (HF 4063,
SF 1714, HF 2432 ...) counted two passage votes (414 votes instead of 402 on 261 bills).

The Senate action rows of HF 4063 are the real revisor.mn.gov page (tests/fixtures/mn_open1367/HF4063.html, saved
2026-12-07): "Third reading Passed, vote: 63-3" then, after a reconsideration, "Bill repassed, vote: 64-3", both on
2026-05-06. The journal PDFs are generated here with the voter wording the scraper parses; no test makes a live call.
"""
import os
import sys
from unittest import mock

import fitz
import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from mn.bills import MNBillScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "mn_open1367")
KEY = "senate-rollcall-num"


def _pdf(*roll_calls):
    """A journal PDF page: for each (yeas, nays, yes_names, no_names) the text the scraper reads."""
    lines = []
    for yeas, nays, yes_names, no_names in roll_calls:
        lines += [
            f"The question was taken on the passage of the bill. yeas {yeas} and nays {nays}"
        ]
        lines += ["Those who voted in the affirmative were:"] + yes_names
        lines += ["Those who voted in the negative were:"] + no_names
        lines += ["The motion prevailed and the bill was passed by the Senate"]
    doc = fitz.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((20, 10 + 4 * i), line, fontsize=3)
    return doc.tobytes()


def _scraper(pdf_by_number):
    """get(): the gotopage lookup answers a file named after the page number, the PDF is the one registered for it."""
    s = MNBillScraper.__new__(MNBillScraper)
    s.logger = mock.Mock()
    s.warning = mock.Mock()

    def get(url):
        if "gotopage" in url:
            number = url.split("page=")[1].split("&")[0]
            return mock.Mock(
                json=lambda: {
                    "internal_page": 1,
                    "filename": f"j{number}",
                    "fileBiennium": "94",
                }
            )
        number = url.rsplit("/j", 1)[1].split(".")[0]
        return mock.Mock(content=pdf_by_number[number])

    s.get = get
    return s


def _row(date, text, number=None, vote=None):
    link = (
        f'<a href="https://www.senate.mn/journals/gotopage?session=ls94&number={number}">pg</a>'
        if number
        else ""
    )
    tally = f"vote: {vote}" if vote else ""
    return f"<tr><td>{date}</td><td><div><div>{text}</div><div class='action_item'>{link} {tally}</div></div></td></tr>"


def _table(rows):
    return lxml.html.fromstring(f"<table>{''.join(rows)}</table>")


def _bill(name="HF 4063"):
    b = Bill(name, "2025-2026", "t", chamber="lower")
    b.add_source("https://www.revisor.mn.gov/bills/bill.php?f=" + name.replace(" ", ""))
    return b


def _order(votes):
    return [v.extras.get(KEY) for v in votes]


def _senate_table_of_hf4063():
    with open(os.path.join(FIX, "HF4063.html"), encoding="utf-8") as f:
        doc = lxml.html.fromstring(f.read())
    return doc.cssselect(".senate table.actions")[0]


def test_hf4063_real_rows_reconsidered_then_repassed_get_increasing_keys():
    yes63 = [f"Senator{i}" for i in range(63)]
    yes64 = yes63 + ["Senator63"]
    names = ["Nay1", "Nay2", "Nay3"]
    pdf = _pdf((63, 3, yes63, names), (64, 3, yes64, names))
    # the real rows link page 9970 (the vote) and 9972 (the repassage's same-day link)
    s = _scraper({"9970": pdf, "9972": pdf})
    _, votes = s.process_actions_table(_bill(), _senate_table_of_hf4063(), "upper")
    tallies = [{c["option"]: c["value"] for c in v.as_dict()["counts"]} for v in votes]
    assert tallies == [{"yes": 63, "no": 3}, {"yes": 64, "no": 3}]
    keys = _order(votes)
    assert all(isinstance(k, int) for k in keys)
    assert keys[0] < keys[1]
    # the broker keeps the highest key among same-day votes: the repassage, 64-3
    assert max(zip(keys, tallies))[1] == {"yes": 64, "no": 3}


def test_key_is_the_position_in_the_action_list():
    rows = [
        _row("03/23/2026", "Introduction and first reading"),
        _row("03/24/2026", "Third reading Passed", vote="41-26"),
        _row("03/24/2026", "Bill repassed", vote="42-25"),
    ]
    s = _scraper({})
    _, votes = s.process_actions_table(_bill("HF 3615"), _table(rows), "upper")
    assert _order(votes) == [2, 3]


def test_counts_only_votes_get_keys_and_are_not_merged():
    rows = [
        _row("03/24/2026", "Third reading Passed", vote="34-33"),
        _row("03/24/2026", "Bill repassed", vote="34-33"),
    ]
    _, votes = _scraper({}).process_actions_table(_bill(), _table(rows), "upper")
    assert _order(votes) == [1, 2]


def test_one_roll_call_listed_twice_is_stored_once():
    # HF 2432 / SF 4612: the same 34-33 roll call on two history lines (journal pages 5780 and 5781)
    yes = [f"Y{i}" for i in range(34)]
    no = [f"N{i}" for i in range(33)]
    pdf = _pdf((34, 33, yes, no))
    s = _scraper({"5780": pdf, "5781": pdf})
    rows = [
        _row("05/18/2025", "CC report adopted and repassed", 5780, "34-33"),
        _row("05/18/2025", "Third Reading Repassed", 5781, "34-33"),
    ]
    _, votes = s.process_actions_table(_bill("HF 2432"), _table(rows), "upper")
    assert len(votes) == 1
    assert votes[0].motion_text == "Third Reading Repassed"
    assert _order(votes) == [2]
    assert len(votes[0].as_dict()["votes"]) == 67


def test_same_tally_with_different_voters_stays_two_votes():
    yes_a = [f"Y{i}" for i in range(34)]
    yes_b = yes_a[:-1] + ["Other"]
    no = [f"N{i}" for i in range(33)]
    s = _scraper({"1": _pdf((34, 33, yes_a, no)), "2": _pdf((34, 33, yes_b, no))})
    rows = [
        _row("05/18/2025", "Third reading Passed", 1, "34-33"),
        _row("05/18/2025", "Bill repassed", 2, "34-33"),
    ]
    _, votes = s.process_actions_table(_bill(), _table(rows), "upper")
    assert len(votes) == 2 and _order(votes) == [1, 2]


def test_same_voters_on_another_day_stay_two_votes():
    yes = [f"Y{i}" for i in range(34)]
    no = [f"N{i}" for i in range(33)]
    pdf = _pdf((34, 33, yes, no))
    s = _scraper({"1": pdf, "2": pdf})
    rows = [
        _row("05/17/2025", "Third reading Passed", 1, "34-33"),
        _row("05/18/2025", "Bill repassed", 2, "34-33"),
    ]
    _, votes = s.process_actions_table(_bill(), _table(rows), "upper")
    assert len(votes) == 2


def test_no_vote_no_key_and_other_fields_unchanged():
    rows = [_row("03/24/2026", "Third reading Passed", vote="34-33")]
    _, votes = _scraper({}).process_actions_table(_bill(), _table(rows), "upper")
    d = votes[0].as_dict()
    assert d["extras"] == {KEY: 1}
    assert d["motion_text"] == "Third reading Passed" and d["result"] == "pass"
    _, none = _scraper({}).process_actions_table(
        _bill(), _table([_row("03/24/2026", "Referred to Rules")]), "upper"
    )
    assert none == []
