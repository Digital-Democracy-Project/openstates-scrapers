"""OPEN-1609: Kansas votes, three label rules (Ramon 2026-12-11).

1. A concurrent resolution is passage only when it proposes an amendment to the constitution; every other
   resolution (convention-of-states applications, joint rules, tributes, disaster-emergency ratifications) and every
   HR/SR (chamber rules, gaming compacts) is unlabelled.
2. The origin chamber concurring in the other chamber's amendments is its whole-bill vote (Kansas Joint Rule 3(b));
   a failed motion to concur is not.
3. A rejected conference report is a failed passage-kind vote.

Bill ids, titles (the start of the vote page's short title) and Action texts are real: Mac replica of the 2025-2026
Kansas scrape (1,436 vote events) joined to the votes list, read 2026-12-11. The three "constructed" rows say so.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion, yes_is_against  # noqa: E402
from ks.votes import KSVoteScraper  # noqa: E402
from test_ks_votes import SESSION, load, make_scraper  # noqa: E402

labels = KSVoteScraper.vote_labels
result = KSVoteScraper.vote_result

FINAL = "Emergency Final Action - Adopted as amended by Required 2/3 Majority;"

# the 7 amendment-proposing concurrent resolutions of 2025-2026, with the four wordings their titles use
AMENDMENT = [
    ("HCR 5004", "Proposing an amendment to section 1 of article 5 of the constitution of the state of Kansas to require individuals to be citizens of the United States, at least 18 years"),
    ("HCR 5008", "Proposing to amend section 1 of article 11 of the constitution of the state of Kansas to value residential real, commercial and industrial real property and mobile homes"),
    ("HCR 5011", "Proposing to amend section 1 of article 11 of the constitution of the state of Kansas to provide that valuations of residential property shall be determined based on the"),
    ("SCR 1603", "Proposing to amend section 1 of article 11 of the constitution of the state of Kansas to value residential real property, commercial and industrial real property and mobi"),
    ("SCR 1609", "Proposing to amend the Kansas Constitution to repeal section 12 of article 15, regarding membership and nonmembership in labor organizations."),
    ("SCR 1611", "Proposing a constitutional amendment to provide for direct election of supreme court justices and abolish the supreme court nominating commission."),
    ("SCR 1616", "Proposing to amend section 1 of article 11 of the constitution of the state of Kansas to limit property tax assessed value increases for real property in any subclass and"),
]

# every other resolution that had a roll call, same Final Action wording
NOT_AMENDMENT = [
    ("HCR 5001", "Making application to the congress of the United States to call a convention of the states to establish term limits for members of congress."),
    ("HCR 5003", "Providing for the Joint Rules of the House of Representatives and the Senate for the 2025-2026 biennium."),
    ("HCR 5013", "Urging Congress to give state insurance regulators authority over Medicare Advantage plans."),
    ("HCR 5031", "Ratifying and providing for the continuation of the state of disaster emergency declaration issued on February 9, 2026, for Douglas, Johnson and Wyandotte counties."),
    ("HCR 5033", "Ratifying and providing for the continuation of the state of disaster emergency declaration issued on February 24, 2026, for certain counties."),
    ("SCR 1602", "Encouraging the governor to fully cooperate with federal enforcement of immigration laws."),
    ("SCR 1604", "Making application to the United States congress to call a convention of the states for the purpose of proposing amendments to limit the federal government."),
    ("SCR 1615", "Honoring the life and legacy of Charlie Kirk and recognizing October 14 as Charlie Kirk Free Speech Day."),
    ("HR 6004", "Providing the permanent rules of the House of Representatives for the 2025-2026 biennium."),
    ("HR 6016", "Denouncing the planned satanic worship ritual scheduled to take place on March 28, 2025."),
    ("HR 6017", "Approving an amendment to the gaming compact with the Sac and Fox Nation of Missouri in Kansas and Nebraska concerning sports wagering."),
    ("HR 6033", "Approving the gaming compact with the Wyandotte Nation."),
    ("SR 1704", "Adopting the permanent rules of the Senate for the 2025-2028 term."),
    ("SR 1716", "Approving an amendment to the gaming compact with the Sac and Fox Nation of Missouri in Kansas and Nebraska concerning sports wagering."),
    ("SR 1728", "Approving the gaming compact with the Wyandotte Nation."),
]


@pytest.mark.parametrize("bill, title", AMENDMENT)
def test_an_amendment_proposing_resolution_is_passage(bill, title):
    assert len(AMENDMENT) == 7
    assert labels(bill, title, FINAL) == ["passage"]
    assert labels(bill, title, "Conference Committee Report was adopted;") == ["passage"]
    assert labels(bill, title, "Concurred with amendments;") == ["passage"]


@pytest.mark.parametrize("bill, title", NOT_AMENDMENT)
def test_every_other_resolution_is_unlabelled(bill, title):
    # the same wording the action rule calls passage: only the bill and title say it is not counted
    assert classify_motion("ks", FINAL) == ["passage"]
    assert labels(bill, title, FINAL) == []
    assert labels(bill, title, "Final Action - Adopted;") == []


def test_a_title_that_only_mentions_amendments_is_not_proposing_one():
    # real: SCR 1604 asks Congress for a convention "for the purpose of proposing amendments" (in NOT_AMENDMENT above);
    # constructed: a resolution that starts "Proposing" but does not touch the constitution
    assert labels("SCR 1699", "Proposing a joint committee to study broadband access.", FINAL) == []
    assert labels("HCR 5099", "Proposing to amend the joint rules of the legislature.", FINAL) == []


def test_a_bill_is_labelled_by_its_action_alone():
    title = "Enacting the Kansas intellectual rights and knowledge act, providing a civil cause of action"
    assert labels("SB 99", title, "Final Action - Passed;") == ["passage"]
    assert labels("HB 2513", title, "Conference Committee Report was adopted;") == ["passage"]
    assert labels("HB 2513", title, "") == []
    assert labels(None, title, "Final Action - Passed;") == ["passage"]


def test_an_amendment_resolutions_committee_of_the_whole_vote_stays_unlabelled():
    # real: SCR 1616's vote page shows the action as its short title
    assert labels("SCR 1616", "Committee of the Whole - Amendment by  was rejected;", "Committee of the Whole - Amendment by Sen. Marci Francisco was rejected;") == []


def test_concurrence_wording():
    # the origin chamber concurring, plain or in conference (70 roll calls, all in the bill's own chamber)
    assert classify_motion("ks", "Concurred with amendments;") == ["passage"]
    assert classify_motion("ks", "Concurred with amendments in conference;") == ["passage"]
    # HCR 5008, House, 2026-04-10, 59-62: the only failed motion to concur
    assert classify_motion("ks", "Motion to concur with amendments failed;") == []
    # an unseen wording stays unlabelled (fail closed), it is not guessed passage
    assert classify_motion("ks", "Motion to concur with amendments passed;") == []
    # no rule keyed on the bare word: a text that names a concurrence another way is not passage
    assert classify_motion("ks", "Nonconcurred with amendments; Conference Committee requested") == []
    assert classify_motion("ks", "Motion to accede adopted") == []


REJECTED = [
    # (bill, House tally, action) real: 8 roll calls on a rejected report, 6 were unlabelled
    ("HB 2164", 40, 83, "Conference Committee Report not adopted;"),
    ("HB 2527", 46, 75, "Conference Committee Report not adopted;"),
    ("HCR 5011", 37, 88, "Conference Committee Report not adopted;"),
    ("SCR 1603", 59, 63, "Conference Committee Report not adopted;"),
    # more yeas than nays and still "not adopted": the report needed more than a majority (SCR 1603 a constitutional
    # amendment, 2/3); HB 2422's reason is not known. The result is the list's word, never yeas > nays
    ("SCR 1603", 69, 54, "Conference Committee Report not adopted;"),
    ("HB 2422", 69, 55, "Conference Committee Report not adopted; appointed as conferees"),
]


@pytest.mark.parametrize("bill, yes, no, action", REJECTED)
def test_a_rejected_report_is_a_failed_passage_vote(bill, yes, no, action):
    assert classify_motion("ks", action) == ["passage"]
    assert result(action, yes, no) == "fail"
    # a YES is for the report here: not the reversed wording
    assert not yes_is_against("ks", action)


def test_the_other_report_wordings_are_unchanged():
    assert classify_motion("ks", "Conference Committee Report was adopted;") == ["passage"]
    assert result("Conference Committee Report was adopted;", 87, 37) == "pass"
    # HB 2535 (107-14): the motion to NOT adopt passed; OPEN-1636: it is not a passage vote and carries no mark; its result stays the motion's
    not_adopt = "Motion to not adopt Conference Committee Report passed; (Bill is killed)"
    assert classify_motion("ks", not_adopt) == []
    assert not yes_is_against("ks", not_adopt)
    assert result(not_adopt, 107, 14) == "pass"
    # bill actions that are not roll calls (real): the second conference, "agree to disagree"
    assert classify_motion("ks", "Conference Committee Report agree to disagree, not adopted") == []
    assert classify_motion("ks", "Conference Committee Report agree to disagree adopted; Rep. Susan Humphries appointed as second conferees") == []


def test_parse_vote_applies_the_title_rule_and_the_result_to_a_real_roll_call_page():
    # tests/fixtures/ks_open984/vote_00.html is the real House roll call on SB 430; the page's tallies are what they are,
    # the bill and action are given here
    scraper = make_scraper({"u": load("vote_00.html")})
    (bill_vote,) = list(scraper.parse_vote("SB 430", "u", SESSION, "Final Action - Passed;"))
    assert bill_vote.motion_classification == ["passage"]
    (statement,) = list(scraper.parse_vote("HCR 5003", "u", SESSION, FINAL))
    assert statement.motion_classification == []
    (compact,) = list(scraper.parse_vote("HR 6033", "u", SESSION, "Final Action - Adopted;"))
    assert compact.motion_classification == []
    (rejected,) = list(scraper.parse_vote("HB 2527", "u", SESSION, "Conference Committee Report not adopted;"))
    assert rejected.motion_classification == ["passage"]
    assert rejected.result == "fail"
    assert "ddp_yes_is_against" not in rejected.extras
    # OPEN-1636: the reversed wording is unlabelled and unmarked, on a bill or a resolution
    (reversed_report,) = list(scraper.parse_vote("HB 2535", "u", SESSION, "Motion to not adopt Conference Committee Report passed;"))
    assert reversed_report.motion_classification == []
    assert "ddp_yes_is_against" not in reversed_report.extras
    (unmarked,) = list(scraper.parse_vote("HR 6033", "u", SESSION, "Motion to not adopt Conference Committee Report passed;"))
    assert unmarked.motion_classification == []
    assert "ddp_yes_is_against" not in unmarked.extras
