"""OPEN-986 follow-up from the 100-bill sample (prod, reply 955210a and c9c53ea): a journal page header glued onto a voter name, "St." split
from "St. Clair", and roll calls with the same tally on one page told apart by the action's named anchor ("#AM1").

REAL evidence in tests/fixtures/ak_open986/ (the three saved pages): the page header's markup, the `<a name=AM1></a>` anchor and where it sits
before its roll call. What the real pages do NOT show, and what is built from prod's description of the sample instead: a page header inside a
list, the "St. Clair" split, and two same-tally amendments on one page. Said plainly on the PR."""
import datetime
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402

from ak import bills as ak  # noqa: E402
from ak.bills import AKBillScraper, LAST_NAME, parse_journal_roll_calls  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "ak_open986")


def real(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


H1017 = "page_basis-Journal-Pages-34-Chamber-H-Bill-HB10-Page-01017.html"
H1046 = "page_basis-Journal-Pages-34-Chamber-H-Bill-HB10-Page-01046.html"


def page_header(date="2025-03-10", page="0319"):
    # the real header's markup (page 1017: <B>2025-05-05    House Journal    <a name='1017'></a>Page 1017</B>)
    return f"<B>{date}                     House Journal                      <a name='{page}'></a>Page {page}</B>"


def block(
    y,
    n,
    e,
    a,
    yeas,
    nays,
    narrative="And so the bill passed the House.",
    before="",
    excused="",
):
    lists = f"Yeas: {yeas}\nNays: {nays}" + (f"\nExcused: {excused}" if excused else "")
    return f"{before}<B>YEAS: {y} NAYS: {n} EXCUSED: {e} ABSENT: {a} </B>\n{lists} {narrative}"


def page(*parts):
    return "<html><body><pre>" + "\n".join(parts) + "</pre></body></html>"


# ── the real pages ───────────────────────────────────────────────────────────────────────


def test_the_real_pages_carry_the_amendment_anchor_before_its_roll_call_and_no_page_header_is_left_in_the_text():
    text, anchors = ak._flatten(real(H1017))
    named = dict(anchors)
    assert (
        "AM1" in named and text.find("YEAS:") > named["AM1"]
    )  # offered at the anchor, voted on after it
    assert not ak.JOURNAL_PAGE_HEADER.search(
        text
    )  # the page header "2025-05-05 House Journal Page 1017" is taken out
    (call,) = parse_journal_roll_calls(real(H1017))
    assert "AM1" in call["anchors"] and call["counts"]["yes"] == 34


def test_the_real_pages_names_are_unchanged_by_the_header_removal():
    # the byte-exact pages already parsed to complete lists (test_ak_journal_votes_real_pages.py): the header removal must not touch them
    for name, expected in ((H1017, [(34, 6)]), (H1046, [(23, 17), (31, 9)])):
        calls = parse_journal_roll_calls(real(name))
        assert [(c["counts"]["yes"], c["counts"]["no"]) for c in calls] == expected
        assert all(c["voters"] is not None for c in calls)


# ── a page header inside a list ──────────────────────────────────────────────────────────


def test_a_page_header_between_two_names_is_not_part_of_either():
    yeas = f"Burke, Stutes, {page_header('2025-03-10', '0319')} Schrage, Tilton"
    (call,) = parse_journal_roll_calls(page(block(4, 1, 0, 0, yeas, "Vance")))
    assert call["voters"]["yes"] == ["Burke", "Stutes", "Schrage", "Tilton"]


def test_a_page_header_right_after_the_last_name_of_a_list_is_dropped():
    # "Stutes 2025-03-10 House Journal Page 0319" glued on: the list ends at the page break, the next list's label follows the header
    yeas = f"Burke, Stutes {page_header('2025-03-10', '0319')}"
    (call,) = parse_journal_roll_calls(page(block(2, 1, 0, 0, yeas, "Vance")))
    assert call["voters"]["yes"] == ["Burke", "Stutes"]


def test_a_page_header_before_a_name_after_a_comma_is_dropped():
    yeas = f"Burke, {page_header('2026-05-16', '2680')} Schrage, Tilton, Vance"
    (call,) = parse_journal_roll_calls(page(block(4, 1, 0, 0, yeas, "Allard")))
    assert call["voters"]["yes"] == ["Burke", "Schrage", "Tilton", "Vance"]


def test_a_page_header_inside_the_last_list_before_the_narrative():
    yeas = "Burke, Stutes, Vance, Tilton"
    nays = f"Allard, Costello, {page_header('2025-03-10', '0319')} Dibert"
    (call,) = parse_journal_roll_calls(page(block(4, 3, 0, 0, yeas, nays)))
    assert call["voters"]["no"] == ["Allard", "Costello", "Dibert"]


# ── "St. Clair" ──────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text,name",
    [
        ("St. Clair And so the bill passed.", "St. Clair"),
        ("Stutes And so the bill passed.", "Stutes"),
        ("Van Dyke passed the House.", "Van Dyke"),
        ("Tilton and so, HB 10 passed", "Tilton"),
    ],
)
def test_the_last_name_of_the_last_list_keeps_a_particle_and_loses_the_narrative(
    text, name
):
    assert LAST_NAME.match(text).group(0) == name


def test_st_clair_is_one_name_in_the_middle_and_at_the_end_of_a_list():
    yeas = "Burke, St. Clair, Stutes"
    (call,) = parse_journal_roll_calls(
        page(block(3, 2, 0, 0, yeas, "Allard, St. Clair"))
    )
    assert call["voters"]["yes"] == ["Burke", "St. Clair", "Stutes"]
    assert call["voters"]["no"] == ["Allard", "St. Clair"]


def test_st_clair_split_by_a_page_break_is_whole_again():
    yeas = f"Burke, St. {page_header('2025-03-10', '0319')} Clair, Stutes"
    (call,) = parse_journal_roll_calls(page(block(3, 1, 0, 0, yeas, "Allard")))
    assert call["voters"]["yes"] == ["Burke", "St. Clair", "Stutes"]


# ── same-tally amendments on one page ────────────────────────────────────────────────────

URL = "https://www.akleg.gov/basis/Journal/Pages/34?Chamber=H&Bill=HB13&Page=01122"


def two_amendments():
    first = block(
        3,
        2,
        1,
        0,
        "Adams, Archer, Austin",
        "Baker, Brown",
        "The amendment failed.",
        excused="Evans",
        before="Amendment No. 3 was offered <a name=AM3></a> by Representative X:\n",
    )
    second = block(
        3,
        2,
        1,
        0,
        "Carter, Clark, Cole",
        "Davis, Dunn",
        "The amendment failed.",
        excused="Ellis",
        before="Amendment No. 4 was offered <a name=AM4></a> by Representative Y:\n",
    )
    return page(first, second)


def scraper():
    s = AKBillScraper.__new__(AKBillScraper)
    s._journal_pages, s.calls, s.warnings = {}, [], []
    s.warning = lambda message, *a: s.warnings.append(message % a)
    return s


def vote(s, html, fragment, action="(H) AM NO 3 FAILED Y3 N2 E1 Evans #"):
    s.get = lambda u, *a, **k: (s.calls.append(u), type("R", (), {"text": html})())[1]
    bill = Bill("HB 13", legislative_session="34", title="t")
    (v,) = list(
        s.parse_vote(
            bill, "", action, "lower", datetime.datetime(2025, 5, 10), URL + fragment
        )
    )
    return v


def names(v):
    return sorted(x["voter_name"] for x in v.votes)


def test_the_named_anchor_picks_the_roll_call_after_it_when_two_have_the_same_tally():
    s = scraper()
    assert names(vote(s, two_amendments(), "#AM3")) == [
        "Adams",
        "Archer",
        "Austin",
        "Baker",
        "Brown",
        "Evans",
    ]
    assert names(
        vote(s, two_amendments(), "#AM4", "(H) AM NO 4 FAILED Y3 N2 E1 Evans #")
    ) == ["Carter", "Clark", "Cole", "Davis", "Dunn", "Ellis"]


def test_a_page_number_fragment_or_no_fragment_cannot_tell_them_apart_and_stays_counts_only():
    for fragment in ("#1122", ""):
        s = scraper()
        assert vote(s, two_amendments(), fragment).votes == []
        assert any("not told apart" in w for w in s.warnings)


def test_an_anchor_whose_roll_call_has_other_numbers_stays_counts_only():
    s = scraper()
    assert (
        vote(s, two_amendments(), "#AM3", "(H) AM NO 3 FAILED Y9 N9 E1 Evans #").votes
        == []
    )
    assert any("no roll call" in w for w in s.warnings)


def test_an_unknown_anchor_falls_back_to_the_tally_and_then_to_counts_only():
    s = scraper()
    assert vote(s, two_amendments(), "#AM9").votes == []


def test_each_page_is_asked_for_once_however_many_amendments_point_at_it():
    s = scraper()
    vote(s, two_amendments(), "#AM3")
    vote(s, two_amendments(), "#AM4", "(H) AM NO 4 FAILED Y3 N2 E1 Evans #")
    assert s.calls == [URL]  # no #fragment, once


def test_an_amendment_on_a_page_of_its_own_still_works_by_its_tally():
    one = page(
        block(
            3,
            2,
            1,
            0,
            "Adams, Archer, Austin",
            "Baker, Brown",
            excused="Evans",
            before="Amendment No. 1 was offered <a name=AM1></a> by X:\n",
        )
    )
    assert names(
        vote(scraper(), one, "#AM1", "(H) AM NO 1 FAILED Y3 N2 E1 Evans #")
    ) == [
        "Adams",
        "Archer",
        "Austin",
        "Baker",
        "Brown",
        "Evans",
    ]


def test_anchors_after_several_page_headers_still_point_at_their_own_roll_call():
    # two page headers before the amendments: every removed span must be taken off the anchors that come after it
    body = page(
        page_header("2025-03-10", "0319"),
        page_header("2025-03-10", "0320"),
        two_amendments()
        .replace("<html><body><pre>", "")
        .replace("</pre></body></html>", ""),
    )
    calls = parse_journal_roll_calls(body)
    assert [[a for a in c["anchors"] if a.startswith("AM")] for c in calls] == [
        ["AM3"],
        ["AM4"],
    ]
    assert calls[1]["voters"]["yes"] == ["Carter", "Clark", "Cole"]


# ── tight anchors: the anchor right before its YEAS line, with page headers before it (Review Tickets, OPEN-986 comment 25895) ──


def tight(n, names, header_before=0, anchor="AM"):
    # "<a name=AMn></a>" directly followed by the roll call, optionally behind page headers
    heads = "\n".join(
        page_header("2025-03-10", f"03{19 + i}") for i in range(header_before)
    )
    return (
        heads
        + f"<a name={anchor}{n}></a><B>YEAS: 1 NAYS: 1 EXCUSED: 0 ABSENT: 0 </B>\n"
        + f"Yeas: {names[0]}\nNays: {names[1]} The amendment failed."
    )


def named(calls):
    return [[a for a in c["anchors"] if a.startswith("AM")] for c in calls]


def test_a_tight_anchor_after_a_page_header_stays_on_its_own_roll_call():
    body = page(
        tight(1, ("Adams", "Baker"), header_before=1), tight(2, ("Carter", "Davis"))
    )
    assert named(parse_journal_roll_calls(body)) == [["AM1"], ["AM2"]]


@pytest.mark.parametrize("before_first", [0, 1, 2, 3])
@pytest.mark.parametrize("between", [0, 1, 2, 3])
def test_a_tight_anchor_is_right_however_many_headers_precede_it(before_first, between):
    body = page(
        tight(1, ("Adams", "Baker"), header_before=before_first),
        tight(2, ("Carter", "Davis"), header_before=between),
        tight(3, ("Evans", "Foster"), header_before=between),
    )
    calls = parse_journal_roll_calls(body)
    assert named(calls) == [["AM1"], ["AM2"], ["AM3"]]
    assert [c["voters"]["yes"] for c in calls] == [["Adams"], ["Carter"], ["Evans"]]


def test_an_anchor_that_has_text_of_its_own_sits_where_it_opens():
    body = page(
        "Amendment <a name=AM1>No. 1</a> was offered. <a name=AM2><span>No. 2</span></a> too.\n"
        "<B>YEAS: 1 NAYS: 1 EXCUSED: 0 ABSENT: 0 </B>\nYeas: Adams\nNays: Baker The amendment failed."
    )
    text, anchors = ak._flatten(body)
    assert dict(anchors) == {"AM1": text.index("No. 1"), "AM2": text.index("No. 2")}
