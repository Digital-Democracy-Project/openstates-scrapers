"""OPEN-1013: South Carolina bill index URL for past sessions (no live requests).

The live scstatehouse.gov/sessphp/{h,s}intros.php always lists the CURRENT session, so a past
session must read a web.archive.org snapshot chosen by get_index_url's web_archive_ids.
The 2023-2024 and 2025-2026 ids come from the Wayback availability lookup of 2026-11-29, each
snapshot opened and checked. 2023-2024-lower uses an August 2024 snapshot: the November 2024 one lists no days.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from sc.bills import get_index_url  # noqa: E402

LIVE = "https://www.scstatehouse.gov/sessphp/{}intros.php"

ARCHIVED = [
    ("2017-2018", "lower", "h", "20181101144929"),
    ("2017-2018", "upper", "s", "20181101144422"),
    ("2019-2020", "lower", "h", "20201101155143"),
    ("2019-2020", "upper", "s", "20201101152857"),
    ("2021-2022", "lower", "h", "20221110101038"),
    ("2021-2022", "upper", "s", "20221110101352"),
    ("2023-2024", "lower", "h", "20240802195022"),
    ("2023-2024", "upper", "s", "20241012085424"),
    ("2025-2026", "lower", "h", "20261031164902"),
    ("2025-2026", "upper", "s", "20260814162254"),
]


@pytest.mark.parametrize("session,chamber,letter,snapshot", ARCHIVED)
def test_past_session_reads_the_archived_page(session, chamber, letter, snapshot):
    assert get_index_url(session, chamber, letter) == (
        f"https://web.archive.org/web/{snapshot}/{LIVE.format(letter)}"
    )


@pytest.mark.parametrize("chamber,letter", [("lower", "h"), ("upper", "s")])
def test_session_127_reads_the_live_page(chamber, letter):
    assert get_index_url("2027-2028", chamber, letter) == LIVE.format(letter)
