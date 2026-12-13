"""OPEN-1677: the floor votes on Tennessee's constitutional-amendment resolutions get the passage label.

REAL wordings, quoted from govbot's 114th Tennessee roll calls (CAMS replay sheet 2026-12-13), the date and result word kept:
Senate "FLOOR VOTE: Motion to Adopt Third and Final Reading  3/26/2025  Passed" (SJR 1, 26-5), "FLOOR VOTE: Motion to Adopt as
Amended  3/3/2025  Passed" (SJR 9, 27-5), "FLOOR VOTE: Motion to Adopt  3/17/2025  Passed" (SJR 25, 23-6) and the House's "FLOOR
VOTE: REGULAR CALENDAR    MOTION TO CONCUR  4/21/2025  Passed" (SJR 1, 89-6); the one that must stay out is "FLOOR VOTE: REGULAR
CALENDAR   PREVIOUS QUESTION MOTION TO CONCUR  4/21/2025  Failed" (SJR 1, 59-32). MADE UP: the bills the same texts are put on
(HB 6001, an ordinary joint resolution) and the panel layout around the motion line.
"""
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from tn.bills import TNBillScraper  # noqa: E402

SEP = "\xa0" * 10
FINAL_READING = "FLOOR VOTE: Motion to Adopt Third and Final Reading  3/26/2025  Passed"
AS_AMENDED = "FLOOR VOTE: Motion to Adopt as Amended  3/3/2025  Passed"
BARE_ADOPT = "FLOOR VOTE: Motion to Adopt  3/17/2025  Passed"
CONCUR = "FLOOR VOTE: REGULAR CALENDAR    MOTION TO CONCUR  4/21/2025  Passed"
CONCUR_DUP = "FLOOR VOTE: REGULAR CALENDAR    MOTION TO CONCUR  4/21/2025  Passed (1)"
PREVIOUS_QUESTION = "FLOOR VOTE: REGULAR CALENDAR   PREVIOUS QUESTION MOTION TO CONCUR  4/21/2025  Failed"
CONCUR_AMENDMENT = "FLOOR VOTE: Motion to Concur House Amendment # 1  4/21/2025  Passed"


def labels(motion, classification, subject, number="SJR 0001"):
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")
    bill = Bill(number, "114", "Title", classification=classification)
    if subject:
        bill.add_subject(subject)
    prefix = number.replace(" ", "")
    text = f"{prefix} by Smith - {motion}{SEP}Ayes...26{SEP}Noes...5{SEP}Senators voting aye were: Jones -"
    votes = list(
        scraper.scrape_votes_for_chamber("upper", text, bill, "https://x", set())
    )
    assert len(votes) == 1
    return votes[0].motion_classification


def amendment(motion):
    return labels(motion, "joint resolution", "Constitutional Amendments")


def test_the_real_amendment_wordings_are_passage():
    for motion in (FINAL_READING, AS_AMENDED, BARE_ADOPT, CONCUR, CONCUR_DUP):
        assert amendment(motion) == ["passage"], motion


def test_the_previous_question_concurrence_stays_out():
    assert amendment(PREVIOUS_QUESTION) == []


def test_the_same_wordings_on_a_bill_or_an_ordinary_resolution_stay_unlabelled():
    # made up: the same texts on an HB and on a joint resolution that is not a constitutional amendment
    for motion in (FINAL_READING, AS_AMENDED, CONCUR):
        assert labels(motion, "bill", "Taxes", "HB 0001") == [], motion
        assert labels(motion, "joint resolution", "Education", "SJR 0002") == [], motion


def test_a_concurrence_in_an_amendment_text_is_not_passage():
    # made up from the real "Motion to Concur House Amendment # 1" shape (an amendment vote on a bill)
    assert amendment(CONCUR_AMENDMENT) == []
