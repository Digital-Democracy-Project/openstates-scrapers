"""OPEN-1665: a Texas second-reading vote ("passed to third reading") is not the bill's passage vote.

The owner counts a chamber's final passage, never its second reading. The sentences below are the real wording of the
89th Legislature, second called session journals as the prod agent read them on 2026-12-13 (notes/ops-handoff a466ffde):
  House, 2025-08-26 (SB 12): "SB 12 was passed to third reading by (Record 79): 85 Yeas, 54 Nays"
  House, 2025-08-28 (SB 8):  "SB 8 - (consideration continued) SB 8 , as amended, was passed to third reading by (Record 124): 86 Yeas, 43 Nays"
  Senate, 2025-09-02:        "The bill was read second time and was passed to third reading by the following vote: Yeas 18, Nays 9"
  and the real final passage sentences: "The bill was read third time and was passed by the following vote: Yeas 26, Nays 1"
  (Senate) and "HB 4 was passed by (Record 30): 88 Yeas, 52 Nays, 0 Present, not voting." (House, 2025-08-20, OPEN-1630).
The tallies are quoted as the prod agent gave them (the journal continues ", 1 Present, not voting" on some); the headings and
the journal pages were not saved: the paragraphs are built from those sentences in the shape the scanners read.
"""
import collections
import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from tx.votes import TXVoteScraper  # noqa: E402

HOUSE_URL = "https://journals.house.texas.gov/HJRNL/892/HTML/89C2DAY08FINAL.HTM"
SENATE_URL = "https://journals.senate.texas.gov/SJRNL/892/HTML/89S2SJ09-02-F.HTM"
HOUSE_OPENING = "The House met at 10 a.m. Tuesday, August 26, 2025"
SENATE_OPENING = "The Senate met at 10 a.m. Tuesday, September 2, 2025"


class _Resp:
    def __init__(self, text):
        self.text = text


def para(text):
    return f'<div class="textpara">{text}</div><br>'


def scrape(chamber, *paragraphs):
    opening = HOUSE_OPENING if chamber == "lower" else SENATE_OPENING
    url = HOUSE_URL if chamber == "lower" else SENATE_URL
    html = (
        "<html><body>"
        + "".join(para(p) for p in (opening,) + paragraphs + ("Adjourned.",))
        + "</body></html>"
    )
    scraper = TXVoteScraper.__new__(TXVoteScraper)
    scraper._seen_vote_keys = set()
    scraper._senate_members = []
    scraper._journal_votes_numbered = collections.Counter()
    scraper.logger = logging.getLogger("tx-test")
    scraper.get = lambda u: _Resp(html)
    scraper.get_session_start_date_string = lambda session: "2025-08-15"
    return list(
        scraper.scrape_journal(
            url, chamber, "892", "89C2" if chamber == "lower" else "89S2"
        )
    )


def rows(events):
    return [
        (
            json.loads(e.bill.lstrip("~"))["identifier"],
            e.motion_text,
            e.motion_classification,
            e.result,
            next(c["value"] for c in e.counts if c["option"] == "yes"),
            next(c["value"] for c in e.counts if c["option"] == "no"),
        )
        for e in events
    ]


def test_house_sb_12_passed_to_third_reading_is_not_passage():
    events = scrape(
        "lower",
        "SB 12 was passed to third reading by (Record 79): 85 Yeas, 54 Nays",
        "Yeas &#x2014; Alders.",
    )
    assert rows(events) == [("SB 12", "second reading passage", [], "pass", 85, 54)]


def test_house_sb_8_as_amended_second_reading_keeps_no_passage_label():
    # A label guard, NOT a recognition test: the sentence's " ," before "as amended" already kept it out of the own-vote
    # pattern, so it reads "other" on main as well; this test stops a later change from making it passage.
    events = scrape(
        "lower",
        "SB 8 - (consideration continued) SB 8 , as amended, was passed to third reading by (Record 124): 86 Yeas, 43 Nays",
        "Yeas &#x2014; Alders.",
    )
    assert len(events) == 1
    assert "passage" not in events[0].motion_classification
    assert "reading-3" not in events[0].motion_classification


def test_senate_second_reading_is_not_passage_and_the_third_reading_is():
    events = scrape(
        "upper",
        "HOUSE BILL 27 ON SECOND READING",
        "The bill was read second time and was passed to third reading by the following vote: Yeas 18, Nays 9",
        "HOUSE BILL 27 ON THIRD READING",
        "The bill was read third time and was passed by the following vote: Yeas 26, Nays 1",
    )
    assert rows(events) == [
        ("HB 27", "second reading passage", [], "pass", 18, 9),
        ("HB 27", "final passage", ["passage"], "pass", 26, 1),
    ]


def test_the_house_final_passage_sentence_is_still_passage():
    events = scrape(
        "lower",
        "HB 4 was passed by (Record 30): 88 Yeas, 52 Nays, 0 Present, not voting.",
        "Yeas &#x2014; Alders.",
    )
    assert rows(events) == [("HB 4", "passage", ["passage"], "pass", 88, 52)]


def test_a_second_reading_roll_and_the_final_passage_roll_with_the_same_tally_are_both_kept():
    # SB 12, House, 2025-08-26: Record 79 (second reading) and Record 87 (the real "was passed by" sentence) both read
    # 85 Yeas, 54 Nays, 1 Present. While both were the text "passage" the second was dropped as a duplicate of the first, so
    # only the second-reading roll call was stored as the bill's passage; now only Record 87 is passage.
    events = scrape(
        "lower",
        "SB 12 was passed to third reading by (Record 79): 85 Yeas, 54 Nays, 1 Present, not voting.",
        "Yeas &#x2014; Alders.",
        "SB 12 was passed by (Record 87): 85 Yeas, 54 Nays, 1 Present, not voting.",
        "Yeas &#x2014; Alders.",
    )
    assert [(r[1], r[2]) for r in rows(events)] == [
        ("second reading passage", []),
        ("passage", ["passage"]),
    ]
    assert [e.extras.get("house-rollcall-num") for e in events] == ["79", "87"]
