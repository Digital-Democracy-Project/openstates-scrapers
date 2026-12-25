import dateutil
import json
import os
import re
import lxml.html
import requests
import scrapelib
import collections
import typing
from urllib.parse import parse_qs, urlparse
from datetime import date
from utils.media import get_media_type

from openstates import settings
from openstates.exceptions import ScrapeError
from openstates.scrape import Scraper, Bill, VoteEvent
from openstates.utils.cookie_provider import (
    WafBlockDetected,
    content_matches_fake_404_block,
    matched_block_marker,
)
from openstates.utils.ddp_manifest import manifest_value
from openstates.utils.mi_cookies import MI_COOKIE_PROVIDER
from classify_motion import classify_motion
from ._waf_circuit_breaker import MIWafCircuitBreakerMixin

_categorizers = {
    "approved by governor with line item(s) vetoed": "executive-veto-line-item",
    "read a first time": "reading-1",
    "read a second time": "reading-2",
    "read a third time": "reading-3",
    "introduced by": "introduction",
    "passed": "passage",
    "referred to committee": "referral-committee",
    "reported": "committee-passage",
    "received": "introduction",
    "presented to governor": "executive-receipt",
    "presented to the governor": "executive-receipt",
    "approved by governor": "executive-signature",
    "approved by the governor": "executive-signature",
    "adopted": "passage",
    "amendment(s) adopted": "amendment-passage",
    "amendment(s) defeated": "amendment-failure",
    "vetoed by governor": "executive-veto",
}
BASE_URL = "https://legislature.mi.gov"
# legislature.mi.gov's WAF blocks a generic/bare User-Agent (found 2026-07-28, via
# ddp-open-states's bill-document archive step -- see that repo's PLAN-bill-document-
# provenance.md). OPEN-23: a *hardcoded* User-Agent here was itself a bug -- it claimed to
# be Firefox on Linux while the cookies it rode along with were minted by a real headless
# Chromium (MI_COOKIE_PROVIDER's Playwright warm-up), a three-way identity mismatch bot
# mitigation is built to flag. Every request that reuses the cached cookie pair now sources
# its User-Agent from mi_waf_get()'s do_request parameter -- the real UA MI_COOKIE_PROVIDER
# captured alongside those same cookies -- instead of a separate hardcoded/guessed string.

# OPEN-18's consecutive-WAF-block circuit breaker (abort the whole scrape rather than
# silently skipping item after item) lives in _waf_circuit_breaker.py -- extended to
# MIEventScraper by OPEN-22 (AC7), so both scrapers share one threshold/message.

# OPEN-21: MI is the one jurisdiction with a confirmed, escalating reputation-based WAF
# block (see mi_cookies.py's docstring -- cached cookies alone stopped being sufficient
# after a day of heavy traffic), so it gets its own, more conservative request pacing
# instead of the platform-wide default (openstates.settings.SCRAPELIB_RPM, 60/min) applied
# uniformly to every other jurisdiction. 10/min (~1 request every 6s) is a deliberately
# conservative starting point -- roughly 1/6th of the platform default -- chosen to put
# several real seconds of spacing between requests (on top of http_resilience_mode's own
# 1-3s jittered per-request delay) without making a full scrape impractically slow. Not
# derived from a measured threshold (none exists yet); expected to be revisited once
# OPEN-22's sustained-blocking-escalation investigation has more data. Env-configurable
# (like the platform's own SCRAPELIB_RPM/STATS_BATCH_SIZE-style settings) so it can be
# tuned without a redeploy.
# OPEN-555: the env var still wins; otherwise the manifest's waf.requests_per_minute, else 10 (the
# fallback until both hosts and the image carry the field).
MI_SCRAPELIB_RPM = int(
    os.environ.get(
        "MI_SCRAPELIB_RPM", manifest_value("mi", "waf.requests_per_minute", 10)
    )
)

# OPEN-81: normalizes search-result link text (already short form, e.g. "HB 0001", "SJR A" --
# scrape()'s own " of <year>" split already happened by the time this is called) into the same
# compact bill_no shape a bill_no= request uses (HB1, SJRA -- leading zeros stripped from a
# numeric suffix so "HB 0001" and a requested "HB1" compare equal regardless of which one has
# padding). Longest-prefix-first so a 3-letter prefix (HJR/SJR/HCR/SCR) is never mis-split as a
# 2-letter one (HB/SB/HR/SR) plus a leftover letter -- not actually ambiguous for this specific
# prefix set (no 2-letter prefix is a string-prefix of any 3-letter one here), but checking
# longest first is the safer general habit regardless.
_MI_KNOWN_PREFIXES = ("HJR", "SJR", "HCR", "SCR", "HB", "SB", "HR", "SR")


def _mi_bill_id_to_no(raw_bill_id: str) -> str:
    compact = re.sub(r"\s", "", raw_bill_id).upper()
    for prefix in _MI_KNOWN_PREFIXES:
        if compact.startswith(prefix):
            rest = compact[len(prefix) :]
            if rest.isdigit():
                rest = str(int(rest))
            return f"{prefix}{rest}"
    return compact


# OPEN-134: MI's search `dateFrom=` filters on INTRODUCTION date, not last-action date, so an
# incremental run never returns a pre-existing bill that merely moved -- roughly 80 bills a
# week (OPEN-89 measured it: median 88, 59.7% of active bill-weeks).
#
# The fix does not need a date filter at all. The unfiltered results page already carries every
# bill's own "Last Action:" text in the row next to its link, so ONE request describes the
# recency of the whole corpus. Diff that text against what the previous run saw and re-scrape
# only the bills whose text changed.
#
# Why this beats the two options OPEN-134 contemplated:
#   * Daily journals recover only 57% (OPEN-150) because they carry floor business and not
#     committee reports or administrative rows. Measured against a cached full sweep, 1,547 of
#     3,718 last actions are committee-ish and a further 1,432 administrative -- 80% of the
#     corpus is exactly what journals structurally cannot see.
#   * A periodic full walk costs ~3,752 per-bill fetches, ~6.3h at MI's 10 rpm cap.
# This costs one request plus the bills that actually moved.
#
# The comparison is sound because the site's string and our stored action description are the
# same string: checked across the cached full sweep against the production database, 3,685 of
# 3,718 matched verbatim (99.1%), 0 bills absent. The 33 that differed were all cases where the
# DATABASE was newer than the cache, not disagreements about the same moment.
#
# Known and accepted limitation: the last-action string is the ONLY recency signal. A change to
# a bill that does not alter that string -- a document added, a sponsor list edited in a way the
# summary row does not reflect -- is not detected by an incremental run. The periodic full
# scrape is what covers that; this path is explicitly about the ~80/week that the date filter
# made structurally invisible, not about every conceivable edit.
_MI_LAST_ACTION_WS = re.compile(r"\s+")

# Minimum fraction of listed bills whose last action must parse before the extraction is trusted
# enough to skip anything. In practice this is 1.0 -- every row on a real results page carries a
# "Last Action:" -- so anything materially below it means the page shape changed rather than that
# a few bills genuinely lack one. Set loose enough not to trip on a handful of odd rows and tight
# enough that a layout change cannot masquerade as "nothing moved".
_MI_MIN_ACTION_COVERAGE = 0.95


def _mi_last_action_path(session: str) -> str:
    # Same home and shape as MI's WAF cookie jar (openstates/utils/mi_cookies.py) -- a small
    # JSON file under CACHE_DIR. Keyed per session: bill numbers restart each session, so one
    # shared file would let a new session's "HB 4001" inherit the previous one's last action
    # and be silently treated as unchanged.
    return os.path.join(settings.CACHE_DIR, f"mi_last_actions_{session}.json")


def _mi_normalize_last_action(text: str) -> str:
    """Collapse whitespace and case so cosmetic re-rendering is not read as a real change.

    Deliberately nothing more than that. Anything cleverer (stripping dates, normalising
    punctuation) risks erasing a genuine action change, and a false "changed" only costs one
    extra bill fetch while a false "unchanged" is exactly the silent miss this ticket exists
    to remove -- so the asymmetry says stay literal.
    """
    return _MI_LAST_ACTION_WS.sub(" ", (text or "")).strip().lower()


def _mi_load_last_actions(session: str) -> typing.Optional[dict]:
    """Previous run's {bill_no: last_action}, or None if there is no usable baseline.

    An EMPTY dict is deliberately returned as None rather than as itself. A `{}` baseline would
    otherwise be treated as authoritative and make every bill on the page look changed, which
    for MI means ~3,900 per-bill fetches against a 10 rpm WAF cap -- a full walk arrived at by
    accident. There is no legitimate state in which we have recorded this session and know of
    zero bills, so the two cases do not need telling apart.
    """
    path = _mi_last_action_path(session)
    if not os.path.exists(path):
        return None
    try:
        with open(path) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        # A truncated or hand-edited file must not become "everything changed" either.
        return None
    if not isinstance(data, dict) or not data:
        return None
    return data


def _mi_save_last_actions(session: str, mapping: dict) -> None:
    path = _mi_last_action_path(session)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # Write-then-rename so an interrupted run cannot leave a half-written baseline that the
    # next run would read as authoritative. The temp name carries the pid so two overlapping
    # runs cannot write the same scratch file and interleave each other's bytes -- MI is
    # scheduled single-writer, but a manual run alongside the scheduled one is easy to do by
    # hand and the failure would be a corrupt baseline rather than an error.
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w") as fh:
            json.dump(mapping, fh, indent=0, sort_keys=True)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# OPEN-132: backstop for _redirected_single_bill()'s identity resolution -- does this bill
# page's own <h1> agree that we read the right ObjectName off it? Compares the number as a
# whole token, not as a substring: MI headings carry a year ("Senate Resolution 135 of 2026")
# and sometimes a public-act number ("House Bill 4961 of 2025 (Public Act 24 of 2025)"), so a
# naive `num in heading` would let a wrong ObjectName pass by matching part of the year -- "26"
# and "2026" both appear in the heading above, and neither is the bill number. "of <year>" runs
# are dropped for the same reason. Leading zeros are normalised on both sides ("0135" vs
# "135"), and a non-numeric suffix is compared as-is ("HJR AA").
#
# Validated over all 3,924 MI bill pages in the production scrapelib cache: accepts 3,924 /
# 3,924 legitimate pages -- zero false negatives, which matters because a false negative here
# is itself a silently dropped bill -- while rejecting the adjacent-bill number, the year, and
# substrings of both. Note the 95 headings carrying a "(Public Act NN of YYYY)" suffix: any
# check that required the heading to end in "of <year>" would have rejected all 95, turning
# this guard into the very bug it is meant to catch.
def _heading_confirms_bill_number(object_name_number: str, heading: str) -> bool:
    number = object_name_number.lstrip("0")
    if not number:
        # An all-zero ObjectName number is not a real bill number; treat it as unconfirmed
        # rather than letting an empty string match everything.
        return False
    without_years = re.sub(r"\bof\s+\d{4}\b", " ", heading, flags=re.I)
    for token in re.findall(r"[0-9A-Za-z]+", without_years):
        if (token.lstrip("0") or token).upper() == number.upper():
            return True
    return False


class MIResilientScraperMixin:
    """Shared http_resilience_mode configuration for MI's scrapers (OPEN-21).

    Both MIBillScraper and MIEventScraper opt into openstates.scrape.base.Scraper's
    http_resilience_mode unconditionally -- regardless of what the CLI/State
    scraper-instantiation path passes for other jurisdictions -- and use MI's own
    conservative MI_SCRAPELIB_RPM instead of the platform-wide default.

    They also exclude scrapelib.HTTPError and requests.exceptions.ConnectionError from
    request_resiliently's own retry-on-connection-error loop (via the base class's
    _resilience_retry_excluded_exceptions opt-out). Both are already handled by
    mi_waf_get()'s do_request, which retries them itself via a fresh cookie
    invalidate-and-rewarm, exactly once (OPEN-19). Left unexcluded, they'd also be caught
    by request_resiliently's own broad except clause -- scrapelib.HTTPError inherits
    requests.exceptions.RequestException -- and retried there too, up to 3x with
    10s/20s/40s backoff, *before* mi_waf_get ever saw them: doubling MI's request volume
    on every WAF block instead of reducing it, which is the opposite of this ticket's
    point. Excluding just these two keeps mi_waf_get's invalidate-and-retry-once dance as
    the only retry layer for WAF-related failures, while still letting
    http_resilience_mode's other benefits (jittered delay, circuit breaker, connection
    pool reset, and retry-with-backoff for genuine timeouts/URL errors/connection resets
    unrelated to the WAF) apply as normal.

    Also opts out of http_resilience_mode's get_random_user_agent() rotation (OPEN-23),
    via the base class's _resilience_user_agent_rotation_enabled flag -- set False as a
    CLASS attribute here (not inside __init__: the base class's own __init__-time rotation
    call fires during super().__init__() itself, before this mixin's post-super() __init__
    body would run, so only a class-level override takes effect for that call site; see
    base.py's own comment on Scraper._resilience_user_agent_rotation_enabled). Without this,
    a cookie session minted by MI_COOKIE_PROVIDER's Playwright warm-up (OPEN-19) would get
    reused by requests presenting three-plus different, randomly-rotated browser/OS
    identities within a single scrape attempt -- exactly the kind of inconsistency
    bot-mitigation products are built to flag. The rest of http_resilience_mode (jittered
    delay, circuit breaker pause, connection-pool reset) stays intact for MI; only the
    self.headers["User-Agent"] mutation itself is suppressed.
    """

    _resilience_user_agent_rotation_enabled = False

    def __init__(self, *args, **kwargs):
        kwargs["http_resilience_mode"] = True
        super().__init__(*args, **kwargs)
        self.requests_per_minute = MI_SCRAPELIB_RPM
        self._resilience_retry_excluded_exceptions = (
            scrapelib.HTTPError,
            requests.exceptions.ConnectionError,
        )


def mi_waf_get(request_func: typing.Callable[[dict, str], typing.Any]) -> typing.Any:
    """
    Attach legislature.mi.gov's cached WAF cookies (OPEN-19 -- see
    openstates.utils.mi_cookies for the "sufficient in our testing" framing) *and* the real
    User-Agent that warmed them up (OPEN-23) to a request, and retry exactly once, with a
    fresh cookie+UA warm-up, if a block is detected.

    request_func(cookies: dict, user_agent: str) -> response -- everything about the
    request except the cookies/user_agent should already be bound (e.g. via a lambda) by
    the caller. request_func must build its own headers from the user_agent parameter (not
    a hardcoded/independently-derived string) so the outgoing request always presents the
    same identity that actually minted the cookies it's attaching, even across a mid-scrape
    re-warm. Used identically by bills.py, events.py, and __init__.py's get_session_list()
    so the attach-cookies-and-UA + invalidate-and-retry-once contract lives in exactly one
    place.
    """

    def do_request(cookies: dict, user_agent: str) -> typing.Any:
        try:
            resp = request_func(cookies, user_agent)
        except requests.exceptions.ConnectionError as e:
            raise WafBlockDetected(str(e)) from e
        except scrapelib.HTTPError as e:
            body = getattr(e.response, "content", None)
            if body is None:
                body = (e.body or "").encode()
            if content_matches_fake_404_block(body):
                raise WafBlockDetected(
                    f"{e.response.status_code if e.response else '?'} response matched "
                    "fake-404 WAF block-page heuristic"
                ) from e
            # Not the known block-page signature -- a genuine HTTPError (e.g. a real dead
            # link/malformed ObjectName) must keep propagating unchanged (OPEN-18 AC: don't
            # suppress real 404s).
            raise
        content = getattr(resp, "content", None)
        if content is None:
            content = getattr(resp, "text", "").encode()
        marker = matched_block_marker(content)
        if marker is not None:
            # OPEN-334: say which challenge page came back and where. Path only (the query
            # string can be long), and no "waf block detected" wording, which import-summary.sh
            # treats as a failed run on its own.
            path = urlparse(getattr(resp, "url", "") or "").path or "?"
            status = getattr(resp, "status_code", "?")
            raise WafBlockDetected(
                f"response matched known WAF block-page marker {marker!r} (HTTP {status}) on {path}"
            )
        return resp

    return MI_COOKIE_PROVIDER.fetch_with_retry(do_request)


# DDP difference from upstream (OPEN-344): upstream stopped labelling any "passed by ..." action as
# passage, because most of them are the "PASSED BY HOUSE WITH IMMEDIATE EFFECT" follow-up line. A
# handful are the real roll-call passage itself ("PASSED BY 3/4 VOTE ROLL CALL # 49 ..."): for some
# bills (SB 602, SB 704) that is the only Senate passage action, so it keeps its label.
_PASSED_BY_FRACTION_VOTE = re.compile(r"passed by \d+/\d+ vote")


def categorize_action(action: str) -> str:
    action_lower = action.lower()

    if action_lower.startswith("passed by") and not _PASSED_BY_FRACTION_VOTE.match(
        action_lower
    ):
        return None

    for prefix, atype in _categorizers.items():
        if action_lower.startswith(prefix):
            return atype


def substitute_document_href(hrefs: typing.List[str]) -> typing.Optional[str]:
    """The bill-text link of a History row that names a substitute (OPEN-1750).

    The row of "reported with recommendation for referral to Committee on Rules with
    substitute (H-1)" links the committee first (/Committees/CBR?committeeID=1980, the
    committee's web page, the same for every bill), and 68 Substitute versions stored that
    page as their text. A committee page is never bill text: take the first link that is not
    one, or None when the row has none (the later rows carry the real GetObject documents).
    """
    for href in hrefs:
        if "/committees/" not in href.lower():
            return href
    return None


def _history_rows(page: lxml.html.HtmlElement) -> list:
    """The bill page's History rows, oldest day first (OPEN-1082).

    The site lists rows in its own sequence, and that sequence is not always in date order: a row
    the House or Senate re-dated or posted late sits out of place (HB 4052's "PASSED BY HOUSE WITH
    IMMEDIATE EFFECT" dated 02-19 after "transmitted" on 02-25; SB 888's, SR 14's and SR 135's
    "INTRODUCED" dated a day after the action listed before it). Bill stages and the latest action
    read the stored order, so sort by day. The sort is stable, so a day's own sequence is kept.
    Actions and votes both read this list, so a vote's "row before" is the same row as the
    action's.
    """
    rows = page.xpath("//div[@id='History']/table/tbody/tr")
    return sorted(
        rows, key=lambda row: dateutil.parser.parse(row.xpath("td[1]/text()")[0]).date()
    )


# A roll-call row whose own text names no motion: Michigan prints the motion on the row before
# ("HOUSE SUBSTITUTE (H-1) CONCURRED IN", "adopted") and then the tally on its own row
# ("ROLL CALL: ROLL CALL # 215 YEAS 23 ..." in the Senate, "roll call Roll Call #117 Yeas 58 ..."
# in the House). The row before decides what the vote was on (OPEN-1082).
_BARE_ROLL_CALL = re.compile(r"^(roll call:?\s*)?roll call\s*#", re.IGNORECASE)
_FAILED_ROLL_CALL = re.compile(r"(defeated|not adopted)\b", re.IGNORECASE)
# parse_roll_call returns this when the journal page is read but holds no such roll call (OPEN-1082)
ROLL_CALL_NOT_FOUND = object()


class MIBillScraper(MIResilientScraperMixin, MIWafCircuitBreakerMixin, Scraper):
    headers = {}

    # convert from MI's redirector to a bill permalink
    def make_bill_url(self, url: str) -> str:
        match = re.search(r"objectName=([^&]+)", url)
        return f"https://legislature.mi.gov/Bills/Bill?ObjectName={match.group(1)}"

    # OPEN-132: when ExecuteSearch matches exactly one bill, legislature.mi.gov does not
    # render a results table at all -- it serves that bill's own page instead. The results
    # xpath then matches zero elements, which is byte-for-byte indistinguishable from a
    # genuinely empty result set if you only look at the match count, so the run reported a
    # clean no-op and dropped the bill. This happened in production on 2026-07-25 (SR 0135,
    # recovered a week later only by luck) -- see OPEN-89's
    # notes/open89-mi-date-signal-verification-plan-20260822.md for the full evidence trail.
    #
    # So classify the response by *what came back*, not by the absence of rows. Returns the
    # (bill_id, bill_url) of the landed bill, or None if this is not a bill page.
    #
    # Identity is read out of the page body, deliberately NOT out of the response's final
    # URL: scrapelib's FileCache.get() rebuilds a cached response with
    # `resp.url = headers.get("content-location", orig_key)`, and MI sends no
    # Content-Location, so on a cache hit resp.url is the *search* URL, not the redirect
    # target. A resp.url-based fix would work on a live fetch and silently regress on
    # replay -- which is exactly the class of bug this ticket is about.
    def _redirected_single_bill(
        self, page: lxml.html.HtmlElement
    ) -> typing.Optional[typing.Tuple[str, str]]:
        # h1#BillHeading is the element scrape_bill() itself keys on to decide chamber, so
        # if it is present we know the page is one scrape_bill() can actually parse.
        if not page.xpath("//h1[@id='BillHeading']"):
            return None
        # Read the ObjectName only from links that are *definitionally* self-referential:
        # the printer-friendly view of this page, and this page's RSS feed. Scanning every
        # href instead would be wrong, not merely loose -- a real MI bill page also links to
        # the adjacent bill (SR 0135's page carries 2026-SR-0134) and to journal documents
        # (2026-SJ-07-29-062, which even splits into a plausible-looking 3-part name). On
        # the captured fixture the RSS link happens to come first in document order, so
        # "first objectName= wins" would have passed the test while being one markup
        # reordering away from silently importing the neighbouring bill.
        object_name = None
        for href in page.xpath(
            "//a[contains(@href,'printerFriendly')]/@href"
            " | //a[contains(@href,'GetRSSFile')]/@href"
        ):
            match = re.search(r"objectName=([0-9A-Za-z-]+)", href, re.I)
            if match:
                object_name = match.group(1)
                break
        if not object_name:
            return None
        # ObjectName is "<year>-<type>-<number>"; the results-table link text this replaces
        # is "<type> <number> of <year>". Verified over all 7,044 result rows in the
        # production scrapelib cache: "<type> <number>" reproduces the link text exactly,
        # 7044/7044, zero-padding included (2026-SR-0135 -> "SR 0135", 2026-HJR-AA ->
        # "HJR AA"), so the redirect path yields the identical bill_id the table path would.
        parts = object_name.split("-", 2)
        if len(parts) != 3:
            return None
        bill_id = f"{parts[1]} {parts[2]}"
        # Cross-check the identity against an independent element before trusting it. The
        # heading spells the type out ("Senate Resolution 135 of 2026") so it cannot confirm
        # the type abbreviation, but it does carry the number, so an ObjectName whose number
        # is absent from the heading means the link we read was not this page's own.
        heading = page.xpath("string(//h1[@id='BillHeading'])").strip()
        if not _heading_confirms_bill_number(parts[2], heading):
            self.warning(
                f"MI single-match redirect: ObjectName {object_name} disagrees with page "
                f"heading {heading!r} -- not scraping it, this needs a look"
            )
            return None
        return bill_id, self.make_bill_url(f"objectName={object_name}")

    # OPEN-81: bill_no can be set to one bill or a comma-separated list to target just those,
    # e.g. os-update mi --scrape bills session=2025-2026 bill_no=HB4023,SB205
    # Unlike FL (OPEN-77), MI has no separate list-page URL to filter server-side -- the single
    # ExecuteSearch results page already returns every matching bill's link in one fetch, so
    # bill_no just skips scrape_bill() (the expensive per-bill fetch) for non-matching links
    # within that one search-results page, all still inside this one scrape()/circuit-breaker
    # context, matching FL's same rationale (a real WAF block still gets the normal
    # consecutive-failure handling, not a fresh cold-start process per bill).
    def scrape(self, session, start=None, bill_no=None):
        bill_nos = None
        if bill_no:
            # Normalized the same way as the real search-result links (_mi_bill_id_to_no) so
            # e.g. a requested "HB1" matches a real link's "HB 0001" regardless of which side
            # has the leading-zero padding.
            bill_nos = {_mi_bill_id_to_no(b) for b in bill_no.split(",") if b.strip()}
        # self.headers is deliberately left alone here (OPEN-23): every actual request
        # built via mi_waf_get() gets its own explicit headers={"User-Agent": user_agent}
        # from the do_request parameter -- the real correctness mechanism, immune to
        # whatever self.headers holds (scrapelib merges explicit per-call headers over
        # session-level self.headers). Syncing self.headers here too, purely for log
        # readability, was tried and reverted: it forces a MI_COOKIE_PROVIDER warm-up at
        # the top of scrape() itself, before any request actually needs one, which is both
        # an extra unscheduled hit against a WAF-sensitive site and a footgun for any test
        # that calls scrape() without stubbing get_user_agent() (confirmed: broke
        # MIEventScraper's own existing test suite this exact way).
        # OPEN-134: `start` still means "incremental", but it is no longer passed to the site as
        # `dateFrom=`. That parameter filters on introduction date, so it structurally cannot
        # return a pre-existing bill that merely moved -- the ~80-bills-a-week hole. The sweep
        # below is unfiltered and costs exactly the same one request; recency comes from diffing
        # each row's own "Last Action:" text against the previous run's.
        search_url = f"https://legislature.mi.gov/Search/ExecuteSearch?chamber=&docTypesList=HB%2CSB&docTypesList=HR%2CSR&docTypesList=HCR%2CSCR&docTypesList=HJR%2CSJR&sessions={session}&sponsor=&number=&dateFrom=&dateTo=&contentFullText="
        page = mi_waf_get(
            lambda cookies, user_agent: self.get(
                search_url,
                headers={"User-Agent": user_agent},
                cookies=cookies,
            )
        ).content
        page = lxml.html.fromstring(page)
        page.make_links_absolute(search_url)

        # {bill_no: normalized last-action text} as the site reports it right now.
        site_actions = self._extract_last_actions(page)

        # Is the extraction complete enough to be trusted? Computed here, but acted on ONLY
        # where an incomplete extraction could cause harm -- which is narrower than it first
        # appears, and getting that scope wrong turns a working scrape into an outage:
        #
        #   * about to SKIP bills (incremental with a baseline): a shrunken site_actions makes
        #     changed_nos come out empty and the run skips everything while looking healthy.
        #     That is the silent miss this ticket exists to remove, so raise.
        #   * a full run or a bill_no= request: nothing is skipped -- every listed bill (or
        #     every requested one) is scraped regardless. Raising here would break a correct
        #     scrape over a signal it does not use.
        #
        # The one residual risk on a full run is writing a partial baseline, which would make
        # the NEXT incremental run treat the missing entries as changed. That is handled by
        # declining to write the baseline rather than by aborting the scrape.
        row_links = page.xpath(
            "//div[contains(@class,'tableScrollWrapper')]/table[1]/tbody/tr/td[1]/a"
        )
        extraction_ok = not row_links or len(
            site_actions
        ) >= _MI_MIN_ACTION_COVERAGE * len(row_links)
        coverage_detail = (
            f"results page lists {len(row_links)} bills but only {len(site_actions)} last "
            f"actions could be parsed off it (< {_MI_MIN_ACTION_COVERAGE:.0%}). The row layout "
            f"or the 'Last Action:' label has probably changed; _extract_last_actions() needs "
            f"updating."
        )

        # changed_nos is None on a full run, meaning "no recency filter, scrape everything".
        changed_nos = None
        baseline = _mi_load_last_actions(session) if start else None
        if start and not bill_nos and not extraction_ok:
            # Checked before the missing-baseline case: if the page stopped parsing, seeding
            # advice would be wrong too, and this is the more useful diagnosis.
            raise ScrapeError(
                f"MI OPEN-134: {coverage_detail} Refusing to make skip decisions from an "
                f"extraction this incomplete -- it would silently skip bills that moved."
            )
        if start and not bill_nos:
            if baseline is None:
                # Fail closed rather than seeding from the site. Seeding would record the
                # site's current state as "what we hold", silently marking every already-stale
                # bill as current -- on this very corpus that would have buried 187 real
                # differences, including bills that had become Public Acts. And treating all
                # ~3,900 as changed instead would be a full walk at a 10 rpm WAF cap arrived at
                # by accident. So neither automatic option is acceptable: stop, loudly, and let
                # an operator choose. A full scrape (omit start=) seeds it correctly for free.
                raise ScrapeError(
                    f"MI OPEN-134: no usable last-action baseline at "
                    f"{_mi_last_action_path(session)}, so an incremental run cannot tell what "
                    f"changed. Refusing to guess: seeding from this sweep would mark every "
                    f"already-stale bill as current, and treating all bills as changed would "
                    f"be a full walk against a WAF-rate-capped site. Fix by running a full "
                    f"scrape (omit start=), or seed the file from the database: keys are "
                    f"compact bill numbers (e.g. HB4001), values are the action description "
                    f"whitespace-collapsed and lowercased, taken from the action with the "
                    f"HIGHEST `order` -- NOT the latest date. MI's own results page sequences "
                    f"by `order`, and the two genuinely disagree (HB 4223 has order 14 dated "
                    f"05-20 after order 13 dated 05-21), so seeding by date mis-seeds those "
                    f"bills and costs a wasted re-fetch each."
                )
            changed_nos = {
                no for no, action in site_actions.items() if baseline.get(no) != action
            }
            # Bills that vanished from the results page are not treated as changed: there is
            # nothing to re-scrape, and the alternative reads a site-side filter change as
            # thousands of events.
            self.info(
                f"MI OPEN-134: {len(site_actions)} bills on the results page, "
                f"{len(changed_nos)} with a last action differing from the previous run "
                f"({len(site_actions) - len(changed_nos)} unchanged, skipped). Diffing "
                f"last-action text instead of filtering on introduction date."
            )
            if not changed_nos:
                self.info(
                    "MI OPEN-134: no bill's last action changed since the previous run -- "
                    "genuine no-op, and a measured one rather than an empty date window."
                )

        # UNCOMMENT TO TEST SINGLE BILL
        # Test one specific bill in scrape only
        # bill id string's numerals must be 0-padded to 4 digits
        # bill_id_to_test = "HB 5150"
        # for link in [
        #     link
        #     for link in page.xpath(
        #         "//div[contains(@class,'tableScrollWrapper')]/table[1]/tbody/tr/td[1]/a"
        #     )
        #     if bill_id_to_test in link.xpath("text()")[0].split(" of ")[0]
        # ]:
        #     bill_url = self.make_bill_url(link.xpath("@href")[0])
        #     bill_id = link.xpath("text()")[0].split(" of ")[0]
        #     yield from self.scrape_bill(session, bill_id, bill_url)

        matched_bill_nos = set()
        # The search results can repeat a bill at a pagination boundary. Keep
        # the canonical detail URL so a repeated listing cannot produce a
        # duplicate bill (and duplicate import record).
        seen_bill_urls = set()
        links = page.xpath(
            "//div[contains(@class,'tableScrollWrapper')]/table[1]/tbody/tr/td[1]/a"
        )

        # OPEN-132: zero result rows is ambiguous, so resolve it before acting on it. The
        # three cases below must not look alike in the log -- a silently-dropped bill used to
        # be indistinguishable from a quiet week, which is what let 2026-07-25 pass as clean.
        if not links:
            redirected = self._redirected_single_bill(page)
            if redirected:
                bill_id, bill_url = redirected
                self.info(
                    f"MI search matched exactly one bill and redirected to its page: "
                    f"{bill_id} ({bill_url}) -- scraping the landed page as the single "
                    f"result (OPEN-132)"
                )
                bill_no_key = _mi_bill_id_to_no(bill_id)
                if not bill_nos or bill_no_key in bill_nos:
                    matched_bill_nos.add(bill_no_key)
                    yield from self.scrape_bill(session, bill_id, bill_url)
                # This branch returns before the end-of-scrape() unmatched check, so
                # OPEN-123's warning has to fire here too. Without it, a targeted request
                # the redirect didn't land on is a silent no-op -- the same failure class
                # both OPEN-123 and OPEN-132 exist to remove, recurring in the one path
                # OPEN-123 never saw, because this branch didn't exist yet when it merged.
                self._warn_unmatched_bill_nos(session, bill_nos, matched_bill_nos)
                return
            if page.xpath("//div[contains(@class,'tableScrollWrapper')]"):
                # A real results page that really is empty -- a genuine no-op.
                self.info(
                    "MI search returned a results page with no matching bills -- genuine "
                    "empty result for this window"
                )
                return
            # Not a results page, and _redirected_single_bill() could not resolve a bill off
            # it either. Previously this also fell through as a clean no-op; it is far more
            # likely a site change or an unrecognised block page than a real absence of
            # bills, so make it noisy instead of invisible. Report which signal was actually
            # missing rather than a fixed string -- a page that *is* a bill page but whose
            # identity would not resolve is a different problem from one that is not a bill
            # page at all, and this branch is the only place that difference shows up.
            if page.xpath("//h1[@id='BillHeading']"):
                detail = (
                    "it looks like a bill page (h1#BillHeading present) but its own "
                    "ObjectName could not be resolved from it"
                )
            else:
                detail = "no tableScrollWrapper and no h1#BillHeading"
            self.warning(
                f"MI search response is neither a results page nor a usable bill page "
                f"({detail}) -- treating as no results, but this is probably a site "
                f"change or an unrecognised block page"
            )
            return

        # OPEN-134: only advance a bill's recorded last action once its own scrape_bill() has
        # actually completed. Recording the whole sweep up front would repeat tonight's
        # OPEN-152 mistake one level down -- a failed run would still "advance the watermark"
        # and the bill would never be revisited.
        scraped_actions = {}
        for link in links:
            bill_url = self.make_bill_url(link.xpath("@href")[0])
            if bill_url in seen_bill_urls:
                continue
            seen_bill_urls.add(bill_url)
            bill_id = link.xpath("text()")[0].split(" of ")[0]
            bill_no_key = _mi_bill_id_to_no(bill_id)
            if bill_nos:
                # Recorded with the same _mi_bill_id_to_no() used to filter, so the
                # unmatched diff below can't fire off a leading-zero/spacing difference
                # between a requested "HB1" and the real link's "HB 0001".
                if bill_no_key not in bill_nos:
                    continue
                matched_bill_nos.add(bill_no_key)
            elif changed_nos is not None and bill_no_key not in changed_nos:
                # Incremental run and this bill's last action is byte-identical to the
                # previous run's -- nothing to fetch. This skip IS the fix: it is what buys
                # the corpus-wide sweep for the price of the bills that moved.
                continue
            yield from self.scrape_bill(session, bill_id, bill_url)
            if bill_no_key in site_actions:
                scraped_actions[bill_no_key] = site_actions[bill_no_key]

        # A bill_no= request is a targeted subset, not a statement about the corpus, so it must
        # not rewrite the baseline -- doing so would mark every bill it didn't ask for as
        # current and hide their real changes from the next run.
        if not bill_nos:
            if not extraction_ok:
                # Full run with a partial extraction. The scrape itself was correct -- every
                # listed bill was fetched -- but persisting this as the baseline would make the
                # next incremental run treat every unparsed bill as changed. Keep the old
                # baseline (stale but coherent) and say so loudly.
                self.warning(
                    f"MI OPEN-134: {coverage_detail} The scrape itself covered every listed "
                    f"bill, but the last-action baseline was NOT updated -- writing a partial "
                    f"one would make the next incremental run re-scrape everything it could "
                    f"not parse."
                )
            else:
                merged = dict(baseline or {})
                merged.update(scraped_actions)
                if changed_nos is None:
                    # Full run: everything on the page was just scraped, so the whole sweep is
                    # the new truth, including bills whose scrape_bill() changed nothing.
                    merged = dict(site_actions)
                _mi_save_last_actions(session, merged)
                self.info(
                    f"MI OPEN-134: last-action baseline now covers {len(merged)} bills "
                    f"({len(scraped_actions)} updated this run)"
                )

        self._warn_unmatched_bill_nos(session, bill_nos, matched_bill_nos)

    # OPEN-134: {bill_no: normalized last-action text} from an ExecuteSearch results page.
    # Reads the same rows scrape() already iterates -- the bill link is in td[1] and the
    # description cell (td[3]) ends with "Last Action: <text>" -- so this costs no extra
    # request. A row with no "Last Action:" marker is omitted rather than recorded as empty:
    # empty would compare equal to a later genuinely-empty read and mask a change.
    def _extract_last_actions(self, page) -> dict:
        actions = {}
        for row in page.xpath(
            "//div[contains(@class,'tableScrollWrapper')]/table[1]/tbody/tr"
        ):
            link = row.xpath("./td[1]/a")
            cells = row.xpath("./td[3]")
            if not link or not cells:
                continue
            text = cells[0].text_content()
            marker = text.rfind("Last Action:")
            if marker == -1:
                continue
            bill_id = link[0].xpath("text()")
            if not bill_id:
                continue
            actions[
                _mi_bill_id_to_no(bill_id[0].split(" of ")[0])
            ] = _mi_normalize_last_action(text[marker + len("Last Action:") :])
        return actions

    def _warn_unmatched_bill_nos(self, session, bill_nos, matched_bill_nos) -> None:
        # OPEN-123: without this, a requested bill_no matching nothing (a typo, a stale
        # number) just yielded zero bills and exited successfully -- in a targeted
        # backfill that looks exactly like "nothing to recover". Warns rather than
        # raises so one bad number doesn't abort the rest of the requested set.
        #
        # Extracted to a helper when OPEN-132 merged: its single-match-redirect branch
        # returns early, so there are now two exits that need this check and only one
        # place it should be written.
        if not bill_nos:
            return
        for missing in sorted(bill_nos - matched_bill_nos):
            self.warning(
                f"Requested bill_no '{missing}' not found in session {session}"
            )

    def scrape_bill(self, session: str, bill_id: str, url: str) -> None:
        try:
            page = mi_waf_get(
                lambda cookies, user_agent: self.get(
                    url,
                    headers={"User-Agent": user_agent},
                    cookies=cookies,
                )
            ).content
        except WafBlockDetected as e:
            self._register_waf_block_or_abort(
                e,
                item_label=f"{bill_id} ({url})",
                scrape_label="MI bill scrape",
                fetch_description="fetching bill pages",
            )
            return
        self._register_waf_success()

        page = lxml.html.fromstring(page)
        page.make_links_absolute(url)

        title = page.xpath("string(//div[@id='ObjectSubject'])").strip()

        heading = page.xpath("//h1[@id='BillHeading']/text()")[0].lower()

        if "house" in heading:
            chamber = "lower"
        elif "senate" in heading:
            chamber = "upper"
        elif "join" in heading:
            chamber = "joint"

        bill_type = "bill"
        for key in ["concurrent resolution", "joint resolution", "resolution"]:
            if key in heading:
                bill_type = key

        bill = Bill(bill_id, session, title, chamber=chamber, classification=bill_type)

        bill.add_source(url)

        self.scrape_actions(bill, page)
        self.scrape_legal(bill, page)
        self.scrape_sponsors(bill, page)
        self.scrape_subjects(bill, page)
        self.scrape_analysis_related(bill, page)
        self.scrape_versions(bill, page)
        yield from self.scrape_votes(bill, page)
        yield bill

    def scrape_actions(self, bill: Bill, page: lxml.html.HtmlElement):
        # there can be multiple substitute printings with the same name,
        # but different text
        seen_subs = {}
        for row in _history_rows(page):
            when = row.xpath("td[1]/text()")[0]
            when = dateutil.parser.parse(when).date()

            action = row.xpath("string(td[3])").strip()

            journal = row.xpath("string(td[2])").strip()

            if "HJ" in journal:
                actor = "lower"
            elif "SJ" in journal:
                actor = "upper"

            bill.add_action(
                action, when, chamber=actor, classification=categorize_action(action)
            )

            if "substitute" in action.lower() and row.xpath("td[3]/a/@href"):
                version_url = substitute_document_href(row.xpath("td[3]/a/@href"))
                sub = re.search(r"\(.*?\)", action)

                version_name = None
                if sub:
                    version_name = f"Substitute {sub.group(0)}"
                elif "committee of the whole" in action.lower():
                    version_name = "Substitute, reported by Committee of the Whole"
                elif "committee on" in action.lower():
                    match = re.search(
                        r"committee\s+on\s+(.+)\s+with", action, re.IGNORECASE
                    )
                    if match and match.group(1):
                        version_name = f"Substitute {match.group(1)}"

                if not version_name:
                    version_name = "Substitute"

                if version_name in seen_subs:
                    seen_subs[version_name] += 1
                    version_name = f"{version_name} - {seen_subs[version_name]}"
                else:
                    seen_subs[version_name] = 1
                if version_url is None:
                    # the row links only a committee page (OPEN-1750): no bill text
                    # here. The number above stays used so later printings keep
                    # their names (and the stored rows' identity).
                    self.info(
                        f"Substitute {version_name}: committee link only, skipped"
                    )
                    continue
                self.info(f"Found Substitute {version_name}, {version_url}")
                bill.add_version_link(
                    version_name,
                    version_url,
                    media_type=get_media_type(version_url, default="text/html"),
                    on_duplicate="ignore",
                )

            # chapter law
            if "assigned pa" in action.lower():
                match = re.search(r"(\d+)'(\d+)", action)
                if match:
                    act_num = match.group(1).lstrip("0")
                    act_year = f"20{match.group(2)}"
                    bill.add_citation(
                        "Michigan Public Acts",
                        f"Public Act {act_num} of {act_year}",
                        citation_type="chapter",
                    )
                else:
                    self.logger.warning(
                        f"Could not match Public Act pattern in string {action} for {bill}"
                    )

    def scrape_votes(self, bill: Bill, page: lxml.html.HtmlElement):

        # Iterate through vote history table rows
        previous_action = None
        keys_seen = set()
        for row in _history_rows(page):
            # Extract vote metadata
            when = row.xpath("td[1]/text()")[0]
            when = dateutil.parser.parse(when).date()
            action = row.xpath("string(td[3])").strip()
            journal = row.xpath("string(td[2])").strip()
            row_before, previous_action = previous_action, action

            # Determine chamber from journal reference
            if "HJ" in journal:
                actor = "lower"
            elif "SJ" in journal:
                actor = "upper"

            # Process roll call votes
            # House format: "Roll Call #44" (no space); Senate: "ROLL CALL # 1" (space)
            rcmatch = re.search(r"Roll Call #\s*(\d+)", action, re.IGNORECASE)
            if rcmatch:
                rc_num = rcmatch.groups()[0]
                vote_url = None
                journal_link = None

                # In format: mileg.aspx?page=getobject&objectname=2011-SJ-02-10-011
                journal_link = row.xpath("td[2]/a/@href")
                chamber_name = {"upper": "Senate", "lower": "House"}[actor]

                # Build vote URL from journal link or generate fallback
                if journal_link:
                    objectname = journal_link[0].rsplit("=", 1)[-1]
                    vote_url = BASE_URL + "/documents/%s/Journal/%s/htm/%s.htm" % (
                        bill.legislative_session,
                        chamber_name,
                        objectname,
                    )
                else:
                    self.warning(
                        f"Missing journal link for {bill.identifier} {action}, Trying to generate it using journal reference {journal}"
                    )
                    vote_url = (
                        self.make_michigan_votes_url_when_journal_link_not_available(
                            action_date=when,
                            journal_reference=journal,
                            base_url=BASE_URL,
                            legislative_session=bill.legislative_session,
                            chamber=chamber_name,
                        )
                    )

                # The roll call's own address is the vote's dedupe_key: the journal page (it names the
                # session, the chamber and the sitting) + the roll call's number + the bill. The importer
                # looks a key up across the whole jurisdiction, so the bill is in it. The bill page can list
                # one roll call twice ("PASSED ROLL CALL # 183" and "PASSED; GIVEN IMMEDIATE EFFECT ROLL
                # CALL # 183", HB 4518): that is one vote, kept once (a repeated key fails the import).
                dedupe_key = f"{vote_url}#{rc_num}#{bill.identifier}"
                if dedupe_key in keys_seen:
                    continue
                keys_seen.add(dedupe_key)

                # Parse and validate vote results
                results = self.parse_roll_call(
                    vote_url, rc_num, bill.legislative_session
                )

                if results is not None:
                    not_found = results is ROLL_CALL_NOT_FOUND
                    if not_found:
                        # no roll call in the journal page (OPEN-1082): the tally printed in the
                        # action text is all there is, and no voter is invented
                        results = collections.defaultdict(list)
                    text_counts = {
                        option: int(m.group(1))
                        for option in ("yeas", "nays", "excused", "not voting")
                        if (m := re.search(rf"{option} (\d+)", action, re.I))
                    }
                    if "yeas" in text_counts or "nays" in text_counts:
                        # the journal's own printed tally decides the counts, also when the roll
                        # call is found: its roster can be empty, short, or have names under the
                        # wrong header (OPEN-1082: SB 49 20 stored as 12, HB 4543 31-4 as 35-0).
                        # The parsed names stay as voters; the mismatch warning below still logs.
                        n_yes = text_counts.get("yeas", 0)
                        n_no = text_counts.get("nays", 0)
                        n_other = text_counts.get("excused", 0) + text_counts.get(
                            "not voting", 0
                        )
                    else:
                        n_yes, n_no, n_other = (
                            len(results["yes"]),
                            len(results["no"]),
                            len(results["other"]),
                        )
                    # "defeated" / "not adopted" is the chamber's own word for a vote that failed
                    # even with more yeas than nays (it needs a majority of the members elected,
                    # or two thirds): HB 4214 "defeated ... Yeas 52 Nays 51" (OPEN-1082)
                    # (a bare roll call row takes this from the row before: HJR M "not adopted", then the tally)
                    vote_passed = n_yes > n_no and not (
                        _FAILED_ROLL_CALL.match(
                            (row_before or "")
                            if _BARE_ROLL_CALL.match(action)
                            else action
                        )
                    )
                    vote = VoteEvent(
                        start_date=when,
                        chamber=actor,
                        bill=bill,
                        motion_text=action,
                        result="pass" if vote_passed else "fail",
                        classification=classify_motion(
                            "mi",
                            action,
                            row_before if _BARE_ROLL_CALL.match(action) else None,
                        ),
                    )

                    vote.dedupe_key = dedupe_key

                    # Verify vote count matching the expected count in the action string
                    count = re.search(r"YEAS (\d+)", action, re.IGNORECASE)
                    count = int(count.groups()[0]) if count else 0
                    if not not_found and count != len(results["yes"]):
                        self.warning(
                            "vote count mismatch for %s %s, %d != %d"
                            % (bill.identifier, action, count, len(results["yes"]))
                        )

                    count = re.search(r"NAYS (\d+)", action, re.IGNORECASE)
                    count = int(count.groups()[0]) if count else 0
                    if not not_found and count != len(results["no"]):
                        self.warning(
                            "vote count mismatch for %s %s, %d != %d"
                            % (bill.identifier, action, count, len(results["no"]))
                        )

                    vote.set_count("yes", n_yes)
                    vote.set_count("no", n_no)
                    vote.set_count("other", n_other)
                    possible_vote_results = ["yes", "no", "other"]
                    for pvr in possible_vote_results:
                        for name in results[pvr]:
                            if bill.legislative_session == "2017-2018":
                                names = name.split("\t")
                                for n in names:
                                    vote.vote(pvr, n.strip())
                            else:
                                # Prevents voter names like "House Bill No. 4451, entitled" and other sentences
                                if len(name.split()) < 5:
                                    vote.vote(pvr, name.strip())

                    # Emit the parsed roll-call number so downstream consumers can
                    # tell a real recorded vote from an empty/summary passage motion
                    # (mirrors usa/votes.py's house/senate-rollcall-num extras).
                    vote.extras[
                        "senate-rollcall-num"
                        if actor == "upper"
                        else "house-rollcall-num"
                    ] = rc_num
                    vote.add_source(vote_url)
                    yield vote

    def make_michigan_votes_url_when_journal_link_not_available(
        self,
        action_date: date,
        journal_reference: str,
        base_url: str,
        legislative_session: str,
        chamber: str,
    ) -> str:

        journal_match = re.search(r"[HS]J\s+(\d+)", journal_reference)
        if not journal_match:
            self.warning(f"Could not extract journal number from '{journal_reference}'")
            return None

        if not isinstance(action_date, date):
            self.warning(
                f"Invalid action_date while generating vote url: {action_date}, must be a datetime.date object"
            )
            return None

        journal_num = journal_match.group(1).zfill(3)
        date_formatted = action_date.strftime("%m-%d")
        journal_prefix = "SJ" if chamber == "Senate" else "HJ"
        year = str(action_date.year)
        objectname = f"{year}-{journal_prefix}-{date_formatted}-{journal_num}"
        return f"{base_url}/documents/{legislative_session}/Journal/{chamber}/htm/{objectname}.htm"

    def parse_roll_call(self, url, rc_num, session):
        try:
            resp = mi_waf_get(
                lambda cookies, user_agent: self.get(
                    url,
                    headers={"User-Agent": user_agent},
                    cookies=cookies,
                )
            )
        except (scrapelib.HTTPError, WafBlockDetected) as e:
            # OPEN-1082: a real 404 (a plain HTTPError: a fake-404 block page already became a
            # WafBlockDetected inside mi_waf_get and stays a block) is a page not published yet,
            # e.g. the newest sitting day's journal: skip the roll call, count nothing.
            if (
                isinstance(e, scrapelib.HTTPError)
                and getattr(e.response, "status_code", None) == 404
            ):
                self._register_not_found(f"roll call #{rc_num} document", url)
                return
            # OPEN-30: this fetch used to swallow both exception types with a
            # bare self.warning()+return -- invisible to the consecutive-block
            # counter, the ScrapeError abort threshold, and OPEN-22's
            # escalation history, permanently dropping the one vote on every
            # retry with no other signal. Now shares scrape_bill()'s own
            # _consecutive_waf_blocks counter (same MIBillScraper instance),
            # so a block hitting this per-vote fetch is just as visible as one
            # hitting the main bill-page fetch.
            self._register_waf_block_or_abort(
                e,
                item_label=f"roll call #{rc_num} document ({url})",
                scrape_label="MI bill scrape",
                fetch_description="fetching roll call vote documents",
            )
            # OPEN-1823: the skipped roll call is on record, so an import of this run keeps stored votes
            self.note_skipped_item(f"roll call #{rc_num} document ({url})")
            return
        self._register_waf_success()
        # journals are UTF-8 but don't say so in the response headers, so parse
        # the bytes and let lxml use the charset the document itself declares
        vote_doc = lxml.html.fromstring(resp.content)
        vote_doc_textonly = vote_doc.text_content()

        if re.search("In\\s+The\\s+Chair", vote_doc_textonly) is None:
            self.warning('"In The Chair" indicator not found, unable to extract vote')
            return

        # Split the file into lines using the <p> tags; Senate journals often
        # print the "Excused"/"Not Voting" (sometimes "Nays") headers as <h4>
        # Each piece also carries the table row it sits in (None outside a table): the journals
        # lay a roll call out as a table whose option headers sit in a cell of the row that
        # ends the PREVIOUS option, so a row's names can come after the next header (OPEN-424)
        doc_tree = vote_doc.getroottree()
        pieces = []
        for el in vote_doc.xpath("//p | //h4"):
            rows = el.xpath("ancestor::tr[1]")
            pieces.append(
                (
                    el.text_content().replace("\xa0", " ").replace("\r\n", " "),
                    doc_tree.getpath(rows[0]) if rows else None,
                )
            )

        # Go until we find the roll call
        for i, (p, _row) in enumerate(pieces):
            if p.startswith(f"Roll Call No. {rc_num}"):
                break
        else:
            # the page is read but holds no such roll call: the caller keeps the action text's tally
            self.warning(f"Roll Call No. {rc_num} not found in {url}")
            return ROLL_CALL_NOT_FOUND

        vtype = None
        results = collections.defaultdict(list)
        # The journal's own opening roll ("Albert—present") names every member,
        # including the multi-word ones, and is the only way to tell where one
        # name ends and the next begins in a collapsed line of names
        roster = set()
        for p, _row in pieces:
            # a line can hold several members ("Chang—present Cherry—present"): take each
            roster.update(
                m.strip()
                for m in re.findall(r"(.+?)—(?:present|excused|absent)", p, re.I)
            )

        # Once we find the roll call, go through voters
        # A header printed in a table row labels the names from the NEXT row on; names that
        # share its row (and the ones that follow "In The Chair:" in its cell's row) still
        # belong to the option before it
        pending, pending_row, chair_row = None, None, None
        for j, (p, row) in enumerate(pieces[i:]):
            # Stop at the next roll call so its voters aren't merged into this one
            if j and p.startswith("Roll Call No."):
                break
            if pending is not None and row != pending_row:
                vtype, pending = pending, None
            if chair_row is not None and row != chair_row:
                break
            # "In The Chair:" can share a <p> with the last voter names
            p, chair, _ = p.partition("In The Chair:")
            # A header can share a line with the next one ("Nays—0 Excused—5"),
            # so check them last-to-first
            header = None
            if "Excused" in p or "Not Voting" in p:
                header = "other"
            elif "Nays" in p:
                header = "no"
            elif "Yeas" in p:
                header = "yes"
            if header:
                if vtype is not None and row is not None:
                    pending, pending_row = header, row
                else:
                    vtype, pending = header, None
            elif "Roll Call No" in p:
                continue
            elif vtype:
                # Split on tabs (House journals) or multiple spaces (Senate journals)
                for line in re.split(r"\t|(?<!,)\s{2,}", p):
                    if line.strip():
                        if session == "2017-2018":
                            for leg in line.split():
                                results[vtype].append(leg)
                        else:
                            results[vtype].extend(self.split_names(line, roster))
            elif p.strip():
                self.warning("piece without vtype set: %s", p)
            if chair:
                if row is None:
                    break
                chair_row = row

        return results

    @staticmethod
    def split_names(line, roster):
        """Senate journals collapse a row of names into one space-separated
        line ("Albert Bellino Bumstead Daley"), and names themselves can
        contain spaces ("McDonald Rivet"), so split on the journal's roster.
        Anything that isn't entirely member names is left untouched."""
        names = []
        rest = line.strip()
        while rest:
            match = max(
                (n for n in roster if rest == n or rest.startswith(f"{n} ")),
                key=len,
                default=None,
            )
            if not match:
                return [line]
            names.append(match)
            rest = rest[len(match) :].strip()
        return names

    def scrape_legal(self, bill: Bill, page: lxml.html.HtmlElement):
        for row in page.xpath(
            "//div[@id='ObjectSubject']/a[contains(@href,'?sectionNumbers')]/text()"
        ):
            bill.add_citation(
                "Michigan Compiled Laws", f"MCL {row.strip()}", citation_type="proposed"
            )

    def scrape_sponsors(self, bill: Bill, page: lxml.html.HtmlElement):
        for row in page.xpath(
            "//li[contains(@title, 'sponsored')]/a[contains(@class,'primarySponsor')]"
        ):
            sponsor = row.xpath("text()")[0].split("(")[0].strip()
            bill.add_sponsorship(
                sponsor, classification="primary", entity_type="person", primary=True
            )

        for row in page.xpath(
            "//li[contains(@title, 'sponsored')]/a[not(contains(@class,'primarySponsor'))]"
        ):
            sponsor = row.xpath("text()")[0].split("(")[0].strip()
            bill.add_sponsorship(
                sponsor, classification="cosponsor", entity_type="person", primary=False
            )

    def scrape_subjects(self, bill: Bill, page: lxml.html.HtmlElement):
        # union with the second expression is just in case they fix the typo
        for row in page.xpath(
            "//div[@id='CateogryList']/a|//div[@id='CategoryList']/a"
        ):
            bill.add_subject(row.xpath("text()")[0].strip())

    def scrape_analysis_related(self, bill: Bill, page: lxml.html.HtmlElement):
        """OPEN-648: Michigan publishes no companion list. The one place a bill page names other
        bills is the Analysis section: each fiscal agency document says "This document analyzes
        HB5152, HB5153" (a package analysed together). Ramon, 2026-11-22: store them as related,
        never companion, labelled with the agency's own heading ("House Fiscal Agency Analysis");
        a bill analysed by both agencies carries both, "; "-joined."""
        own_no = _mi_bill_id_to_no(bill.identifier)
        found = {}  # (bill no, session) -> [agency headings]
        for section in page.xpath("//div[contains(@id, 'AnalysisSection')]"):
            agency = section.xpath("string(h3)").strip()
            for span in section.xpath(
                ".//span[starts-with(normalize-space(.), 'This document analyzes')]"
            ):
                for link in span.xpath("a"):
                    no = _mi_bill_id_to_no(link.text_content())
                    if not no or no == own_no:
                        continue
                    query = parse_qs(urlparse(link.get("href", "")).query)
                    session = query.get("sessions", [bill.legislative_session])[0]
                    agencies = found.setdefault((no, session), [])
                    if agency and agency not in agencies:
                        agencies.append(agency)
        for (no, session), agencies in found.items():
            # core's fix_bill_id spaces it ("HJRE" -> "HJR E", "HB5805" -> "HB 5805")
            bill.add_related_bill(
                no,
                session,
                "related",
                label="; ".join(agencies) or None,
            )

    def scrape_versions(self, bill: Bill, page: lxml.html.HtmlElement):
        for row in page.xpath("//div[@class='billDocuments']/div[@class='billDocRow']"):
            name = row.xpath(".//div[@class='text']/span/strong/text()")[0]
            if row.xpath(".//div[@class='pdf']/a/@href"):
                bill.add_version_link(
                    name,
                    row.xpath(".//div[@class='pdf']/a/@href")[0],
                    media_type="application/pdf",
                    on_duplicate="ignore",
                )
            if row.xpath(".//div[@class='html']/a/@href"):
                bill.add_version_link(
                    name,
                    row.xpath(".//div[@class='html']/a/@href")[0],
                    media_type="text/html",
                    on_duplicate="ignore",
                )

        for row in page.xpath(
            "//div[@id='HFAAnalysisSection']/div/div[@class='billDocRow']|//div[@id='SFAAnalysisSection']/div/div[@class='billDocRow']"
        ):
            name = row.xpath(".//div[@class='text']/span/strong/text()")[0]
            if row.xpath(".//div[@class='pdf']/a/@href"):
                bill.add_document_link(
                    name,
                    row.xpath(".//div[@class='pdf']/a/@href")[0],
                    media_type="application/pdf",
                    on_duplicate="ignore",
                )
            if row.xpath(".//div[@class='html']/a/@href"):
                bill.add_document_link(
                    name,
                    row.xpath(".//div[@class='html']/a/@href")[0],
                    media_type="text/html",
                    on_duplicate="ignore",
                )

    #         # check if action mentions a sub
    #         submatch = re.search(
    #             r"WITH SUBSTITUTE\s+([\w\-\d]+)", action, re.IGNORECASE
    #         )
    #         if submatch and tds[2].xpath("a"):
    #             version_url = tds[2].xpath("a/@href")[0]
    #             version_name = tds[2].xpath("a/text()")[0].strip()
    #             version_name = "Substitute {}".format(version_name)
    #             self.info("Found Substitute {}".format(version_url))
    #             if version_url.lower().endswith(".pdf"):
    #                 mimetype = "application/pdf"
    #             elif version_url.lower().endswith(".htm"):
    #                 mimetype = "text/html"
    #             bill.add_version_link(version_name, version_url, media_type=mimetype)
