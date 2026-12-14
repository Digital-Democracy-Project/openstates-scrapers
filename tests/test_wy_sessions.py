"""OPEN-1692: Wyoming's 2027 General Session is active now (wyoleg.gov/Legislation/2027 lists 53 numbered bills).

os-update scrapes exactly the sessions whose `active` flag is true. The 2027 row's start_date (2027-01-12) and
end_date stay as OPEN-1266 sourced them, because api-v3 ("not started") and the broker's auto-poll read the dates.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import wy  # noqa: E402
from openstates.cli.update import check_session_list  # noqa: E402


def _by_id():
    return {s["identifier"]: s for s in wy.Wyoming.legislative_sessions}


def test_2027_is_active_and_keeps_its_dates():
    row = _by_id()["2027"]
    assert row["active"] is True
    assert row["classification"] == "primary"
    assert (row["start_date"], row["end_date"]) == ("2027-01-12", "2027-03-10")


def test_only_2026_and_2027_are_active():
    on = {k for k, v in _by_id().items() if v.get("active")}
    assert on == {"2026", "2027"}
    assert _by_id()["2026"]["end_date"] == "2026-03-11"


def test_session_check_returns_both_current_sessions():
    assert check_session_list(wy.Wyoming()) == {"2026", "2027"}
