"""OPEN-1324: the weekly scrape (no session given) takes every session marked active, so Florida and Virginia must have
exactly one active session each, 2027. Virginia's 2026 1st Special Session ended 2026-05-01 and was still marked active.

The session lists are read from each __init__.py's source (importing the packages needs DDP's openstates-core, which this
test image lacks), the same way tests/test_2027_session_dates.py does."""
import ast
import os

import pytest

SCRAPERS = os.path.join(os.path.dirname(__file__), "..", "scrapers")


def _sessions(state):
    tree = ast.parse(open(os.path.join(SCRAPERS, state, "__init__.py")).read())
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            values = dict(zip(keys, node.values))
            if (
                isinstance(values.get("identifier"), ast.Constant)
                and "active" in values
            ):
                found.append(
                    {
                        k: v.value
                        for k, v in values.items()
                        if isinstance(v, ast.Constant)
                    }
                )
    return found


@pytest.mark.parametrize("state", ["fl", "va"])
def test_only_the_2027_session_is_active(state):
    assert {s["identifier"] for s in _sessions(state) if s["active"]} == {"2027"}


def test_virginias_2026_special_session_is_kept_with_its_dates_just_not_active():
    """Nothing is removed or re-dated: only the flag changes (stored bills are never deleted by it)."""
    special = {s["identifier"]: s for s in _sessions("va")}["2026S1"]
    assert (special["classification"], special["start_date"], special["end_date"]) == (
        "special",
        "2026-04-23",
        "2026-05-01",
    )
    assert special["active"] is False


def test_every_session_the_two_states_had_is_still_listed():
    assert {"2026", "2026S1", "2027"} <= {s["identifier"] for s in _sessions("va")}
    assert {"2026", "2026D", "2026E", "2026F", "2027"} <= {
        s["identifier"] for s in _sessions("fl")
    }
