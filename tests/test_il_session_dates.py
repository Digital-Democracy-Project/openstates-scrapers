"""OPEN-1027: Illinois's 104th General Assembly runs to its constitutional end, 2027-01-12, not 2025-05-31.

The General Assembly is a two-year body: it convened 2025-01-08 and the 105th convenes in January 2027. Illinois votes
in this session run to 2026-05-29 (our own finding), so the old 2025-05-31 end date (the end of the first spring
session) put real votes after the session's end. The dates are the ones the upstream project carries.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from test_session_classification import _sessions  # noqa: E402

LATEST_104TH_VOTE = "2026-05-29"


def _session(identifier):
    [session] = [s for s in _sessions("il") if s["identifier"] == identifier]
    return session


def test_the_104th_general_assembly_runs_to_its_two_year_end():
    session = _session("104th")
    assert session["start_date"] == "2025-01-08"
    assert session["end_date"] == "2027-01-12"
    assert session["active"] is True


def test_the_104th_contains_the_votes_taken_in_its_second_year():
    session = _session("104th")
    assert session["start_date"] <= LATEST_104TH_VOTE <= session["end_date"]
