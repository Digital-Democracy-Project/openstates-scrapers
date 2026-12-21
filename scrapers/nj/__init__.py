import logging
import time

import requests

from utils import checked_requests
from openstates.scrape import State
from openstates.utils.cookie_provider import WafBlockDetected, matched_block_marker
from .bills import NJBillScraper
from .events import NJEventScraper
from .bills_web import NJBillScraper as NJBillWebScraper
from .events_web import NJEventScraper as NJEventWebScraper

_log = logging.getLogger("openstates")

# OPEN-1799: the session list is the run's first request. On 2026-12-21 (13:01 UTC) the site answered it
# with an empty body and the run died in 19 s on a JSONDecodeError; the same address answered valid JSON
# at 14:10 UTC. Read it through a retry: 5 tries, waits 5, 10, 20, 40 s (doubling, never above 60 s).
SESSION_LIST_URL = "https://www.njleg.state.nj.us/api/downloads/sessions"
SESSION_LIST_ATTEMPTS = 5
SESSION_LIST_WAIT = 5
SESSION_LIST_WAIT_MAX = 60
# connect, read: a hung answer is one failed try, not a stuck run
SESSION_LIST_TIMEOUT = (15, 60)
# A block is never retried (OPEN-53: retrying makes it worse; the collector ends such a run with exit 90).
SESSION_LIST_BLOCK_STATUSES = (403, 429)


def read_session_list():
    """The session list's `display` strings. A connect error or timeout, a status other than 200, an
    empty or non-JSON body, or JSON that is not a non-empty list of objects with a `display` string is one failed
    try: logged with the status and the first 80 characters of the body, then retried after a capped,
    doubling wait. RuntimeError after the last try.

    A block is not a failed try: a 403 or 429, or a body that is a block page (core's matched_block_marker, the
    detector Michigan uses), stops the read at once with WafBlockDetected. Its text says "WAF block detected",
    the phrase import-summary.sh's scrape_output_shows_unreachable_site() looks for, which is how the collector
    ends the run with exit 90 (do not retry) and ddp-sync classifies it as waf_block."""
    reason = ""
    for attempt in range(1, SESSION_LIST_ATTEMPTS + 1):
        status, body = None, ""
        try:
            response = checked_requests.get(
                SESSION_LIST_URL, timeout=SESSION_LIST_TIMEOUT
            )
            status, body = response.status_code, response.text[:80]
            marker = matched_block_marker(response.content)
            if status in SESSION_LIST_BLOCK_STATUSES or marker:
                raise WafBlockDetected(
                    f"New Jersey session list refused: HTTP {status} "
                    f"({'block page ' + repr(marker) if marker else 'status'}): "
                    "WAF block detected, not retried"
                )
            if status != 200:
                reason = f"HTTP {status}"
            else:
                sessions = response.json()
                if (
                    isinstance(sessions, list)
                    and sessions
                    and all(
                        isinstance(s, dict)
                        and isinstance(s.get("display"), str)
                        and s["display"]
                        for s in sessions
                    )
                ):
                    return [s["display"] for s in sessions]
                reason = "JSON is not a non-empty list of objects with a display name"
        except ValueError as e:  # a body that is not JSON (requests' JSONDecodeError is both)
            reason = f"body is not JSON ({type(e).__name__})"
        except requests.exceptions.RequestException as e:
            reason = f"{type(e).__name__}: {e}"
        _log.warning(
            f"NJ session list: try {attempt}/{SESSION_LIST_ATTEMPTS} failed: {reason}, "
            f"status {status}, body starts {body!r}"
        )
        if attempt < SESSION_LIST_ATTEMPTS:
            time.sleep(
                min(SESSION_LIST_WAIT_MAX, SESSION_LIST_WAIT * 2 ** (attempt - 1))
            )
    raise RuntimeError(
        f"NJ session list: {SESSION_LIST_ATTEMPTS} tries failed, last: {reason}"
    )


# don't retry- if a file isn't on FTP just let it go
settings = dict(SCRAPELIB_RETRY_ATTEMPTS=0)


class NewJersey(State):
    scrapers = {
        "bills": NJBillScraper,
        "bills_web": NJBillWebScraper,
        "events": NJEventScraper,
        "events_web": NJEventWebScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2008-2009 Session",
            "identifier": "213",
            "classification": "primary",
            "name": "2008-2009 Regular Session",
            "start_date": "2008-01-12",
            "end_date": "2010-01-10",
        },
        {
            "_scraped_name": "2010-2011 Session",
            "identifier": "214",
            "classification": "primary",
            "name": "2010-2011 Regular Session",
            "start_date": "2010-01-12",
            "end_date": "2012-01-09",
        },
        {
            "_scraped_name": "2012-2013 Session",
            "identifier": "215",
            "classification": "primary",
            "name": "2012-2013 Regular Session",
            "start_date": "2012-01-10",
            "end_date": "2014-01-13",
        },
        {
            "_scraped_name": "2014-2015 Session",
            "identifier": "216",
            "classification": "primary",
            "name": "2014-2015 Regular Session",
            "start_date": "2014-01-15",
            "end_date": "2016-01-11",
        },
        {
            "_scraped_name": "2016-2017 Session",
            "identifier": "217",
            "classification": "primary",
            "name": "2016-2017 Regular Session",
            "start_date": "2016-01-12",
            "end_date": "2018-01-09",
        },
        {
            "_scraped_name": "2018-2019 Session",
            "identifier": "218",
            "classification": "primary",
            "name": "2018-2019 Regular Session",
            "start_date": "2018-01-09",
            "end_date": "2020-01-14",
        },
        {
            "_scraped_name": "2020-2021 Session",
            "identifier": "219",
            "classification": "primary",
            "name": "2020-2021 Regular Session",
            "start_date": "2020-01-14",
            "end_date": "2022-01-11",
            "active": False,
        },
        {
            "_scraped_name": "2022-2023 Session",
            "identifier": "220",
            "classification": "primary",
            "name": "2022-2023 Regular Session",
            "start_date": "2022-01-11",
            "end_date": "2023-12-31",
            "active": False,
        },
        {
            "_scraped_name": "2024-2025 Session",
            "identifier": "221",
            "classification": "primary",
            "name": "2024-2025 Regular Session",
            "start_date": "2024-01-09",
            "end_date": "2025-12-31",
            "active": False,
        },
        {
            "_scraped_name": "2026-2027 Session",
            "identifier": "222",
            "classification": "primary",
            "name": "2026-2027 Regular Session",
            "start_date": "2026-01-13",
            "end_date": "2027-12-31",
            "active": True,
        },
    ]
    ignored_scraped_sessions = [
        "2006-2007 Session",
        "2004-2005 Session",
        "2002-2003 Session",
        "2000-2001 Session",
        "1998-1999 Session",
        "1996-1997 Session",
    ]

    def get_session_list(self):
        return read_session_list()
