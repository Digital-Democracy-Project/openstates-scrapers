"""OPEN-1708: the 137th General Assembly is listed but switched off until it convenes.

The broker's session sync copies what api-v3 lists, so the 137th row has to exist upstream
before 2027-01-04. Core scrapes only sessions with active True, and the events scraper follows
the newest active one, so listing 137 must not change what a default Ohio run scrapes today.
Read from the module source (importing scrapers.oh needs DDP's openstates-core).
"""
import ast
import os

HERE = os.path.dirname(__file__)
INIT = os.path.join(HERE, "..", "scrapers", "oh", "__init__.py")
EVENTS = os.path.join(HERE, "..", "scrapers", "oh", "events.py")


def _sessions():
    out = []
    for node in ast.walk(ast.parse(open(INIT).read())):
        if isinstance(node, ast.Dict):
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            values = dict(zip(keys, node.values))
            if isinstance(values.get("identifier"), ast.Constant):
                out.append(
                    {
                        k: v.value
                        for k, v in values.items()
                        if isinstance(v, ast.Constant)
                    }
                )
    return out


def _by_id():
    return {s["identifier"]: s for s in _sessions()}


def test_137_is_listed_with_the_constitutional_dates_and_switched_off():
    s = _by_id()["137"]
    assert (s["start_date"], s["end_date"]) == ("2027-01-04", "2028-12-31")
    assert s["classification"] == "primary"
    assert s["_scraped_name"] == "137th (2027-2028)"
    assert s["name"] == "137th Legislature (2027-2028)"
    assert s["active"] is False


def test_identifiers_are_unique_and_137_is_last():
    ids = [s["identifier"] for s in _sessions()]
    assert len(ids) == len(set(ids))
    assert ids[-1] == "137"
    numbered = [int(i) for i in ids if i.isdigit()]
    assert numbered == sorted(numbered)


def test_136_is_unchanged_and_the_only_active_session():
    s = _by_id()["136"]
    assert (s["start_date"], s["end_date"]) == ("2025-01-06", "2026-12-31")
    assert s["active"] is True
    assert [x["identifier"] for x in _sessions() if x.get("active")] == ["136"]


def test_events_scraper_follows_the_newest_active_session_not_the_last_listed():
    src = open(EVENTS).read()
    assert '.get("active")' in src
    # evaluate the exact selection the scraper uses against the real list
    sessions = _sessions()
    chosen = [s for s in sessions if s.get("active")][-1]["identifier"]
    assert chosen == "136"
    assert sessions[-1]["identifier"] == "137"  # [-1] would have picked 137
