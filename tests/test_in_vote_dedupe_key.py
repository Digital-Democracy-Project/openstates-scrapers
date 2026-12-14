"""OPEN-1515: every Indiana vote event carries a dedupe_key built from the API's own roll-call address and its bill.

The four PDFs under tests/fixtures/in_open1087 are real Indiana roll calls (two of them HB 1002 House votes on one day). The
API link of a roll call is "/<year>/rollcalls/<id>"; the ids here are made up for the test, since no real API answer is saved
(no request leaves the test). Without a key the core importer matches a vote on motion text + date + organization.
"""
import importlib
import os
import shutil
import sys
import tempfile
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

in_bills = importlib.import_module("in.bills")

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "in_open1087")
PDFS = [
    "HB1001-107-H.pdf",
    "HB1001-372-H.pdf",
    "HB1002-88-H.pdf",
    "HB1002-99-H.pdf",
]


def _counts(path):
    from openstates.utils import convert_pdf

    lines = convert_pdf(path, "text").decode("utf-8").split("\n")
    yea = nay = None
    for line in lines[:10]:
        if "Yea " in line:
            yea = int(line.split()[-1])
        elif "Nay" in line:
            nay = int(line.split()[-1])
    return {"yea": yea, "nay": nay}


def votes_of(bill_id, rollcalls, session="2026"):
    """rollcalls: [(pdf file name, api link)] read through _process_votes, the PDF served from a copy."""
    scraper = in_bills.INBillScraper.__new__(in_bills.INBillScraper)
    warnings = []
    scraper.warning = warnings.append
    with tempfile.TemporaryDirectory() as d:
        by_url = {}
        metas = []
        for name, link in rollcalls:
            by_url[link] = name
            metas.append(
                {"link": link, "results": _counts(os.path.join(FIXTURES, name))}
            )
        client = types.SimpleNamespace(identify_redirect_url=lambda link: link)

        def urlretrieve(url, headers=None):
            copy = os.path.join(d, "copy.pdf")
            shutil.copy(os.path.join(FIXTURES, by_url[url.split("?")[0]]), copy)
            return copy, types.SimpleNamespace(
                headers={"Content-Type": "application/pdf"}
            )

        scraper.urlretrieve = urlretrieve
        votes = list(scraper._process_votes(metas, bill_id, "lower", session, client))
    return votes, warnings


def test_every_vote_has_a_key_made_of_the_api_address_and_the_bill():
    votes, _ = votes_of(
        "HB 1002",
        [
            ("HB1002-88-H.pdf", "/2026/rollcalls/aaa"),
            ("HB1002-99-H.pdf", "/2026/rollcalls/bbb"),
        ],
    )
    assert [v.dedupe_key for v in votes] == [
        "/2026/rollcalls/aaa#HB 1002#lower",
        "/2026/rollcalls/bbb#HB 1002#lower",
    ]


def test_same_day_same_chamber_votes_get_distinct_keys_and_parses_are_stable():
    rolls = [
        ("HB1002-88-H.pdf", "/2026/rollcalls/aaa"),
        ("HB1002-99-H.pdf", "/2026/rollcalls/bbb"),
    ]
    first, _ = votes_of("HB 1002", rolls)
    again, _ = votes_of("HB 1002", rolls)
    assert first[0].start_date[:10] == first[1].start_date[:10]
    assert first[0].organization == first[1].organization
    assert first[0].dedupe_key != first[1].dedupe_key
    assert [v.dedupe_key for v in first] == [v.dedupe_key for v in again]


def test_no_key_repeats_across_bills_and_sessions_for_the_same_roll_call_address():
    a, _ = votes_of("HB 1001", [("HB1001-107-H.pdf", "/2026/rollcalls/aaa")])
    b, _ = votes_of("HB 1002", [("HB1002-88-H.pdf", "/2026/rollcalls/aaa")])
    c, _ = votes_of("HB 1001", [("HB1001-107-H.pdf", "/2025/rollcalls/aaa")], "2025")
    keys = [a[0].dedupe_key, b[0].dedupe_key, c[0].dedupe_key]
    assert len(set(keys)) == 3


def test_a_roll_call_listed_twice_under_one_bill_is_kept_once():
    votes, warnings = votes_of(
        "HB 1001",
        [
            ("HB1001-107-H.pdf", "/2026/rollcalls/aaa"),
            ("HB1001-107-H.pdf", "/2026/rollcalls/aaa"),
        ],
    )
    assert len(votes) == 1
    assert len(warnings) == 1


def test_motion_text_result_and_labels_are_unchanged():
    (vote,), _ = votes_of("HB 1001", [("HB1001-107-H.pdf", "/2026/rollcalls/aaa")])
    assert vote.motion_text == "HB 1001 - Miller D - 3rd Reading"
    assert vote.result == "pass"
    assert vote.motion_classification == ["passage"]
