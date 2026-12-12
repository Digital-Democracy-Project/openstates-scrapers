"""OPEN-1632: an Arkansas roll call is chamber passage only when the same chamber's history line of the
same date reads "Read the third time and passed|failed"; the result comes from that line, not the tally.

The tallies and history lines are the REAL 2025 values read from arkleg.state.ar.us by the prod agent
(ddp-open-states f1f25527, section 4): HB1889 Senate 2025-04-09 19-15-1 present, House 2025-04-02 51-31 (11 not
voting, 7 present); SB445 House 38-38 (11 not voting, 13 present), "Read the third time and failed." (House
2025-04-15), Senate "Read the third time and passed." 2025-03-20. The pages here are small fragments with that
structure, not saved copies; the history wording around those lines (and the vote-row motion text) is NOT
measured. No live read was made.
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ar  # noqa: E402
from ar.bills import ARBillScraper  # noqa: E402
from classify_motion import classify_motion  # noqa: E402
from openstates.scrape import VoteEvent  # noqa: E402


def vote_page(yeas, nays, nonvoting, present):
    return f"""<html><body><div id="bodyContent"><div><div>
<div><b>Yeas: {yeas}</b><b>Nays: {nays}</b><b>Non Voting: {nonvoting}</b><b>Present: {present}</b></div>
<div class="voteList"></div><div class="voteList"></div><div class="voteList"></div><div class="voteList"></div>
</div></div></div></body></html>"""


def row(when, motion, url):
    return f"""<div><div>row</div><div>{when}</div><div>{motion}</div><div><a href="{url}">vote</a></div></div>"""


def run(bill_no, session_row_type, rows, votes, actions):
    """rows: [(when, motion, url)]; votes: {url: html}; actions: [(chamber 'H'|'S', 'YYYY-MM-DD', text)]"""
    scraper = ARBillScraper(ar.Arkansas(), "/tmp/")
    scraper.bills = {}
    list_txt = f"H|B|{bill_no}|A bill|x|x|x|x|x|2025R\n"
    acts = "".join(
        f"x|H|B|{bill_no}|x|{d} 10:00:00.000|{text}|{ch}|x|x|2025R\n"
        for (ch, d, text) in actions
    )
    pages = {"LegislativeMeasures.txt": list_txt, "ChamberActions.txt": acts}
    scraper.get_utf_16_ftp_content = lambda name: pages[name]
    bill_page = (
        "<html><body><div id='tableDataWrapper'>"
        + "".join(row(*r) for r in rows)
        + "</div></body></html>"
    )

    def fake_get(url, **kwargs):
        return mock.Mock(text=votes[url] if url in votes else bill_page)

    scraper.get = fake_get
    with mock.patch.object(ARBillScraper, "scrape_chamber", return_value="lower"):
        out = list(scraper.scrape(session="2025", chamber="lower"))
    return [o for o in out if isinstance(o, VoteEvent)]


SEN = "https://www.arkleg.state.ar.us/Bills/Votes?id=1&chamber=Senate"
HOU = "https://www.arkleg.state.ar.us/Bills/Votes?id=2&chamber=House"
HOU2 = "https://www.arkleg.state.ar.us/Bills/Votes?id=3&chamber=House"


def test_hb1889_both_chambers_are_passage_with_history_result():
    votes = run(
        1889,
        "B",
        [
            ("04/09/2025 3:22:08 PM", "Read the third time and passed", SEN),
            ("04/02/2025 2:00:00 PM", "Read the third time and passed", HOU),
        ],
        {SEN: vote_page(19, 15, 0, 1), HOU: vote_page(51, 31, 11, 7)},
        [
            ("S", "2025-04-09", "Read the third time and passed."),
            ("H", "2025-04-02", "Read the third time and passed."),
        ],
    )
    assert [(v.motion_classification, v.result) for v in votes] == [
        (["passage"], "pass"),
        (["passage"], "pass"),
    ]


def test_sb445_house_38_38_is_passage_with_result_fail_from_history():
    # the tally alone (38 yeas, 38 nays) cannot say; the history line says failed
    votes = run(
        445,
        "B",
        [("04/15/2025 3:51:42 PM", "Read the third time and failed", HOU)],
        {HOU: vote_page(38, 38, 11, 13)},
        [
            ("S", "2025-03-20", "Read the third time and passed."),
            ("H", "2025-04-15", "Read the third time and failed."),
            ("H", "2025-04-15", "Died on House Calendar at Sine Die adjournment."),
        ],
    )
    assert [(v.motion_classification, v.result) for v in votes] == [
        (["passage"], "fail")
    ]


def test_result_comes_from_history_not_tally():
    # a tally that looks like a pass, a history line that says failed
    votes = run(
        445,
        "B",
        [("04/15/2025 3:51:42 PM", "x", HOU)],
        {HOU: vote_page(60, 10, 0, 0)},
        [("H", "2025-04-15", "Read the third time and failed.")],
    )
    assert votes[0].result == "fail"


def test_no_matching_history_line_leaves_the_vote_unlabelled():
    for actions in (
        [],  # no history at all
        [("S", "2025-04-02", "Read the third time and passed.")],  # other chamber
        [("H", "2025-04-03", "Read the third time and passed.")],  # other date
        [("H", "2025-04-02", "Amendment No. 1 read and adopted.")],  # other wording
    ):
        votes = run(
            1889,
            "B",
            [("04/02/2025 2:00:00 PM", "Read the third time and passed", HOU)],
            {HOU: vote_page(51, 31, 11, 7)},
            actions,
        )
        assert votes[0].motion_classification == [], actions


def test_amendment_vote_on_third_reading_day_is_not_passage():
    votes = run(
        1889,
        "B",
        [
            ("04/02/2025 1:00:00 PM", "Amendment No. 1 adopted", HOU2),
            ("04/02/2025 2:00:00 PM", "Read the third time and passed", HOU),
        ],
        {HOU2: vote_page(60, 20, 10, 5), HOU: vote_page(51, 31, 11, 7)},
        [("H", "2025-04-02", "Read the third time and passed.")],
    )
    by_motion = {v.motion_text: v.motion_classification for v in votes}
    assert by_motion == {
        "Amendment No. 1 adopted": [],
        "Read the third time and passed": ["passage"],
    }


def test_two_roll_calls_that_both_look_like_third_reading_stay_unlabelled():
    votes = run(
        1889,
        "B",
        [
            ("04/02/2025 1:00:00 PM", "Read the third time and passed", HOU2),
            ("04/02/2025 2:00:00 PM", "Read the third time and passed", HOU),
        ],
        {HOU2: vote_page(60, 20, 10, 5), HOU: vote_page(51, 31, 11, 7)},
        [("H", "2025-04-02", "Read the third time and passed.")],
    )
    assert [v.motion_classification for v in votes] == [[], []]


def test_veto_test_needs_both_words():
    # the old test `"override" and "veto" in motion` made any motion with "veto" an override
    votes = run(
        1889,
        "B",
        [
            ("04/02/2025 1:00:00 PM", "Motion to sustain the veto", HOU2),
            ("04/03/2025 1:00:00 PM", "Motion to override the veto", HOU),
        ],
        {HOU2: vote_page(1, 1, 0, 0), HOU: vote_page(2, 1, 0, 0)},
        [],
    )
    by_motion = {v.motion_text: v.motion_classification for v in votes}
    assert by_motion == {
        "Motion to sustain the veto": [],
        "Motion to override the veto": ["veto-override"],
    }


def test_ar_history_rule_texts():
    assert classify_motion("ar", "Read the third time and passed.") == ["passage"]
    assert classify_motion("ar", "Read the third time and failed.") == ["passage"]
    for t in (
        "Read the third time and passed, ordered engrossed",  # still starts right: passage
    ):
        assert classify_motion("ar", t) == ["passage"]
    for t in (
        "Read the second time and referred",
        "Died on House Calendar at Sine Die adjournment.",
        "Amendment No. 1 read and adopted.",
        "Returned by the Committee with the recommendation that it Do Pass",
        "",
    ):
        assert classify_motion("ar", t) == [], t
