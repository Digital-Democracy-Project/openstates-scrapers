"""OPEN-1753: a Massachusetts bill whose history did not load whole is not saved, and no vote is deleted for it.

The 2026-12-18 whole-state collection left five Senate papers (S 4, S 3072, S 2962, S 2924, S 3041: the Senate Ways
and Means redrafts of H 5501, H 5316, H 4769, H 4683 and H 5280) with no actions and no votes, and 80 more bills
with no actions. The site answers an overloaded history request with a page that parses and holds no rows; the
scraper took it for a bill with nothing done to it and saved the bill without actions, and the paper group (OPEN-568)
counted that paper as read whole, so the real bill was given only its own votes and the import removed the votes the
papers had been moved onto it (openstates-core vote_events.py: every stored vote of a bill given any vote that the run
does not give again).

The histories are the real stored ones (194th session; tests/fixtures/ma_open1753/histories.json: the five papers,
their real bills, a plain Senate bill and a plain House bill); the bill pages are built from them the way the site
serves a page (the history's first page is on the bill page too).
"""
import json
import logging
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

version_ordering = pytest.importorskip("openstates.utils.version_ordering")
if not hasattr(version_ordering, "non_bill_kind"):
    pytest.skip(
        "needs openstates-core at or after OPEN-517 (dab94675)", allow_module_level=True
    )

from ma import Massachusetts  # noqa: E402
from ma.bills import MABillScraper  # noqa: E402

SESSION = "194th"
URL = "https://malegislature.gov/Bills/194/{}"
with open(
    os.path.join(
        os.path.dirname(__file__), "fixtures", "ma_open1753", "histories.json"
    ),
    encoding="utf-8",
) as f:
    HISTORIES = json.load(f)

# paper -> its real bill, and how many roll calls its history cites (counted from the stored histories)
PAPERS = {
    "S4": ("H5501", 24),
    "S3072": ("H5316", 4),
    "S2962": ("H4769", 2),
    "S2924": ("H4683", 1),
    "S3041": ("H5280", 1),
}


def rows_html(rows):
    return "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td></tr>".format(*row) for row in rows
    )


def history_html(number):
    return "<table><tbody>{}</tbody></table>".format(
        rows_html(HISTORIES[number]["rows"])
    )


def bill_page(number):
    """The bill's page: a paper has only its h1 ("Amendment S.4"), a bill the "Bill H.5501" h1 and its title."""
    rows = rows_html(HISTORIES[number]["rows"])
    if number in PAPERS:
        head = '<div class="followable"><h1>{}</h1></div>'.format(
            HISTORIES[number]["title"]
        )
    else:
        head = (
            '<div class="followable"><h1>Bill {}.{}</h1></div>'
            '<div id="contentContainer"><div><div><h2>{}</h2></div></div></div>'.format(
                number[0], number[1:], HISTORIES[number]["title"]
            )
        )
    return "<html><body>{}<table><tbody>{}</tbody></table></body></html>".format(
        head, rows
    )


class Answer:
    def __init__(self, text):
        self.text = text


# what the site can answer a history request with, instead of the history
ANSWERS = {
    "empty table": "<table><tbody></tbody></table>",
    "page with no table": "<html><body><h1>Service Unavailable</h1></body></html>",
    "empty body": "",
    "no answer": None,
}


def make(bad=None, bills=None, answers=None):
    """A scraper over the real histories. `bad` maps a bill to what its history request answers on the run's pass
    over it (a paper's first request is the OPEN-509 pre-pass, which reads fine, as it did on 12-18); `bills`
    the numbers on the Documents list (default: the five papers, their real bills, S2960 and H4123)."""
    bad = bad or {}
    numbers = bills or list(PAPERS) + [p for p, _ in PAPERS.values()] + [
        "S2960",
        "H4123",
    ]
    s = MABillScraper(Massachusetts(), "/tmp/")
    # a paper has no docket number, a real bill has one (OPEN-509)
    s.bill_list = [
        {"BillNumber": n, "DocketNumber": None if n in PAPERS else "HD" + n[1:]}
        for n in numbers
    ]
    s.scrape_bill_list = lambda session, start=None: None
    s.fetch_bill_page = lambda url: bill_page(url.rsplit("/", 1)[1])
    seen = {}

    def get_as_ajax(url):
        number = url.split("/Bills/194/")[1].split("/")[0]
        seen[number] = seen.get(number, 0) + 1
        pass_over = (
            2 if number in PAPERS else 1
        )  # a paper is read twice, by the pre-pass first
        if number in bad and seen[number] >= pass_over:
            text = (answers or ANSWERS)[bad[number]]
            return None if text is None else Answer(text)
        return Answer(history_html(number))

    s.get_as_ajax = get_as_ajax
    s.scrape_senate_vote = lambda vote, url: False  # the voters are not under test
    s.scrape_house_voters = lambda vote, pdf, session, n: None
    s.scrape_cosponsors = mock.Mock()
    s.add_similar_bills = mock.Mock()
    return s


def run(s, **kwargs):
    out = list(s.scrape(session=SESSION, **kwargs))
    bills = [o.identifier for o in out if o._type == "bill"]
    votes = [o for o in out if o._type == "vote_event"]
    return bills, votes


def deleted_by_import(stored, votes):
    """openstates-core's delete rule (importers/vote_events.py): a stored vote is deleted when the run gives any vote
    for the bill it is stored on and does not give that vote again (matched by dedupe key; a vote given again is
    stored on the bill it is given for)."""
    bills = {v.bill_identifier.replace(" ", "") for v in votes}
    brought = {v.dedupe_key for v in votes}
    return {key for key, bill in stored.items() if bill in bills and key not in brought}


@pytest.fixture(scope="module")
def stored():
    """What the database holds after a healthy run: every roll call, on the bill it belongs to."""
    _, votes = run(make())
    return {v.dedupe_key: v.bill_identifier.replace(" ", "") for v in votes}


def on(votes, number):
    return [
        v
        for v in votes
        if v.bill_identifier.replace(" ", "") == number.replace(" ", "")
    ]


# --- the real shapes, healthy ---


def test_a_healthy_run_gives_each_real_bill_its_papers_roll_calls(stored):
    bills, votes = run(make())
    for paper, (parent, n) in PAPERS.items():
        assert paper in bills and parent in bills
        moved = [v for v in on(votes, parent) if v.extras.get("ddp_amendment_paper")]
        assert len(moved) == n, paper
        assert {v.extras["ddp_amendment_paper"] for v in moved} == {paper}
    assert sum(n for _, n in PAPERS.values()) == 32  # the 32 events lost on 12-18
    assert sorted(bills) == sorted(set(bills))
    assert sorted(bills) == sorted(
        list(PAPERS) + [p for p, _ in PAPERS.values()] + ["S2960", "H4123"]
    )
    assert deleted_by_import(stored, votes) == set()


# --- the history did not load whole: the paper is held and nothing is deleted ---


@pytest.mark.parametrize("paper", sorted(PAPERS))
@pytest.mark.parametrize("answer", sorted(ANSWERS))
def test_a_paper_whose_history_did_not_load_is_held_and_its_roll_calls_are_not_deleted(
    paper, answer, stored
):
    parent, _ = PAPERS[paper]
    s = make(bad={paper: answer})
    bills, votes = run(s)
    assert paper not in bills  # not saved: its 273-style stored actions stay
    assert paper in [b.replace(" ", "") for b in s.held_bills]
    # the group's votes are held back (OPEN-568), so the real bill is given none of them and nothing is deleted
    assert not [v for v in votes if v.extras.get("ddp_amendment_paper") == paper]
    assert deleted_by_import(stored, votes) == set()
    # the other four papers are unaffected
    for other, (other_parent, n) in PAPERS.items():
        if other != paper:
            assert other in bills
            assert len(on(votes, other_parent)) >= n


def test_the_five_papers_failing_together_as_on_12_18_delete_nothing(stored):
    s = make(bad={paper: "empty table" for paper in PAPERS})
    bills, votes = run(s)
    assert not set(PAPERS) & set(bills)
    assert len(s.held_bills) == 5
    assert deleted_by_import(stored, votes) == set()


def test_the_real_bill_still_gives_its_own_roll_call_only_with_its_group_whole(stored):
    # H5501's own "Passed to be engrossed" roll calls ride with the group: held with it, never sent alone
    s = make(bad={"S4": "empty table"})
    _, votes = run(s)
    assert not on(votes, "H 5501")
    assert deleted_by_import(stored, votes) == set()


def test_a_real_bills_failed_history_also_holds_the_group_and_the_bill(stored):
    s = make(bad={"H5501": "empty table"})
    bills, votes = run(s)
    assert "H5501" not in bills
    assert not on(votes, "H 5501")
    assert deleted_by_import(stored, votes) == set()


# --- a plain bill ---


@pytest.mark.parametrize("answer", sorted(ANSWERS))
def test_a_plain_bill_whose_history_did_not_load_is_not_saved_without_actions(answer):
    s = make(bad={"S2960": answer})
    bills, votes = run(s)
    assert "S2960" not in bills
    assert "S2960" in [b.replace(" ", "") for b in s.held_bills]
    assert "H4123" in bills  # the next bill is read as before


def test_a_plain_bill_with_a_whole_history_is_saved_with_its_actions():
    bills, _ = run(make())
    assert "S2960" in bills


def test_a_bill_page_that_lists_actions_but_whose_history_came_back_empty_is_held(
    caplog,
):
    caplog.set_level(logging.WARNING)
    s = make(bad={"S2960": "empty table"})
    run(s)
    assert "S 2960 is not saved this run" in caplog.text
    assert "0 actions read, the bill page lists 8" in caplog.text


def old_bill_scraper(filed):
    """H4123 with nothing in its history and nothing on its page, filed `filed` according to the Documents list."""
    HISTORIES["H9999"] = {"title": HISTORIES["H4123"]["title"], "rows": []}
    s = make(bills=["H9999"])
    s.bill_list = [{"BillNumber": "H9999", "DocketNumber": "HD1"}]
    s.fetch_bill_page = lambda url: bill_page("H9999")
    s.get_as_ajax = lambda url: Answer(history_html("H9999"))
    s.filed_on["H 9999"] = filed
    return s


def test_an_old_numbered_bill_with_an_empty_history_is_held(caplog):
    s = old_bill_scraper("2025-01-15")
    bills, _ = run(s)
    assert bills == []
    assert s.held_bills == ["H 9999"]


def test_a_new_filing_with_an_empty_history_is_saved():
    s = old_bill_scraper(__import__("datetime").datetime.utcnow().strftime("%Y-%m-%d"))
    bills, _ = run(s)
    assert bills == ["H9999"]
    assert s.held_bills == []


def test_a_bill_with_no_filing_date_and_an_empty_history_is_saved():
    s = old_bill_scraper("")
    del s.filed_on["H 9999"]
    bills, _ = run(s)
    assert bills == ["H9999"]


def test_an_old_docket_with_an_empty_history_is_saved():
    # a docket (HD/SD) is not numbered yet and can have no history for months
    HISTORIES["HD99"] = {"title": "An Act", "rows": []}
    s = make(bills=["HD99"])
    s.bill_list = [{"BillNumber": None, "DocketNumber": "HD99"}]
    s.fetch_bill_page = lambda url: bill_page("HD99")
    s.get_as_ajax = lambda url: Answer(history_html("HD99"))
    s.filed_on["HD 99"] = "2025-01-15"
    bills, _ = run(s)
    assert bills == ["HD99"]


# --- the group cannot deliver: the paper's roll calls stay where they are, the reason is named ---


def test_a_paper_whose_real_bill_is_not_in_the_list_keeps_its_roll_calls_and_says_so(
    caplog, stored
):
    caplog.set_level(logging.WARNING)
    s = make(bills=["S4", "H5501"])
    s.bill_list = [b for b in s.bill_list if b["BillNumber"] == "S4"]
    bills, votes = run(s)
    assert "S4" in bills
    assert len(on(votes, "S4")) == 24  # on the paper, as before OPEN-568
    assert "S 4 belongs to H 5501, which is not in this run's list" in caplog.text


def test_the_end_of_run_line_counts_the_held_bills(caplog):
    caplog.set_level(logging.INFO)
    run(make(bad={"S4": "empty table", "S2960": "no answer"}))
    line = [r.message for r in caplog.records if "OPEN-1601:" in r.message][-1]
    assert "OPEN-1753: 2 bills held, history not read whole: " in line
    assert "S 4" in line and "S 2960" in line


# --- bill_no takes a list ---


def test_a_bill_no_list_reads_those_bills_and_their_groups_and_no_others():
    bills, votes = run(make(), bill_no="S4,S3072")
    assert sorted(bills) == ["H5316", "H5501", "S3072", "S4"]
    assert len(votes) >= 28


def test_a_single_bill_no_is_as_before():
    bills, _ = run(make(), bill_no="S2960")
    assert bills == ["S2960"]


def test_a_bill_no_list_naming_no_bill_of_the_list_reads_the_whole_chamber_as_before():
    bills, _ = run(make(), bill_no="X1,X2", chamber="lower")
    assert "H4123" in bills and "S2960" not in bills


@pytest.mark.parametrize("answer", ["page with no table", "empty body", "no answer"])
def test_an_answer_that_is_not_a_history_holds_a_bill_even_when_its_page_lists_nothing(
    answer,
):
    # nothing on the bill page and not filed long ago: only the answer itself can say the history did not load
    s = old_bill_scraper("")
    s.get_as_ajax = lambda url: (
        None if ANSWERS[answer] is None else Answer(ANSWERS[answer])
    )
    bills, _ = run(s)
    assert bills == []
    assert s.held_bills == ["H 9999"]


def test_a_history_page_with_its_summary_line_and_no_table_is_an_empty_history_not_an_error():
    # the site's own "Displaying ..." line marks a real history page; only an answer with neither it nor a table is not one
    s = old_bill_scraper("")
    s.get_as_ajax = lambda url: Answer(
        '<div class="searchResultSummary">Displaying 0 actions for Bill H.9999</div>'
    )
    bills, _ = run(s)
    assert bills == ["H9999"]


# --- S 4 as the site serves it: 137 actions over 6 pages of 25 ---

PAGINATOR = '<ul class="pagination pagination-sm"><li><a onclick="return reloadAjaxContent(6);">6</a></li></ul>'


def paged_s4(bad_page=None, answer=None):
    """S 4's history split in six pages as the site does (the paginator is on page 1); page `bad_page` answers `answer`."""
    s = make()
    rows = HISTORIES["S4"]["rows"]
    chunks = [rows[i : i + 25] for i in range(0, len(rows), 25)]
    assert len(chunks) == 6
    plain = s.get_as_ajax

    def get_as_ajax(url):
        number = url.split("/Bills/194/")[1].split("/")[0]
        if number != "S4":
            return plain(url)
        n = int(url.rsplit("=", 1)[1])
        if n == bad_page and s.pre_pass_done:
            text = ANSWERS[answer]
            return None if text is None else Answer(text)
        body = "<table><tbody>{}</tbody></table>".format(rows_html(chunks[n - 1]))
        return Answer(body + (PAGINATOR if n == 1 else ""))

    s.get_as_ajax = get_as_ajax
    s.pre_pass_done = False
    pre = s.scrape_amendment_papers
    s.scrape_amendment_papers = lambda session: (
        pre(session),
        setattr(s, "pre_pass_done", True),
    )[0]
    return s


def test_s4_over_six_pages_delivers_its_24_roll_calls_to_h5501(stored):
    bills, votes = run(paged_s4())
    assert "S4" in bills
    assert (
        len([v for v in on(votes, "H5501") if v.extras.get("ddp_amendment_paper")])
        == 24
    )
    assert deleted_by_import(stored, votes) == set()


@pytest.mark.parametrize("page", [1, 2, 4, 6])
@pytest.mark.parametrize("answer", sorted(ANSWERS))
def test_s4_with_any_one_of_its_six_pages_not_loading_is_held_whole(
    page, answer, stored
):
    s = paged_s4(page, answer)
    bills, votes = run(s)
    if answer == "empty table" and page > 1:
        pytest.skip(
            "a middle page that parses with no rows is not detectable page-side"
        )
    assert "S4" not in bills
    assert "S 4" in s.held_bills
    assert deleted_by_import(stored, votes) == set()


def test_s4_whose_middle_page_parses_with_no_rows_is_held_by_the_total_the_site_states(
    stored,
):
    # page 1 says "Displaying 1 to 25 of 137 actions": five pages of rows and one empty table read 112, not 137
    s = paged_s4(4, "empty table")
    first = s.get_as_ajax

    def with_total(url):
        answer = first(url)
        if answer and url.endswith("pageNumber=1") and "S4" in url:
            answer.text = (
                '<div class="searchResultSummary">Displaying 1 to 25 of 137 actions for Bill S.4</div>'
                + answer.text
            )
        return answer

    s.get_as_ajax = with_total
    # the bill page lists only the first page of the history, so only the stated total can show the gap
    page = bill_page("S4")
    first_page = rows_html(HISTORIES["S4"]["rows"][:25])
    s.fetch_bill_page = lambda url: (
        page.replace(rows_html(HISTORIES["S4"]["rows"]), first_page)
        if url.endswith("/S4")
        else bill_page(url.rsplit("/", 1)[1])
    )
    bills, votes = run(s)
    assert "S4" not in bills and "S 4" in s.held_bills
    assert deleted_by_import(stored, votes) == set()


def test_a_page_with_an_unrelated_table_but_no_history_marker_is_still_read_as_a_history():
    # documented limit: any table counts as a history page; the bill-page and total checks are what catch an empty one
    s = old_bill_scraper("")
    s.get_as_ajax = lambda url: Answer("<table><tbody></tbody></table>")
    bills, _ = run(s)
    assert bills == ["H9999"]
