"""OPEN-1175: New Jersey roll calls are labelled by the real Action text, not all "passage".

The action strings are every distinct value in the legislature's 2026 chamber roll-call files (A2026, S2026, read 2026-12-01).
Committee texts are the values of _com_vote_motions in nj/bills.py. The zips are rebuilt in memory; nothing touches the network.
"""
import os
import sys

import pytest
import scrapelib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from classify_motion import classify_motion  # noqa: E402
from nj import NewJersey  # noqa: E402
from nj.bills import NJBillScraper  # noqa: E402
from test_nj_bill_order import _db_zip, _vote_zip  # noqa: E402

REAL_ACTIONS = {
    "3RDG FINAL PASSAGE": ["passage"],
    "CONCUR IN SA": ["passage"],  # OPEN-1637 (Ramon 2026-12-12): Assembly final passage
    "CONCUR ASMB AMEND": [
        "passage"
    ],  # the Senate's concurrence: final passage (Ramon 2026-12-14)
    "ADOPT GR": [],  # Ramon 2026-12-07: not passage
    "MOTION TAB MOTION": [],
    "TABLE MOTION": [],
    "AMEND": [],
    "RECONSIDER": [],
}


@pytest.mark.parametrize("action,expected", list(REAL_ACTIONS.items()))
def test_real_chamber_actions(action, expected):
    assert classify_motion("nj", action) == expected


# person-vote rows in the 2026 files (OPEN-1029, 2026-12-01)
ROWS = {
    "3RDG FINAL PASSAGE": 30080,
    "CONCUR IN SA": 1440,
    "CONCUR ASMB AMEND": 440,
    "ADOPT GR": 40,
}


def test_passage_rows_before_and_after():
    before = sum(ROWS.values())
    after = sum(n for a, n in ROWS.items() if classify_motion("nj", a) == ["passage"])
    assert (before, after) == (32000, 30080 + 1440 + 440)


def test_governor_recommendations_are_not_passage():
    assert "passage" not in classify_motion("nj", "ADOPT GR")


def test_senate_concurrence_is_passage():
    """Ramon 2026-12-14: 'CONCUR ASMB AMEND' (11 stored, all Senate, all passed) counts as final passage."""
    assert classify_motion("nj", "CONCUR ASMB AMEND") == ["passage"]
    assert classify_motion("nj", "  concur asmb amend ") == ["passage"]
    # only that exact text
    assert classify_motion("nj", "CONCUR ASMB AMEND AND REFER") == []


def test_assembly_concurrence_is_passage():
    """OPEN-1637: 'CONCUR IN SA' is the Assembly's final passage vote on the bill (18 stored, all passed)."""
    assert classify_motion("nj", "CONCUR IN SA") == ["passage"]
    assert classify_motion("nj", "  concur in sa ") == ["passage"]
    # only that exact text: a longer wording is unseen, so unlabelled
    assert classify_motion("nj", "CONCUR IN SA AND REFER") == []


def test_override_is_passage():
    # not in the 2026 files; the scraper itself special-cases the text "OVERRIDE" (nj/bills.py, 54 / 27 vote thresholds)
    assert classify_motion("nj", "OVERRIDE") == ["passage"]


def test_unseen_chamber_action_is_never_passage():
    assert classify_motion("nj", "SOMETHING NEW") == []


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Reported favorably out of committee", ["committee-passage"]),
        ("Reported out of Senate committee with amendments", ["committee-passage"]),
        ("Reported out of Assembly committee as a substitute", ["committee-passage"]),
        ("Reported without recommendation", ["committee-passage"]),  # for Ramon
        (
            "Reported without recommendation out of Senate committee with amendments",
            ["committee-passage"],
        ),
        ("Not reported out of Assembly Committee with Amendments", []),
        ("Not reported out of Assembly Committee with Substitutes", []),
    ],
)
def test_committee_vote_texts(text, expected):
    assert classify_motion("nj", text) == expected


def test_every_committee_text_in_the_scraper_is_classified_not_passage():
    for text in NJBillScraper._com_vote_motions.values():
        assert classify_motion("nj", text) in (["committee-passage"], [])


def test_scraper_labels_each_vote_event_by_its_action(tmp_path):
    """One roll call per real action, through scrape_bills: no vote event but the final-passage-type ones is 'passage'."""
    actions = list(REAL_ACTIONS)
    scr = NJBillScraper(NewJersey(), str(tmp_path / "out"), strict_validation=False)
    os.makedirs(scr.datadir, exist_ok=True)
    scr.zipfile = _db_zip(len(actions))
    scr.initialize_committees(2026)

    def urlretrieve(url, *a, **kw):
        if url.endswith("/A2026.zip"):
            path = tmp_path / "A2026.zip"
            _vote_zip(path, "A2026", range(1, len(actions) + 1), 3)
            # rewrite the Action column: bill n gets the n-th real action
            import io
            import zipfile

            lines = zipfile.ZipFile(path).read("A2026.txt").decode().splitlines()
            out = [lines[0]]
            for line in lines[1:]:
                cells = line.split(",")
                n = int(cells[0][1:])
                cells[3] = actions[n - 1]
                out.append(",".join(cells))
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("A2026.txt", "\n".join(out) + "\n")
            return str(path), None
        raise scrapelib.HTTPError(
            type("R", (), {"status_code": 404, "url": url, "text": ""})()
        )

    scr.urlretrieve = urlretrieve
    votes = [o for o in scr.scrape_bills("222", 2026) if o._type == "vote_event"]
    assert len(votes) == len(actions)
    for v in votes:
        assert v.motion_classification == REAL_ACTIONS[v.motion_text], v.motion_text
