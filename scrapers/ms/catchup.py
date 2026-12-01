"""OPEN-1187: which Mississippi measures an incremental run reads, and what it remembers between runs.

billstatus.ls.state.ms.us/<year>/pdf/all_measures/allmsrs.xml lists every measure of the session with its last action
("03/17 Approved by Governor") and the link of its current document (HB0001SG.pdf: the suffix changes with the version).
One request names every measure, so a run compares each measure's (last action, document link) with the previous run's
and reads only the measures that are new or differ. The file also answers a conditional request (measured 2026-12-01:
If-None-Match with its ETag, or If-Modified-Since, gave 304 with no body), which says "nothing changed" in one request.

The snapshot is one small file in the cache directory, ms_catchup_<session>.json: the collector carries any
<source>_catchup_*.json between runs (cloud_collector._catchup_glob, OPEN-609), so nothing else is needed. It is written
after a whole run finished, so an interrupted run leaves the last good one. What the signal can miss: a change that
touches neither the last action nor the document link (a sponsor added with no action, a vote page corrected). The
manifest's periodic full walk (scrape.full_walk) is the backstop for that.
"""
import json
import os
import re

from openstates import settings


def snapshot_path(session):
    return os.path.join(
        settings.CACHE_DIR,
        "ms_catchup_{}.json".format(re.sub(r"[^A-Za-z0-9]", "", session)),
    )


def fingerprint(group):
    """What a measure's row says it is now: its last action and its current document link."""
    return [
        " ".join(group.xpath("string(ACTION)").split()),
        group.xpath("string(MEASURELINK)").strip(),
    ]


def load(session):
    """The previous run's {"etag", "complete", "measures": {id: fingerprint}}, or None when there is no usable one.
    An empty or damaged file is None, never "everything changed" or "nothing changed"."""
    try:
        with open(snapshot_path(session)) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("measures"), dict):
        return None
    return data if data["measures"] else None


def save(session, etag, measures, complete):
    """Write-then-rename, so an interrupted run cannot leave a half-written file the next run would trust."""
    path = snapshot_path(session)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "{}.{}.tmp".format(path, os.getpid())
    try:
        with open(tmp, "w") as fh:
            json.dump(
                {"etag": etag, "complete": complete, "measures": measures},
                fh,
                sort_keys=True,
            )
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def changed(previous, current):
    """The ids in `current` ({id: fingerprint}) that are new or differ from `previous`'s."""
    old = previous["measures"]
    return {i for i, fp in current.items() if old.get(i) != fp}
