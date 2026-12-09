"""OPEN-1253: Wisconsin's votes are labelled by the "wi" block of scrapers/config/motion_classification.yaml (passage,
committee-passage) and by wi/bills.py vote_classification (amendment).

The tables are every distinct motion text of the 170 vote events of the Wisconsin probe sample (v156, 2026-12-08; 100 texts),
with the number of events: the vote page's motion for the 34 roll calls with names, the action line for the 136 committee-report
and amendment tallies. Before this change the scraper stored passage on 97 of the 170 events (62 of them committee reports), amendment
on 24 and nothing on 49 (including the two floor votes below).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import wi  # noqa: E402
from classify_motion import classify_motion  # noqa: E402
from wi.bills import WIBillScraper, vote_classification  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

PASSAGE_TEXTS = {
    "PASSAGE": 19,
    "CONCURRENCE": 9,
    "CONCURRENCE AS AMENDED": 1,
}

COMMITTEE_PASSAGE_TEXTS = {
    "Report passage recommended by Committee on Health, Ayes 5, Noes 0": 8,
    "Report passage recommended by Committee on Government Operations, Labor and Economic Development, Ayes 4, Noes 1": 7,
    "Report passage recommended by Committee on Judiciary and Public Safety, Ayes 5, Noes 3": 7,
    "Report passage recommended by Committee on Education, Ayes 3, Noes 2": 4,
    "Report passage as amended recommended by Committee on Judiciary and Public Safety, Ayes 5, Noes 3": 3,
    "Report passage as amended recommended by Committee on Judiciary and Public Safety, Ayes 7, Noes 1": 3,
    "Report passage as amended recommended by Committee on Agriculture and Revenue, Ayes 5, Noes 3": 2,
    "Report passage as amended recommended by Committee on Agriculture and Revenue, Ayes 8, Noes 0": 2,
    "Report passage as amended recommended by Committee on Health, Ayes 5, Noes 0": 2,
    "Report passage as amended recommended by Committee on Licensing, Regulatory Reform, State and Federal Affairs, Ayes 3, Noes 2": 2,
    "Report passage as amended recommended by Joint Committee on Finance, Ayes 12, Noes 4": 2,
    "Report passage recommended by Committee on Insurance, Housing, Rural Issues and Forestry, Ayes 5, Noes 0": 2,
    "Report passage recommended by Committee on Mental Health, Substance Abuse Prevention, Children and Families, Ayes 5, Noes 0": 2,
    "Report passage recommended by Committee on Transportation and Local Government, Ayes 3, Noes 2": 2,
    "Report passage recommended by Joint Committee on Finance, Ayes 12, Noes 4": 2,
    "Report concurrence as amended recommended by Joint Committee on Finance, Ayes 15, Noes 0": 1,
    "Report passage as amended recommended by Committee on Education, Ayes 3, Noes 2": 1,
    "Report passage as amended recommended by Committee on Education, Ayes 4, Noes 1": 1,
    "Report passage as amended recommended by Committee on Mental Health, Substance Abuse Prevention, Children and Families, Ayes 3, Noes 2": 1,
    "Report passage as amended recommended by Committee on Mental Health, Substance Abuse Prevention, Children and Families, Ayes 5, Noes 0": 1,
    "Report passage as amended recommended by Committee on Universities and Technical Colleges, Ayes 5, Noes 0": 1,
    "Report passage recommended by Committee on Agriculture and Revenue, Ayes 5, Noes 3": 1,
    "Report passage recommended by Committee on Agriculture and Revenue, Ayes 8, Noes 0": 1,
    "Report passage recommended by Committee on Education, Ayes 4, Noes 1": 1,
    "Report passage recommended by Committee on Health, Ayes 3, Noes 2": 1,
    "Report passage recommended by Committee on Judiciary and Public Safety, Ayes 6, Noes 1": 1,
    "Report passage recommended by Committee on Judiciary and Public Safety, Ayes 7, Noes 1": 1,
    "Report passage recommended by Committee on Licensing, Regulatory Reform, State and Federal Affairs, Ayes 3, Noes 2": 1,
    "Report passage recommended by Committee on Mental Health, Substance Abuse Prevention, Children and Families, Ayes 3, Noes 2": 1,
    "Report passage recommended by Committee on Natural Resources, Veteran and Military Affairs, Ayes 4, Noes 1": 1,
    "Report passage recommended by Committee on Transportation and Local Government, Ayes 4, Noes 1": 1,
    "Report passage recommended by Committee on Transportation and Local Government, Ayes 5, Noes 0": 1,
    "Report passage recommended by Committee on Utilities and Tourism, Ayes 3, Noes 2": 1,
    "Report passage recommended by Committee on Utilities and Tourism, Ayes 5, Noes 0": 1,
    "Report passage without recommendation, pursuant to Senate Rule 27 (4)(a), by Committee on Judiciary and Public Safety, Ayes 4, Noes 4": 1,
}

AMENDMENT_TEXTS = {
    "Report adoption of Senate Amendment 2 recommended by Committee on Judiciary and Public Safety, Ayes 5, Noes 3": 3,
    "Report adoption of Senate Amendment 1 recommended by Committee on Health, Ayes 5, Noes 0": 2,
    "Report adoption of Senate Amendment 1 recommended by Committee on Judiciary and Public Safety, Ayes 5, Noes 3": 2,
    "Report adoption of Senate Amendment 1 recommended by Committee on Judiciary and Public Safety, Ayes 8, Noes 0": 2,
    "Assembly Amendment 1 laid on table, Ayes 51, Noes 45": 1,
    "Report Assembly Amendment 1 adoption recommended by Joint Committee on Finance, Ayes 15, Noes 0": 1,
    "Report adoption of Senate Amendment 1 recommended by Committee on Agriculture and Revenue, Ayes 8, Noes 0": 1,
    "Report adoption of Senate Amendment 1 recommended by Committee on Education, Ayes 3, Noes 2": 1,
    "Report adoption of Senate Amendment 1 recommended by Committee on Education, Ayes 4, Noes 1": 1,
    "Report adoption of Senate Amendment 1 recommended by Committee on Judiciary and Public Safety, Ayes 7, Noes 1": 1,
    "Report adoption of Senate Amendment 1 recommended by Committee on Licensing, Regulatory Reform, State and Federal Affairs, Ayes 3, Noes 2": 1,
    "Report adoption of Senate Amendment 1 recommended by Committee on Licensing, Regulatory Reform, State and Federal Affairs, Ayes 4, Noes 1": 1,
    "Report adoption of Senate Amendment 1 recommended by Committee on Mental Health, Substance Abuse Prevention, Children and Families, Ayes 5, Noes 0": 1,
    "Report adoption of Senate Amendment 1 recommended by Committee on Universities and Technical Colleges, Ayes 5, Noes 0": 1,
    "Report adoption of Senate Substitute Amendment 1 recommended by Committee on Agriculture and Revenue, Ayes 5, Noes 3": 1,
    "Report adoption of Senate Substitute Amendment 1 recommended by Committee on Agriculture and Revenue, Ayes 8, Noes 0": 1,
    "Report adoption of Senate Substitute Amendment 2 recommended by Committee on Mental Health, Substance Abuse Prevention, Children and Families, Ayes 3, Noes 2": 1,
    "Report adoption of Senate Substitute Amendment 2 recommended by Joint Committee on Finance, Ayes 12, Noes 4": 1,
    "Report adoption of Senate Substitute Amendment 3 recommended by Committee on Agriculture and Revenue, Ayes 6, Noes 2": 1,
    "Report adoption of Senate Substitute Amendment 4 recommended by Joint Committee on Finance, Ayes 12, Noes 4": 1,
    "Report introduction of Senate Substitute Amendment 4 by Joint Committee on Finance, Ayes 16, Noes 0": 1,
    "Senate Amendment 1 adopted, Ayes 18, Noes 14": 1,
    "Senate Amendment 1 rejected, Ayes 18, Noes 14": 1,
    "Senate Amendment 1 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 1 to Senate Substitute Amendment 1 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 1 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 10 to Senate Substitute Amendment 2 rejected, Ayes 17, Noes 16": 1,
    "Senate Amendment 11 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 12 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 13 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 14 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 15 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 16 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 17 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 18 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 19 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 2 rejected, Ayes 17, Noes 15": 1,
    "Senate Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 2 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 20 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 21 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 22 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 23 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 24 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 25 to Senate Substitute Amendment 2 laid on table, Ayes 18, Noes 15": 1,
    "Senate Amendment 26 to Senate Substitute Amendment 2 adopted, Ayes 20, Noes 13": 1,
    "Senate Amendment 3 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 4 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 5 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 6 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 7 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 8 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Amendment 9 to Senate Substitute Amendment 2 rejected, Ayes 18, Noes 15": 1,
    "Senate Substitute Amendment 1 rejected, Ayes 17, Noes 15": 1,
    "Senate Substitute Amendment 1 rejected, Ayes 18, Noes 14": 1,
    "Senate Substitute Amendment 1 rejected, Ayes 18, Noes 15": 1,
    "Senate Substitute Amendment 2 adopted, Ayes 19, Noes 14": 1,
}

NONE_TEXTS = {
    "Report of Joint Survey Committee on Tax Exemptions received, Ayes 9, Noes 0": 3,
    "SHALL THE DECISION OF THE CHAIR STAND": 3,
    "CALL THE QUESTION": 1,
    "Report of Joint Survey Committee on Tax Exemptions received, Ayes 5, Noes 4": 1,
    "SUSPEND RULES": 1,
}

ALL_TEXTS = {
    **PASSAGE_TEXTS,
    **COMMITTEE_PASSAGE_TEXTS,
    **AMENDMENT_TEXTS,
    **NONE_TEXTS,
}


def test_tables_are_the_sample():
    assert len(ALL_TEXTS) == 100
    counts = [
        sum(t.values())
        for t in (PASSAGE_TEXTS, COMMITTEE_PASSAGE_TEXTS, AMENDMENT_TEXTS, NONE_TEXTS)
    ]
    # coverage after: 29 passage, 70 committee-passage, 62 amendment, 9 none (before: 97 passage, 24 amendment, 49 none)
    assert counts == [29, 70, 62, 9]
    assert sum(counts) == 170


@pytest.mark.parametrize("text", list(PASSAGE_TEXTS))
def test_floor_votes_are_passage(text):
    assert vote_classification(text) == ["passage"]


@pytest.mark.parametrize("text", list(COMMITTEE_PASSAGE_TEXTS))
def test_committee_reports_are_committee_passage_never_passage(text):
    assert vote_classification(text) == ["committee-passage"]


@pytest.mark.parametrize("text", list(AMENDMENT_TEXTS))
def test_amendment_votes_are_amendment(text):
    assert (
        classify_motion("wi", text) == []
    )  # the yaml block never calls an amendment vote passage
    assert vote_classification(text) == ["amendment"]


@pytest.mark.parametrize("text", list(NONE_TEXTS))
def test_procedure_has_no_label(text):
    assert vote_classification(text) == []


@pytest.mark.parametrize(
    "text, label",
    [  # the action lines the roll calls come from, used when the vote page is not read
        ("Read a third time and passed, Ayes 22, Noes 11", ["passage"]),
        ("Read a third time and concurred in, Ayes 59, Noes 39", ["passage"]),
        (
            "Read a third time and concurred in as amended, Ayes 55, Noes 42",
            ["passage"],
        ),
        (
            "Passed, Ayes 19, Noes 14",
            ["passage"],
        ),  # SB 45, Senate: stored with no label before
        (
            "Refused concurrence, Ayes 15, Noes 18",
            ["passage"],
        ),  # AB 1, Senate, failed 15-18: stored with no label before
        (
            "Decision of the Chair stands as the judgment of the Senate, Ayes 18, Noes 15",
            [],
        ),
        ("Move to call the question, Ayes 22, Noes 11", []),
        ("Rules suspended to return to amendable stage, Ayes 53, Noes 41", []),
        (
            "Senate Amendment 26 to Senate Substitute Amendment 2 adopted, Ayes 20, Noes 13",
            ["amendment"],
        ),
    ],
)
def test_action_lines(text, label):
    assert vote_classification(text) == label


@pytest.mark.parametrize(
    "text",
    [  # wordings not in the sample: never passage
        "Third reading",
        "Ordered to a third reading",
        "Rules suspended",
        "PASSAGE NOTWITHSTANDING THE OBJECTIONS OF THE GOVERNOR",
        "Concurrence in Assembly Amendment 1",
        "",
        None,
    ],
)
def test_unseen_wordings_are_not_passage(text):
    assert "passage" not in vote_classification(text)


# OPEN-1462: every distinct motion of the 15 stored 2025 roll calls that adopt a resolution (replica of 2026-09-11: the vote
# page's "ADOPTION" 15 times; the action lines they come from are below), and the stored resolution/committee/amendment texts that
# say "adopt" and must not become passage.
RESOLUTION_ADOPTION = [
    "ADOPTION",
    "Adopted, Ayes 18, Noes 15",  # SJR 88, 89
    "Adopted, Ayes 56, Noes 43",  # AJR 10
    "Adopted, Ayes 98, Noes 0",  # AR 1
    "Read a third time and adopted, Ayes 18, Noes 15",  # SJR 116
]
ADOPT_BUT_NOT_THE_FINAL_VOTE = [
    "Senate Amendment 1 adopted, Ayes 18, Noes 14",
    "Senate Amendment 26 to Senate Substitute Amendment 2 adopted, Ayes 20, Noes 13",
    "Senate Substitute Amendment 2 adopted, Ayes 19, Noes 14",
    "Assembly Substitute Amendment 3 concurred in, Ayes 18, Noes 15",
    "Report adoption recommended by Committee on Judiciary, Ayes 5, Noes 1",
    "Report adoption as amended of Assembly Joint Resolution 112 recommended by Committee on Judiciary, Ayes 5, Noes 3",
    "Report Assembly Amendment 1 adoption recommended by Committee on Judiciary, Ayes 8, Noes 0",
]


@pytest.mark.parametrize("text", RESOLUTION_ADOPTION)
def test_a_resolutions_adoption_is_passage(text):
    assert vote_classification(text) == ["passage"]


@pytest.mark.parametrize("text", ADOPT_BUT_NOT_THE_FINAL_VOTE)
def test_an_amendment_or_committee_adoption_is_not_passage(text):
    assert "passage" not in vote_classification(text)


def test_the_adoption_of_a_resolution_page_is_stored_as_passage(monkeypatch):
    v = _vote(
        _scraper(monkeypatch, "ADOPTION"),
        "Adopted, Ayes 18, Noes 15",
        "https://x/related/votes/senate/sv0010",
    )
    assert v.motion_classification == ["passage"]


def test_the_floor_votes_the_scraper_missed():
    # AB 1 (2026S1): the Assembly passed it 61-32 and the Senate refused to concur 15-18; SB 45: the Senate passed it 19-14
    assert vote_classification("CONCURRENCE") == ["passage"]
    assert vote_classification("PASSAGE") == ["passage"]


def _scraper(monkeypatch, motion_on_page):
    monkeypatch.setattr(WIBillScraper, "subjects", {})
    s = WIBillScraper(wi.Wisconsin(), "/tmp/wi-motion-rules-test")
    s.warning = lambda *a, **k: None

    def read_page(vote, url):
        if motion_on_page is not None:
            vote.motion_text = motion_on_page

    s.add_house_votes = read_page
    s.add_senate_votes = read_page
    return s


def _vote(s, action, url):
    import datetime

    bill = Bill("SB 45", "2025", "t", chamber="upper")
    return s.add_vote(bill, "upper", datetime.datetime(2025, 7, 2), action, url)


def test_add_vote_uses_the_vote_page_motion_when_it_was_read(monkeypatch):
    # the action line says nothing ("Passed, ..." was unlabelled); the page says PASSAGE
    v = _vote(
        _scraper(monkeypatch, "PASSAGE"),
        "Passed, Ayes 19, Noes 14",
        "https://x/related/votes/senate/sv0001",
    )
    assert v.motion_text == "PASSAGE" and v.motion_classification == ["passage"]
    # a chair vote whose action line does not decide anything stays unlabelled
    v = _vote(
        _scraper(monkeypatch, "SHALL THE DECISION OF THE CHAIR STAND"),
        "Read a third time and passed, Ayes 18, Noes 15",
        "https://x/related/votes/senate/sv0002",
    )
    assert v.motion_classification == []


def test_add_vote_falls_back_to_the_action_line_without_a_page(monkeypatch):
    v = _vote(
        _scraper(monkeypatch, None),
        "Report passage recommended by Committee on Health, Ayes 5, Noes 0",
        "",
    )
    assert v.motion_classification == ["committee-passage"]
    v = _vote(
        _scraper(monkeypatch, None), "Senate Amendment 1 rejected, Ayes 18, Noes 14", ""
    )
    assert v.motion_classification == ["amendment"]


@pytest.mark.parametrize("blank", ["", "   ", None])
def test_add_vote_keeps_the_action_label_when_the_page_gives_no_motion(
    monkeypatch, blank
):
    v = _vote(
        _scraper(monkeypatch, blank),
        "Read a third time and passed, Ayes 22, Noes 11",
        "https://x/related/votes/senate/sv0003",
    )
    assert v.motion_classification == ["passage"]


def test_add_vote_page_motion_wins_when_it_disagrees_with_the_action_line(monkeypatch):
    # an unrecognised page motion is not replaced by the action line's label: the page names the vote that was taken
    v = _vote(
        _scraper(monkeypatch, "SOMETHING NEW"),
        "Read a third time and passed, Ayes 22, Noes 11",
        "https://x/related/votes/senate/sv0004",
    )
    assert v.motion_classification == []
