import string
import os
import re
import math
import time
import logging
import functools
import contextlib
from collections import defaultdict
from urllib.parse import urlsplit

import requests

# from OpenSSL.SSL import SysCallError

# OPEN-1458: since 2026-12-01 the Senate API allows 10 requests a second and 4 in flight per key
# (this scraper is single-threaded, so only the rate matters). One request per 0.11 s stays under it.
MIN_REQUEST_INTERVAL = 0.11
# a 429 is waited out (Retry-After) and retried this many times before giving up
MAX_429_RETRIES = 5
# Retry-After is honoured up to this many seconds (missing or unreadable: DEFAULT_RETRY_AFTER)
MAX_RETRY_AFTER = 60
DEFAULT_RETRY_AFTER = 5
# a 5xx or a dropped connection is retried this many times, waiting 5, 10, 20, 40, 60, 60, 60, 60
# seconds (315 s in all; OPEN-1083: 3 retries / 35 s lost a 13-hour run to one network blip)
MAX_TRANSIENT_RETRIES = 8
TRANSIENT_WAIT = 5
MAX_TRANSIENT_WAIT = 60

# OPEN-1458: the API takes its key as a "key=" query parameter, and scrapelib (INFO), urllib3
# (DEBUG) and requests' own error texts all print the full URL, so the key must be cut out of
# every log record and error text, not only out of this client's own "API GET" line.
_KEY_PARAM = re.compile(r"([?&](?:api_?)?key=)[^&\s'\"]*", re.IGNORECASE)


def scrub(text):
    """Return text with the value of any key= query parameter (and the env key itself) removed."""
    text = _KEY_PARAM.sub(r"\1<key>", str(text))
    key = os.environ.get("NEW_YORK_API_KEY")
    return text.replace(key, "<key>") if key else text


_wrapped_factories = {}  # redacting factory -> the factory it wraps


def _redacting(inner):
    def factory(*args, **kwargs):
        record = inner(*args, **kwargs)
        # a record factory (not a Logger filter) because a logger's filter is skipped for records
        # of its child loggers (urllib3.connectionpool) and a handler filter would miss handlers
        # added later.
        try:
            record.msg = scrub(record.getMessage())
        except Exception:  # a malformed log call: keep what it said, still without the key
            record.msg = scrub(record.msg)
        record.args = ()
        if record.exc_info and record.exc_info[0] is not None:
            record.exc_text = scrub(
                logging.Formatter().formatException(record.exc_info)
            )
            record.exc_info = None
        return record

    _wrapped_factories[factory] = inner
    return factory


def install_log_redaction():
    """Cut the key out of every log record made from now on, wrapping whatever record factory is
    active. Safe to call again."""
    current = logging.getLogRecordFactory()
    if current not in _wrapped_factories:
        logging.setLogRecordFactory(_redacting(current))


def remove_log_redaction():
    current = logging.getLogRecordFactory()
    if current in _wrapped_factories:
        logging.setLogRecordFactory(_wrapped_factories.pop(current))


class BadAPIResponse(Exception):
    """
    Raised if the service returns a service code higher than 400,
    other than 429. Makes the response object available as exc.resp.
    """

    def __init__(self, resp, *args):
        super(BadAPIResponse, self).__init__(self, *args)
        self.resp = resp


def check_response(method):
    """
    Decorated functions will run, and if they come back with a 429
    and retry-after header, will wait and try again.
    """

    @functools.wraps(method)
    def wrapped(self, *args, **kwargs):
        response = method(self, *args, **kwargs)
        status = response.status_code

        retries = 0
        while status == 429 and retries < MAX_429_RETRIES:
            retries += 1
            self.handle_429(response, *args, **kwargs)
            response = method(self, *args, **kwargs)
            status = response.status_code

        if status >= 400:
            # OPEN-1458: the body of a 400 names the rejected parameter (e.g. full=true). Never the
            # URL (it carries the key), and the key is scrubbed from the body in case it is echoed.
            body = (response.text or "")[:500]
            key = getattr(self, "api_key", None)
            if key:
                body = body.replace(key, "<key>")
            msg = "Bad api response: HTTP %s %s" % (status, body)
            raise BadAPIResponse(response, msg)

        return response.json()

    return wrapped


class OpenLegislationAPIClient(object):
    """
    Client for interfacing with the NY Senate's Open Legislation API.
    http://legislation.nysenate.gov/static/docs/html/index.html
    """

    root = "https://legislation.nysenate.gov/api/3/"
    resources = dict(
        bills=("bills/{session_year}?limit={limit}&offset={offset}&sort={sort_order}"),
        bill=("bills/{session_year}/{bill_id}?summary={summary}&detail=" "{detail}"),
        bill_updates="bills/{session_year}/{bill_id}/updates?",
        updated_bills="bills/updates/{from_datetime}/{to_datetime}"
        "?summary={summary}&detail={detail}&limit={limit}&offset={offset}",
        committees=("committees/{session_year}/{chamber}?full={full}"),
        committee="committees/{session_year}/{chamber}/{committee_name}?",
        committee_history=(
            "committees/{session_year}/{chamber}/{committee_name}/history"
            "?limit={limit}&offset={offset}&full={full}&order={sort_order}"
        ),
        meetings=("agendas/meetings/{start}/{end}?limit=1000"),
        meeting=("agendas/{year}/{agenda_id}/{committee}?"),
        members=(
            "members/{session_year}?limit={limit}&offset={offset}&full={full}"
            "&sort={sort_order}"
        ),
        member="members/{session_year}/{member_id}?",
    )

    def _build_url(self, resource_name, **endpoint_format_args):
        # Add API key to arguments to be placed into method call.
        endpoint = self.resources[resource_name] + "&key={api_key}"
        endpoint_format_args["api_key"] = self.api_key

        # Insert argument values into endpoint string. This technique
        # defaults values in the endpoint string to blank if they are
        # not specified in the given keyword arguments.
        endpoint = string.Formatter().vformat(
            endpoint, (), defaultdict(str, **endpoint_format_args)
        )

        # Build complete URL.
        url = self.root + endpoint

        return url

    def __init__(self, scraper):
        self.scraper = scraper
        self.api_key = os.environ["NEW_YORK_API_KEY"]
        self._last_request = None
        install_log_redaction()

    def _pace(self):
        """Keep requests at most 10 a second (OPEN-1458)."""
        now = time.monotonic()
        if self._last_request is not None:
            wait = self._last_request + MIN_REQUEST_INTERVAL - now
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
        self._last_request = now

    @check_response
    def get(
        self, resource_name, requests_args=None, requests_kwargs=None, **url_format_args
    ):
        num_bad_packets_allowed = 10
        url = self._build_url(resource_name, **url_format_args)

        requests_args = requests_args or ()
        requests_kwargs = requests_kwargs or {}
        headers = requests_kwargs.get("headers", {})
        headers["Accept"] = "application/json"
        requests_kwargs["headers"] = headers

        # the URL carries the key: log it without
        args = (url.replace(self.api_key, "<key>"), requests_args, requests_kwargs)
        self.scraper.info("API GET: %r, %r, %r" % args)
        response = None
        tries = 0
        while response is None and tries < num_bad_packets_allowed:
            response = self._request(url, requests_args, requests_kwargs)
        return response

    @contextlib.contextmanager
    def _statuses_handled_here(self):
        """scrapelib would raise on a 400/429 (naming the URL, so the key) and retry it itself,
        unpaced; here a response comes back as it is and check_response decides."""
        scraper = self.scraper
        saved = (scraper.raise_errors, scraper.retry_attempts)
        scraper.raise_errors, scraper.retry_attempts = False, 0
        try:
            yield
        finally:
            scraper.raise_errors, scraper.retry_attempts = saved

    def _request(self, url, requests_args, requests_kwargs):
        """One request, retrying a 5xx or a dropped connection a few times; every error leaving
        here is scrubbed of the key (raised from None: no chained error carries the URL)."""
        for attempt in range(MAX_TRANSIENT_RETRIES + 1):
            self._pace()
            problem = None
            try:
                with self._statuses_handled_here():
                    response = self.scraper.get(url, *requests_args, **requests_kwargs)
            except requests.RequestException as exc:
                response = getattr(exc, "response", None)  # scrapelib.HTTPError has one
                if response is None:
                    problem = "%s: %s" % (type(exc).__name__, scrub(exc))
            if response is not None and response.status_code < 500:
                return response
            if attempt < MAX_TRANSIENT_RETRIES:
                wait = min(TRANSIENT_WAIT * 2**attempt, MAX_TRANSIENT_WAIT)
                what = (
                    problem.split(":")[0]
                    if problem
                    else "HTTP %s" % response.status_code
                )
                # the path only: the query string carries the key
                where = urlsplit(url).path.split("/api/3/")[-1]
                self.scraper.warning(
                    "NY API: %s on %s, retry %d of %d in %d s"
                    % (what, where, attempt + 1, MAX_TRANSIENT_RETRIES, wait)
                )
                time.sleep(wait)
        if response is None:
            raise BadAPIResponse(None, "API request failed: %s" % problem) from None
        return response  # a 5xx: check_response raises it

    def unpaginate(self, result):
        for data in result["items"]:
            yield data
        while True:
            if "nextLink" in result:
                url = result["nextLink"]
                self.scraper.info("API GET next page: {}".format(url))
                result = self.get_relurl(url)
                if not result["items"]:
                    return
                for data in result["items"]:
                    yield data
            else:
                return

    def handle_429(self, resp, *args, **kwargs):
        """
        According to the docs:

        'If the rate limit is exceeded, we will respond with a HTTP 429 Too Many
        Requests response code and a body that details the reason for the rate
        limiter kicking in. Further, the response will have a Retry-After
        header that tells you for how many seconds to sleep before retrying.
        You should anticipate this in your API client for the smoothest user
        experience.'
        """
        try:
            seconds = float(resp.headers["retry-after"])
        except (KeyError, ValueError):
            seconds = DEFAULT_RETRY_AFTER
        if not math.isfinite(seconds):
            seconds = DEFAULT_RETRY_AFTER
        seconds = min(max(seconds, 1), MAX_RETRY_AFTER)
        self.scraper.info(
            "Got a 429: Sleeping %s seconds per retry-after header." % seconds
        )
        time.sleep(seconds)
