import logging
import time

import requests

from openstates.utils.cookie_provider import WafBlockDetected, matched_block_marker

_log = logging.getLogger("openstates")

# OPEN-1804: five of Montana's reads (session list, legislator sessions, legislators, organizations,
# standing committees) were a bare `requests.get(url).json()`. On 2026-12-23 one `Connection reset by peer`
# on the first of them ended the run after 62 s with nothing loaded. Same shape as New Jersey's
# read_session_list (OPEN-1799): 5 tries, waits 5, 10, 20, 40 s, a timeout on each try.
# (It lives here, not in mt/__init__.py, because __init__ imports bills.py and bills.py needs it.)
READ_ATTEMPTS = 5
READ_WAIT = 5
READ_WAIT_MAX = 60
# connect, read: a hung answer is one failed try, not a stuck run
READ_TIMEOUT = (15, 60)
# A block is never retried (OPEN-53: retrying makes it worse; the collector ends such a run with exit 90).
BLOCK_STATUSES = (403, 429)


def get_json_with_retry(url):
    """`requests.get(url).json()` with a retry on a connection error, a timeout or a body that is not JSON.
    Each failed try is logged; the wait doubles (capped); after the last try the ORIGINAL error is raised, so
    the run still fails honestly.

    A block is not a failed try: a 403 or 429, or a body that is a block page (core's matched_block_marker),
    stops the read at once with WafBlockDetected. Its text says "WAF block detected", the phrase the collector
    looks for to end the run with exit 90 (do not retry)."""
    for attempt in range(1, READ_ATTEMPTS + 1):
        try:
            response = requests.get(url, timeout=READ_TIMEOUT)
            marker = matched_block_marker(response.content)
            if response.status_code in BLOCK_STATUSES or marker:
                raise WafBlockDetected(
                    f"Montana read refused: HTTP {response.status_code} "
                    f"({'block page ' + repr(marker) if marker else 'status'}) for {url}: "
                    "WAF block detected, not retried"
                )
            return response.json()
        except requests.exceptions.RequestException as e:
            # requests' JSONDecodeError (an empty or non-JSON body) is a RequestException too
            _log.warning(
                f"MT read {url}: try {attempt}/{READ_ATTEMPTS} failed: {type(e).__name__}: {e}"
            )
            if attempt == READ_ATTEMPTS:
                raise
        time.sleep(min(READ_WAIT_MAX, READ_WAIT * 2 ** (attempt - 1)))
