"""OPEN-1434: Connecticut's votes keep the roll-call PDF's header wording in extras.

The page text below is written by us in the shape the scraper's regexes read (counts, a
"Necessary for" line, a "Taken on" line, one voter per line); none was fetched from CT, so the
real header layout is unverified. No test makes a live call.
"""
import datetime
import os
import sys
import types
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ct import votes as ct_votes  # noqa: E402
from ct.votes import CTVoteScraper, roll_call_header_text  # noqa: E402

URL = "https://www.cga.ct.gov/2026/vote/s/pdf/2026SV-00012-R00HB05001-SV.PDF"

PAGE = """STATE OF CONNECTICUT
2026 SESSION
SENATE ROLL CALL VOTE
HB 5001 AN ACT CONCERNING EXAMPLE MATTERS
Amendment Schedule A
Taken on 2/ 4
Those voting Yea   20
Those voting Nay   15
Those absent and not voting   1
Necessary for Adoption   19
Y 1 Alpha, A.
N 2 Bravo, B.
A 3 Charlie, C.
"""


class FakeDoc:
    def __init__(self, text):
        self.page = types.SimpleNamespace(get_text=lambda: text)

    def __getitem__(self, i):
        return self.page


def run(text=PAGE, url=URL):
    scraper = CTVoteScraper.__new__(CTVoteScraper)
    scraper.get = lambda u: types.SimpleNamespace(content=b"%PDF")
    scraper.error = mock.Mock()
    with mock.patch.object(ct_votes.fitz, "open", return_value=FakeDoc(text)):
        return list(scraper.parse_vote(url, "2026", "upper")), scraper


def test_header_text_and_necessary_for_are_kept():
    (vote,), _ = run()
    header = vote.extras["ct_roll_call_header"]
    assert "HB 5001 AN ACT CONCERNING EXAMPLE MATTERS" in header
    assert "Amendment Schedule A" in header
    assert "Alpha" not in header  # voter lines are not part of the header
    assert vote.extras["ct_necessary_for"] == "Adoption"
    assert vote.extras["ct_necessary_count"] == 19
    assert vote.extras["ct_taken_on"] == "2/ 4"


def test_existing_fields_unchanged():
    (vote,), _ = run()
    d = vote.as_dict()
    assert d["motion_classification"] == ["passage"]
    # OPEN-1598: the text now carries the bill and the necessary-for word; a Senate bill vote with no label is passage
    assert d["motion_text"] == "Senate Roll Call Vote 12 on HB5001: (Necessary for Adoption)"
    assert d["result"] == "pass"
    assert d["start_date"] == datetime.date(2026, 2, 4)
    assert vote.dedupe_key == URL
    assert d["bill_identifier"] == "HB5001"
    counts = {c["option"]: c["value"] for c in d["counts"]}
    assert counts == {"yes": 20, "no": 15, "absent": 1}
    by_option = {}
    for v in d["votes"]:
        by_option.setdefault(v["option"], []).append(v["voter_name"])
    assert by_option == {
        "yes": ["Alpha, A."],
        "no": ["Bravo, B."],
        "absent": ["Charlie, C."],
    }


def test_header_is_capped_and_no_voter_line_is_not_an_error():
    long_header = "WORD " * 1000
    assert len(roll_call_header_text(long_header, None)) == ct_votes.HEADER_TEXT_LIMIT
    assert roll_call_header_text("a  b\n\n c\n", None) == "a b\nc"
    assert roll_call_header_text("head\nY 1 Name", 5) == "head"


def test_necessary_for_is_capped_and_the_keys_are_always_set():
    text = PAGE.replace("Necessary for Adoption", "Necessary for " + "Word " * 100)
    (vote,), _ = run(text)
    assert len(vote.extras["ct_necessary_for"]) <= ct_votes.NECESSARY_FOR_LIMIT
    assert set(vote.extras) == {
        "ct_roll_call_header",
        "ct_necessary_for",
        "ct_necessary_count",
        "ct_taken_on",
        "senate-rollcall-num",  # OPEN-1598
    }
