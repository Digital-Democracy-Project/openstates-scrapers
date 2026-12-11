"""OPEN-1369: Minnesota's votes are labelled by the "mn" block of scrapers/config/motion_classification.yaml.

TABLE is every distinct motion text of the 710 vote events stored on the Mac replica (2026-12-07), with the label stored
before this change (passage for all that are not amendments) and the number of events.
"""
import os
import sys
import types

import fitz
import lxml.html
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from mn.bills import MNBillScraper  # noqa: E402
from mn.vote_events import MNVoteScraper  # noqa: E402
from openstates.scrape import Bill  # noqa: E402

PASSAGE_TEXTS = {
    "Passage": 158,
    "Passage, as amended": 80,
    "Passage, as amended by the Senate": 1,
    "Repassage, as amended by Conference": 19,
    "Repassage, as amended by the Conference": 2,
    "Repassage, as amended by the Senate": 21,
    "Third reading Passed": 97,
    "Third reading Passed as amended": 80,
    "Third Reading Repassed": 24,
    "Bill repassed": 1,
    "Senate adopted CC report and repassed bill": 8,
    "Senate concurred and repassed bill": 1,
    "Adopted": 12,
    "Adopted as amended": 1,
}

NOT_PASSAGE_TEXTS = [
    "Shall the decision of Speaker pro tempore Olson stand as the judgment of the House?",
    "Shall the decision of the Speaker stand as the judgment of the House?",
    "Appeal Ruling Shall the decision of the Speaker stand as the judgment of the House?",
    "Anderson, P. E., motion - Suspension of Rules",
    "Long Motion Suspension of Rules",
    "Niska motion Suspension of Rules",
    "Suspension of Rules",
    "Bahner motion Motion to Reconsider",
    "Motion to Reconsider",
    "Niska motion - Motion to Reconsider",
    "Bierman motion Recall and Re-refer",
    "Greenman motion Recall and place on   General Register",
    "Klevorn motion Re-Referral",
    "Stephenson Re-Referral",
    "CALL OF THE HOUSE",
    "Engen motion Lay on the Table",
    "Freiberg motion - Lay on the Table",
    "Igo motion - Take From The Table",
    "Niska motion Take from the table",
    "Laid on table",
    "Taken from table",
    "Mueller motion Refuse to Adopt",
    "Schomacker motion - Adoption",
    "Reconsidered an amendment",
    "Withdrawn",
    "Withdrawn and re-referred to Housing and Homelessness Prevention",
    "Motion did not prevail for urgency, rules suspension, pursuant to rule 34.1",
    "Motion did not prevail to adopt committee report",
    "Motion did not prevail to reconsider third reading",
    "Motion did not prevail to take from the table",
    "Motion to reject CC report, did not prevail",
    "FOR CALENDAR FOR THE DAY FOR SUNDAY, MAY 17, 2026",
    "FOR MAY 12, 2026 S.F. 3210",
    "FOR THE DAY H.F. 3658",
    # plausible future wordings that merely start like a passage text
    "Passage motion did not prevail",
    "Passage, as amended, reconsidered",
    "Third reading Passed, motion to reconsider",
    "Repassage, as amended by the Senate, withdrawn",
]


@pytest.mark.parametrize("text", list(PASSAGE_TEXTS))
def test_passage_wordings(text):
    assert classify_motion("mn", text) == ["passage"]


@pytest.mark.parametrize("text", NOT_PASSAGE_TEXTS)
def test_procedural_wordings_are_not_passage(text):
    assert classify_motion("mn", text) == []


def test_passage_count_is_the_replica_count():
    # 158+80+1+19+2+21 House, 97+80+24+1+8+1 Senate bills, 13 resolutions = 505 (the ticket's correction comment)
    assert sum(PASSAGE_TEXTS.values()) == 505


def test_unseen_wording_is_unlabelled():
    assert classify_motion("mn", "Some new wording") == []


def _house_page(rows):
    panels = ""
    for desc, amendment, yes, no in rows:
        panels += f"""<div class="collapsible-panel"><div class="panel-header"><table><tbody><tr>
<td>HF1</td><td>{desc}</td><td>{amendment}</td><td>{yes}</td><td>{no}</td>
<td><a href="#">7198</a></td><td>05/11/2026</td></tr></tbody></table></div>
<div class="panel-content"><table><tr><td>Ann</td></tr></table><table><tr><td>Bob</td></tr></table></div></div>"""
    return f"<html><body>{panels}</body></html>"


def test_house_scraper_labels_each_kind_of_line():
    # the HF 3658 calendar line is the real header cell of the live votes page
    page = _house_page(
        [
            ("MOTIONS AND RESOLUTIONS<br>Passage", "<br>", 90, 40),
            (
                "MOTIONS AND RESOLUTIONS<br>Niska motion Suspension of Rules",
                "<br>",
                60,
                70,
            ),
            ("MOTIONS AND RESOLUTIONS<br>Amendment", "H0025A5<br>Smith", 50, 80),
            (
                "TO CONSIDER FIRST FOR CALENDAR<br>MOTIONS AND RESOLUTIONS<br>FOR THE DAY H.F. 3658",
                "<br>",
                67,
                61,
            ),
        ]
    )
    scraper = MNVoteScraper.__new__(MNVoteScraper)
    scraper.get = lambda url: types.SimpleNamespace(text=page)
    scraper.warning = (
        lambda *a, **k: None
    )  # OPEN-1597: a passage by the tally reads the bill page too
    votes = list(scraper.scrape_votes("2025-2026", "HF 1", "HF0001"))
    assert [(v.motion_text, v.motion_classification) for v in votes] == [
        ("Passage", ["passage"]),
        ("Niska motion Suspension of Rules", []),
        ("Amendment", ["amendment"]),
        ("FOR THE DAY H.F. 3658", []),
    ]


def _senate_vote(action_text):
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "journal")
    pdf = doc.tobytes()
    api = {"internal_page": 1, "filename": "j1", "fileBiennium": "94"}

    def get(url):
        if "gotopage" in url:
            return types.SimpleNamespace(json=lambda: api)
        return types.SimpleNamespace(content=pdf)

    row = lxml.html.fromstring(
        '<tr><td>x</td><td><div class="action_item">vote: 40-20 '
        '<a href="/j?session=ls94&number=1">J</a></div></td></tr>'
    )
    scraper = MNBillScraper.__new__(MNBillScraper)
    scraper.get = get
    scraper.warning = lambda *a, **k: None
    return scraper.extract_vote_from_action(
        Bill("SF 1", "2025-2026", "A bill", chamber="upper"),
        {"action_date": "2026-05-11", "action_text": action_text},
        "upper",
        row,
        [],
    )


def test_senate_scraper_labels_each_kind_of_action():
    assert _senate_vote("Third reading Passed").motion_classification == ["passage"]
    assert _senate_vote("Withdrawn").motion_classification == []
    assert (
        _senate_vote(
            "Motion did not prevail to take from the table"
        ).motion_classification
        == []
    )
