"""OPEN-1133: Delaware's bill scraper lists the session first and then fetches and yields one bill identifier at a time.

Before, scrape() fetched every bill (details, actions, amendments, votes: about 88 requests a bill) into one list and
filter_bills() yielded only at the end, so a probe saw 0 objects after 90 minutes and a cut-off run left nothing. filter_bills()
only compares rows of the same bill identifier, so grouping the list rows by identifier first gives the same objects.
"""
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from de.bills import DEBillScraper, FailedBillFetch  # noqa: E402
from openstates.scrape import Bill, VoteEvent  # noqa: E402

SESSION = "153"
MIXED = [
    "HB 1",
    "HB 2",
    "HS 1 for HB 2",
    "HB 3",
    "HS 1 for HB 5 w/ HA 1",
    "HB 4 w/ HA 1",
    "HS 2 for HB 2",
    "SB 7",
    "HB 5",
]


def rows_for(codes):
    return [
        {"LegislationDisplayCode": c, "LegislationId": i}
        for i, c in enumerate(codes, start=1)
    ]


def make_scraper(codes):
    """A scraper whose list is `codes` (display codes, in list order) and whose per-row fetch is a recording stand-in:
    each row gives one vote (on that row's own bill) and then the bill, as scrape_bill() does."""
    scraper = DEBillScraper(jurisdiction=mock.Mock(), datadir="/tmp")
    scraper.scrape_legislators = lambda session: None
    scraper.init_asp = lambda: None
    scraper.fetched = []
    scraper.list_calls = []

    def list_rows(session, per_page, start_page, end_page):
        for row in rows_for(codes):
            scraper.list_calls.append(row["LegislationDisplayCode"])
            yield row

    scraper.list_rows = list_rows

    def scrape_bill(row, session):
        code = row["LegislationDisplayCode"]
        scraper.fetched.append(code)
        bill_id, amendment, substitute = scraper.parse_display_code(code)
        bill = Bill(
            identifier=bill_id,
            legislative_session=session,
            chamber="lower",
            title=f"title of {code}",
        )
        if substitute:
            bill.extras["substitute"] = substitute
        if amendment:
            bill.extras["amendment"] = amendment
        yield VoteEvent(
            chamber="lower",
            start_date="2026-01-02",
            motion_text=f"vote on {code}",
            result="pass",
            classification=["passage"],
            bill=bill,
            legislative_session=session,
        )
        yield bill

    scraper.scrape_bill = scrape_bill
    return scraper


def shape(objects):
    """What the import sees: the kept bills (identifier, substitute, amendment, title) and each vote's bill and motion."""
    bills = sorted(
        (o.identifier, o.extras.get("substitute"), o.extras.get("amendment"), o.title)
        for o in objects
        if isinstance(o, Bill)
    )
    votes = sorted(
        (o.bill_identifier, o.motion_text) for o in objects if isinstance(o, VoteEvent)
    )
    return bills, votes


def whole_list_reference(codes):
    """What the old flow produced: every row fetched, then filter_bills() over all of it."""
    ref = make_scraper(codes)
    items = []
    for row in rows_for(codes):
        items.extend(ref.scrape_bill(row, SESSION))
    return list(ref.filter_bills(items))


def test_the_first_object_comes_after_only_the_first_identifiers_rows_are_fetched():
    scraper = make_scraper(MIXED)
    first = next(scraper.scrape(session=SESSION))

    assert (
        first.bill_identifier if isinstance(first, VoteEvent) else first.identifier
    ) == "HB 1"
    assert scraper.fetched == ["HB 1"]  # not one row of any other bill was fetched yet


def test_a_run_cut_off_after_a_few_objects_has_fetched_only_those_bills():
    scraper = make_scraper(MIXED)
    gen = scraper.scrape(session=SESSION)
    got = [
        next(gen) for _ in range(4)
    ]  # HB 1's vote and bill, then the first objects of HB 2's group

    assert len(got) == 4
    assert {"HB 1", "HB 2"} <= set(scraper.fetched) and "HB 3" not in scraper.fetched


def test_the_objects_are_the_ones_the_whole_list_gave():
    scraper = make_scraper(MIXED)
    streamed = list(scraper.scrape(session=SESSION))

    assert shape(streamed) == shape(whole_list_reference(MIXED))
    kept = {b[0]: b[1] for b in shape(streamed)[0]}
    assert sorted(kept) == ["HB 1", "HB 2", "HB 3", "HB 4", "HB 5", "SB 7"]
    assert (
        kept["HB 2"] == "HS 2" and kept["HB 5"] == "HS 1"
    )  # the highest-numbered substitute is the one kept


def test_a_vote_on_a_replaced_row_is_attached_to_the_kept_bill():
    scraper = make_scraper(["HB 2", "HS 1 for HB 2"])
    objects = list(scraper.scrape(session=SESSION))

    (kept,) = [o for o in objects if isinstance(o, Bill)]
    votes = [o for o in objects if isinstance(o, VoteEvent)]
    assert kept.extras["substitute"] == "HS 1" and len(votes) == 2
    assert all(
        v.bill == kept._id for v in votes
    )  # the vote on the plain HB 2 row follows the substitute


def test_a_bill_seen_both_amended_and_unamended_still_stops_the_scrape():
    scraper = make_scraper(["HB 6", "HB 6 w/ HA 1"])
    with pytest.raises(ValueError, match="both"):
        list(scraper.scrape(session=SESSION))


def test_a_failed_fetch_in_one_group_is_skipped_and_the_others_still_come():
    scraper = make_scraper(["HB 1", "HB 2"])
    real = scraper.scrape_bill

    def flaky(row, session):
        if row["LegislationDisplayCode"] == "HB 1":
            yield FailedBillFetch("HB 1", "fetch_bill_page")
            return
        yield from real(row, session)

    scraper.scrape_bill = flaky
    assert [b[0] for b in shape(list(scraper.scrape(session=SESSION)))[0]] == ["HB 2"]


def test_the_list_is_read_in_full_before_any_bill_is_fetched():
    scraper = make_scraper(MIXED)
    next(scraper.scrape(session=SESSION))
    assert (
        scraper.list_calls == MIXED
    )  # every row listed (one request per 20 bills), none fetched beyond HB 1


@pytest.mark.parametrize(
    "code,expected",
    [
        ("HB 5", ("HB 5", None, None)),
        ("HS 1 for HB 5", ("HB 5", None, "HS 1")),
        ("HB 5 w/ HA 1", ("HB 5", "HA 1", None)),
        ("HS 1 for HB 5 w/ HA 2", ("HB 5", "HA 2", "HS 1")),
        ("HB 5 -HA 1", ("HB 5", "HA 1", None)),
    ],
)
def test_display_codes_are_read_as_scrape_bill_always_read_them(code, expected):
    assert (
        DEBillScraper(jurisdiction=mock.Mock(), datadir="/tmp").parse_display_code(code)
        == expected
    )


def test_an_unknown_display_code_is_refused():
    with pytest.raises(ValueError, match="unknown bill_id format"):
        DEBillScraper(jurisdiction=mock.Mock(), datadir="/tmp").parse_display_code(
            "HB 5 and more"
        )


def test_list_rows_pages_until_an_empty_page_or_the_end_page():
    scraper = DEBillScraper(jurisdiction=mock.Mock(), datadir="/tmp")
    pages = {1: [{"n": 1}, {"n": 2}], 2: [{"n": 3}], 3: [{"n": 4}], 4: []}
    asked = []

    def fake(label, request_method, **kw):
        asked.append(request_method.keywords["page_number"])
        return {"Data": pages[request_method.keywords["page_number"]]}

    scraper.decode_and_retry_request = fake
    assert [r["n"] for r in scraper.list_rows(SESSION, 20, 1, None)] == [
        1,
        2,
        3,
        4,
    ] and asked == [1, 2, 3, 4]
    asked.clear()
    assert [r["n"] for r in scraper.list_rows(SESSION, 20, 2, 3)] == [
        3,
        4,
    ] and asked == [
        2,
        3,
    ]  # start_page and end_page as before


def test_the_bills_come_in_the_order_the_whole_list_gave_them():
    # the old flow kept bills in the order each identifier was FIRST seen in the list (MIXED interleaves identifiers: HB 2's rows
    # are not contiguous); only the votes moved, from "all votes first" to "each bill's votes with it"
    streamed = [
        o.identifier
        for o in make_scraper(MIXED).scrape(session=SESSION)
        if isinstance(o, Bill)
    ]
    old = [o.identifier for o in whole_list_reference(MIXED) if isinstance(o, Bill)]
    assert streamed == old == ["HB 1", "HB 2", "HB 3", "HB 5", "HB 4", "SB 7"]


def test_identifiers_before_a_bad_one_are_already_yielded_when_it_stops_the_scrape():
    # intended: a stream that fails later leaves what it finished (before, nothing was yielded at all; the run still fails)
    scraper = make_scraper(["HB 1", "HB 2", "HB 6", "HB 6 w/ HA 1"])
    got = []
    with pytest.raises(ValueError, match="both"):
        for obj in scraper.scrape(session=SESSION):
            got.append(obj)
    assert [o.identifier for o in got if isinstance(o, Bill)] == ["HB 1", "HB 2"]
