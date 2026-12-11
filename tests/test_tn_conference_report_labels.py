"""OPEN-1607: Tennessee labels a chamber's vote on a conference report, and does not label a concurrence, a minority
report, a previous question, or a resolution that is not a constitutional amendment.

The owner (2026-12-11): a chamber's ADOPTION and its REFUSAL of a conference report both count as that chamber's vote on
the bill (passage; a refusal keeps result fail); a concurrence in the other chamber's amendments is a vote on the amendment
and never counts; a minority report never counts; bills (HB, SB) and the constitutional-amendment joint resolutions count,
every other resolution does not.

REAL TEXT: the HB 2374 (114th General Assembly) vote-panel motions are read from the bill's public page (one plain read,
2026-12-11): House "FLOOR VOTE: MESSAGE CALENDAR   MOTION TO ADOPT CONFERENCE COMMITTEE REPORT  4/22/2026  Passed" (83-1,
4 present and not voting) and Senate "FLOOR VOTE: Motion to Adopt Conference Committee Report  4/23/2026  Passed" (33-0),
with the page's own spacing. The refused-report, minority-report, concurrence and consent-calendar wordings are NOT on a
page we hold: they are written from the action histories the project notes quote ("Minority Conf. comm. report failed",
"Motion to Concur House Amendment # 1", the Senate consent-calendar "Motion to Adopt <date>"), so they prove the rule,
not the page.
"""
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from classify_motion import classify_motion  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
from tn.bills import TNBillScraper, counts_for_passage  # noqa: E402

SEP = "\xa0" * 10
HOUSE_CONF = "FLOOR VOTE: MESSAGE CALENDAR   MOTION TO ADOPT CONFERENCE COMMITTEE REPORT  4/22/2026  Passed"
SENATE_CONF = (
    "FLOOR VOTE: Motion to Adopt Conference Committee Report  4/23/2026  Passed"
)


def panel(bill_name, motion, ayes, noes):
    return (
        f"\n House Floor and Committee Votes\n {bill_name} by Doggett - {motion}{SEP}"
        f"Ayes{'.' * 40}{ayes}{SEP}Noes{'.' * 40}{noes}{SEP}"
        f"Representatives voting Aye were: Alexander, Atchley -- {ayes}.{SEP}"
        f"Representatives voting No were: Dixie -- {noes}."
    )


def votes_for(bill, chamber, motion, ayes=83, noes=1):
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")
    name = bill.identifier.replace(" ", "")
    return list(
        scraper.scrape_votes_for_chamber(
            chamber, panel(name, motion, ayes, noes), bill, "https://x", set()
        )
    )


def a_bill():
    return Bill("HB 2374", "114", "Bail", classification="bill")


def an_amendment_resolution():
    bill = Bill(
        "SJR 0001",
        "114",
        "Constitutional Amendments",
        classification="joint resolution",
    )
    bill.add_subject("Constitutional Amendments")
    return bill


def a_memorial():
    bill = Bill("HJR 1000", "114", "Memorials", classification="joint resolution")
    bill.add_subject("Memorials")
    return bill


@pytest.mark.parametrize(
    "text",
    [
        HOUSE_CONF,
        SENATE_CONF,
        "FLOOR VOTE: MOTION TO ADOPT CONFERENCE COMMITTEE REPORT  4/22/2026  Failed",
        "FLOOR VOTE: Conf. comm. report 4/22/2026 Failed",
        "FLOOR VOTE: Motion to Adopt Conference Committee Report  4/23/2026  Failed",
    ],
)
def test_a_majority_conference_report_vote_adopted_or_refused_is_passage(text):
    assert classify_motion("tn", text) == ["passage"]


@pytest.mark.parametrize(
    "text",
    [
        "FLOOR VOTE: Minority Conf. comm. report failed  4/22/2026  Failed",
        "FLOOR VOTE: Motion to Adopt Minority Conference Committee Report  4/22/2026  Failed",
        "FLOOR VOTE: MOTION TO ADOPT MINORITY CONFERENCE COMMITTEE REPORT 4/22/2026 Passed",
        "FLOOR VOTE: Conference Committee Report of the Minority  4/22/2026  Failed",
        "FLOOR VOTE: Motion to Adopt the Conference Committee Report, Minority  4/22/2026  Failed",
    ],
)
def test_a_minority_conference_report_vote_is_never_labelled(text):
    assert classify_motion("tn", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "FLOOR VOTE: MESSAGE CALENDAR MOTION TO CONCUR IN SENATE AMENDMENT # 2  4/22/2026  Passed",
        "FLOOR VOTE: Motion to Concur House Amendment # 1  4/22/2026  Passed",
        "FLOOR VOTE: Motion to Concur  4/22/2026  Passed",
        "FLOOR VOTE: MOTION TO CONCUR  4/22/2026  Failed",
    ],
)
def test_a_concurrence_is_never_labelled(text):
    assert classify_motion("tn", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "FLOOR VOTE: PREVIOUS QUESTION REGULAR CALENDAR PASSAGE ON THIRD CONSIDERATION  4/6/2026  Passed",
        "FLOOR VOTE: Previous Question as Amended Third Consideration 4/6/2026 Passed",
    ],
)
def test_a_previous_question_vote_is_never_labelled(text):
    assert classify_motion("tn", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "FLOOR VOTE: Motion to Adopt 4/9/2026 Passed",
        "FLOOR VOTE: Motion to Adopt 4/9/2026 Failed",
        "FLOOR VOTE: REGULAR CALENDAR PASSAGE ON THIRD CONSIDERATION  4/6/2026  Passed",
        "FLOOR VOTE: as Amended Third Consideration  4/9/2026  Passed",
    ],
)
def test_the_consent_calendar_and_third_consideration_votes_stay_passage(text):
    assert classify_motion("tn", text) == ["passage"]


def test_a_motion_to_adopt_something_else_is_not_passage():
    for text in (
        "FLOOR VOTE: Motion to Adopt Amendment # 1 4/9/2026 Passed",
        "FLOOR VOTE: Motion to Adopt the Rules 4/9/2026 Passed",
        "FLOOR VOTE: Motion to Adopt",
        "Motion to Adopt",
        "FLOOR VOTE: REGULAR CALENDAR Motion to Adopt 4/9/2026 Passed",
        "FLOOR VOTE: MESSAGE CALENDAR Motion to Adopt 4/9/2026 Passed",
        "FLOOR VOTE: Motion to Adopt 4/9/2026 Passed amended",
        "FLOOR VOTE: MOTION TO RECONSIDER CONFERENCE COMMITTEE REPORT 4/9/2026 Passed",
    ):
        assert classify_motion("tn", text) == [], text


def test_the_real_hb_2374_conference_votes_are_passage_with_result_pass():
    house = votes_for(a_bill(), "lower", HOUSE_CONF)
    senate = votes_for(a_bill(), "upper", SENATE_CONF, ayes=33, noes=0)
    assert [v.motion_classification for v in house + senate] == [["passage"]] * 2
    assert [v.result for v in house + senate] == ["pass", "pass"]


def test_a_refused_conference_report_keeps_result_fail_and_the_label():
    refused = (
        "FLOOR VOTE: MOTION TO ADOPT CONFERENCE COMMITTEE REPORT  4/22/2026  Failed"
    )
    (vote,) = votes_for(a_bill(), "lower", refused, ayes=40, noes=50)
    assert vote.motion_classification == ["passage"]
    assert vote.result == "fail"


def test_a_minority_report_and_a_concurrence_get_no_label_on_a_bill():
    for motion in (
        "FLOOR VOTE: Minority Conf. comm. report failed  4/22/2026  Failed",
        "FLOOR VOTE: Motion to Concur House Amendment # 1  4/22/2026  Passed",
    ):
        (vote,) = votes_for(a_bill(), "upper", motion)
        assert vote.motion_classification == [], motion


def test_a_constitutional_amendment_resolution_is_counted():
    (vote,) = votes_for(
        an_amendment_resolution(),
        "upper",
        "FLOOR VOTE: Third Consideration  4/9/2026  Passed",
        ayes=30,
        noes=0,
    )
    assert vote.motion_classification == ["passage"]


@pytest.mark.parametrize(
    "motion",
    [
        "FLOOR VOTE: Motion to Adopt 4/9/2026 Passed",
        "FLOOR VOTE: CONSENT CALENDAR PASSAGE ON THIRD CONSIDERATION  4/9/2026  Passed",
        "FLOOR VOTE: Motion to Adopt Conference Committee Report  4/23/2026  Passed",
    ],
)
def test_a_memorial_resolution_vote_is_never_passage(motion):
    (vote,) = votes_for(a_memorial(), "upper", motion, ayes=30, noes=0)
    assert vote.motion_classification == []


def test_a_resolution_keeps_its_committee_passage_label():
    (vote,) = votes_for(
        a_memorial(),
        "upper",
        "Senate Judiciary Committee: Rec. for pass; ref to Calendar 4/1/2026 Passed",
        ayes=9,
        noes=0,
    )
    assert vote.motion_classification == ["committee-passage"]


@pytest.mark.parametrize(
    "identifier,classification,subject,expected",
    [
        ("HB 1", "bill", None, True),
        ("SB 1", "bill", "Taxes", True),
        ("SJR 1", "joint resolution", "Constitutional Amendments", True),
        ("HJR 5", "joint resolution", "Constitutional Amendments", True),
        ("HJR 1000", "joint resolution", "Memorials", False),
        ("SJR 9", "joint resolution", "General Assembly", False),
        ("SJR 2", "joint resolution", None, False),
        ("HR 1", "resolution", "Constitutional Amendments", False),
        ("SR 1", "resolution", "Memorials", False),
    ],
)
def test_counts_for_passage_by_bill_type_and_subject(
    identifier, classification, subject, expected
):
    bill = Bill(identifier, "114", "t", classification=classification)
    if subject:
        bill.add_subject(subject)
    assert counts_for_passage(bill) is expected


def page_html(abstract, bill_id, motion):
    return f"""<html><body>
<div id="udpBillInfo"><h2><a href="#">Bill</a>
<a href="http://example.org/x.pdf">{bill_id}</a>
<small>by <a href="#">*Smith</a></small></h2></div>
<div class="abstract-container">{abstract}</div>
<table class="action-table"><tr><td>x Date</td><td>x</td></tr>
<tr class="senate"><td>Introduced.</td><td>01/05/2026</td></tr></table>
<div id="pnlHouseVotes"></div>
<div id="pnlSenateVotes">{panel(bill_id.replace(" ", ""), motion, 30, 0)}</div>
</body></html>"""


@pytest.mark.parametrize(
    "bill_id,abstract,expected",
    [
        (
            "SJR 0001",
            "Constitutional Amendments - As introduced, proposes an amendment.",
            ["passage"],
        ),
        ("HJR 1000", "Memorials, Honorary - As introduced, honors a person.", []),
        ("SR 0034", "Memorials - As introduced, honors a person.", []),
        ("SB 0092", "Taxes - As introduced, sets a tax.", ["passage"]),
    ],
)
def test_the_real_page_path_reads_the_subject_the_gate_needs(
    monkeypatch, bill_id, abstract, expected
):
    # scrape_bill parses the bill type from the id and the subject from the abstract before the first "-"
    scraper = TNBillScraper.__new__(TNBillScraper)
    scraper.logger = logging.getLogger("tn-test")
    html = page_html(abstract, bill_id, "FLOOR VOTE: Motion to Adopt 4/9/2026 Passed")
    monkeypatch.setattr(
        scraper, "get", lambda url: type("R", (), {"text": html})(), raising=False
    )
    results = list(scraper.scrape_bill("114", "https://wapp.capitol.tn.gov/b"))
    votes = [r for r in results if r.__class__.__name__ == "VoteEvent"]
    assert [v.motion_classification for v in votes] == [expected]
