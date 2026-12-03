"""OPEN-1156: the 32nd and 34th Legislatures no longer end at their first year's close.

It was stored as ending 2025-05-21 (the first year only), but the probe sample (dev-probe-ak-20261201-v110-100, prod note
52bd3b6 and a241125) has House votes dated 2026-05-16 and 2026-05-20 and the second regular session convened 2026-01-20
(akleg.gov's 2026 session calendar, prod note 8e7d134). The importer reads a session's end to match members, so a member
who started after it (Garret Nelson, 2025-12-30) was excluded. The new ends are the legislature's last adjournments (sources
on OPEN-1156). Every other session is as it was (tests/fixtures/ak_open1156).
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ak  # noqa: E402

with open(
    os.path.join(
        os.path.dirname(__file__), "fixtures", "ak_open1156", "sessions_before.json"
    )
) as fh:
    BEFORE = {s["identifier"]: s for s in json.load(fh)}
NOW = {s["identifier"]: s for s in ak.Alaska.legislative_sessions}


def fields(s):
    return {
        k: s.get(k)
        for k in (
            "identifier",
            "name",
            "start_date",
            "end_date",
            "active",
            "classification",
        )
    }


def test_the_34th_ends_on_its_last_adjournment_after_every_vote_the_sample_shows():
    end = NOW["34"]["end_date"]
    assert end == "2026-08-25"  # the 30th day of the fourth special session of 2026
    for seen in (
        "2025-05-20",
        "2026-01-20",
        "2026-05-20",
        "2026-06-19",
    ):  # 1st session ends; 2nd convenes; 2nd ends; last vote
        assert seen <= end


def test_the_32nd_ends_with_its_second_regular_session_not_its_first():
    assert BEFORE["32"]["end_date"] == "2021-04-19"
    assert NOW["32"]["end_date"] == "2022-05-18"
    assert NOW["32"]["start_date"] == BEFORE["32"]["start_date"] == "2021-01-19"
    assert NOW["32"]["end_date"] < NOW["33"]["start_date"]


def test_the_34th_start_and_flags_are_unchanged():
    before, now = BEFORE["34"], NOW["34"]
    assert (
        before["end_date"] == "2025-05-21"
    )  # the saved before-state is the one this ticket found
    assert now["start_date"] == before["start_date"] == "2025-01-21"
    # OPEN-1218: the 34th stays active until the 35th starts (2027-01-19), then it is not
    assert (
        now["active"] is (not ak.SESSION_35_STARTED)
        and now["classification"] == "primary"
    )


def test_every_other_session_is_exactly_as_it_was():
    # OPEN-1218 adds the 35th Legislature (2027-2028); nothing else was added or removed
    assert set(NOW) - {"35"} == set(BEFORE)
    for ident in BEFORE:
        if ident not in ("32", "34"):
            assert fields(NOW[ident]) == fields(BEFORE[ident]), ident


def test_the_session_dates_do_not_overlap_or_run_backwards():
    spans = sorted(
        (s["start_date"], s["end_date"], s["identifier"]) for s in NOW.values()
    )
    for start, end, ident in spans:
        assert start <= end, ident
    for (_, end_a, a), (start_b, _, b) in zip(spans, spans[1:]):
        assert end_a < start_b, (a, b)
