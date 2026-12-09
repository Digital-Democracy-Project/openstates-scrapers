"""Tests for OPEN-63 and OPEN-66: flhouse.gov's House-vote chain is 3 sequential
fetches -- HouseSearchPage (search by bill number) -> HouseBillPage (bill detail
page, extracts "See Votes" links) -> HouseComVote (the vote tally page). Each hop
is exposed to the same transient F5 WAF "Request Rejected" page (or, rarely, a
genuine 404), which can be served with an HTTP 200 status.

OPEN-63 gave HouseSearchPage (hop 1) a bounded-retry accept_response(). OPEN-66
found the exact same failure mode still hits hops 2 and 3 completely unprotected
and completely silently: HouseBillPage's selector has min_items=0 (zero "See
Votes" links just silently yields nothing) and HouseComVote's process_page only
acts inside an `if lblTotal spans found` guard with no else -- so a WAF block at
either hop produced a missing bill vote with no retry and no log line anywhere,
indistinguishable from a bill that legitimately had no House committee action.

accept_response's return value feeds spatula's own retry loop (Page._fetch_data):
False triggers a real re-fetch (re-invoking _FLHouseWAFSource.get_response, which
drops flhouse.gov cookies) up to the source's `retries` budget before spatula
itself would raise RejectedResponse and crash the scrape. These tests call
accept_response directly, simulating what spatula would feed it across retries.
"""
import os
import sys
from types import SimpleNamespace

import lxml.html
import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from fl.bills import (  # noqa: E402
    HouseSearchPage,
    HouseBillPage,
    HouseComVote,
    FLHOUSE_WAF_MAX_ATTEMPTS,
    _FLHouseWAFSource,
    _FLHouseCookieProviderSource,
)


NOT_FOUND_HTML = b"""
<html><body>
<div class="page-404">
We're Sorry, the page you requested can not <br/> be located within FLHouse.gov
</div>
</body></html>
"""

WAF_REJECTED_HTML = b"""
<html><head><title>Request Rejected</title></head><body></body></html>
"""

EMPTY_RESULTS_HTML = b"""
<html><body><div class="no-results">No records found</div></body></html>
"""

REAL_RESULTS_HTML = b"""
<html><body>
<a href="/Bills/billsdetail.aspx?BillId=12345">HB 1295</a>
</body></html>
"""

# HouseBillPage fixtures -- a clean page with zero "See Votes" links is a normal,
# common state (a bill with no House committee action), distinct from a WAF block.
NO_VOTE_LINKS_HTML = b"""
<html><body><p>No committee action recorded.</p></body></html>
"""

REAL_VOTE_LINK_HTML = b"""
<html><body>
<a href="/Sections/Committees/billvote.aspx?VoteId=1&IsPCB=0&BillId=1">See Votes</a>
</body></html>
"""

# HouseComVote fixtures.
NO_VOTE_TOTALS_HTML = b"""
<html><body><p>Nothing here.</p></body></html>
"""

REAL_VOTE_TOTALS_HTML = b"""
<html><body>
<span id="ctl00_MainContent_lblTotal">14</span>
</body></html>
"""


class FakeResponse:
    def __init__(self, content, url="https://flhouse.gov/Sections/Bills/bills.aspx?x=1"):
        self.content = content
        self.url = url


def make_page():
    return HouseSearchPage(None)


def make_bill_page():
    return HouseBillPage(None)


def make_com_vote_page():
    return HouseComVote(None)


# ── genuine "bill not found" -- never retries ───────────────────────────────

def test_accept_response_bill_not_found_accepts_immediately_with_no_retry():
    page = make_page()

    accepted = page.accept_response(FakeResponse(NOT_FOUND_HTML))

    assert accepted is True
    # Doesn't count against the retry budget -- a genuinely absent bill isn't a
    # failure to recover from.
    assert getattr(page, "_house_search_attempts", 0) == 0


# ── WAF "Request Rejected" -- retries, then succeeds or gives up ───────────

def test_accept_response_waf_rejected_retries_then_succeeds_on_real_content():
    page = make_page()

    first = page.accept_response(FakeResponse(WAF_REJECTED_HTML))
    second = page.accept_response(FakeResponse(REAL_RESULTS_HTML))

    assert first is False
    assert second is True


def test_accept_response_waf_rejected_exhausts_retries_and_falls_back_to_skip():
    page = make_page()
    assert page.HOUSE_SEARCH_MAX_ATTEMPTS == 3

    first = page.accept_response(FakeResponse(WAF_REJECTED_HTML))
    second = page.accept_response(FakeResponse(WAF_REJECTED_HTML))
    third = page.accept_response(FakeResponse(WAF_REJECTED_HTML))

    assert [first, second, third] == [False, False, True]


# ── empty results, no recognized marker -- same bounded retry treatment ────

def test_accept_response_empty_results_retries_then_succeeds_on_real_content():
    page = make_page()

    first = page.accept_response(FakeResponse(EMPTY_RESULTS_HTML))
    second = page.accept_response(FakeResponse(REAL_RESULTS_HTML))

    assert first is False
    assert second is True


def test_accept_response_empty_results_exhausts_retries_and_falls_back_to_skip():
    page = make_page()

    first = page.accept_response(FakeResponse(EMPTY_RESULTS_HTML))
    second = page.accept_response(FakeResponse(EMPTY_RESULTS_HTML))
    third = page.accept_response(FakeResponse(EMPTY_RESULTS_HTML))

    assert [first, second, third] == [False, False, True]


# ── real content on the first try -- accepted immediately, no retry needed ─

def test_accept_response_real_content_accepts_immediately():
    page = make_page()

    accepted = page.accept_response(FakeResponse(REAL_RESULTS_HTML))

    assert accepted is True
    assert page._house_search_attempts == 1


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-66: HouseBillPage (hop 2) -- previously had no accept_response at all.
# ═══════════════════════════════════════════════════════════════════════════

def test_house_bill_page_not_found_accepts_immediately_with_no_retry():
    page = make_bill_page()

    accepted = page.accept_response(FakeResponse(NOT_FOUND_HTML))

    assert accepted is True
    assert getattr(page, "_house_bill_attempts", 0) == 0


def test_house_bill_page_waf_rejected_retries_then_succeeds_on_real_content():
    page = make_bill_page()

    first = page.accept_response(FakeResponse(WAF_REJECTED_HTML))
    second = page.accept_response(FakeResponse(REAL_VOTE_LINK_HTML))

    assert first is False
    assert second is True


def test_house_bill_page_waf_rejected_exhausts_retries_and_falls_back_to_skip():
    page = make_bill_page()
    assert FLHOUSE_WAF_MAX_ATTEMPTS == 3

    first = page.accept_response(FakeResponse(WAF_REJECTED_HTML))
    second = page.accept_response(FakeResponse(WAF_REJECTED_HTML))
    third = page.accept_response(FakeResponse(WAF_REJECTED_HTML))

    assert [first, second, third] == [False, False, True]


def test_house_bill_page_real_vote_link_accepts_immediately():
    page = make_bill_page()

    accepted = page.accept_response(FakeResponse(REAL_VOTE_LINK_HTML))

    assert accepted is True
    assert page._house_bill_attempts == 1


def test_house_bill_page_zero_vote_links_accepts_without_retry():
    # Distinct from HouseSearchPage's empty-results case: a clean page with no
    # "See Votes" link is a normal, common state (no committee action), not a
    # failure to recover from -- it must NOT be retried.
    page = make_bill_page()

    accepted = page.accept_response(FakeResponse(NO_VOTE_LINKS_HTML))

    assert accepted is True
    assert page._house_bill_attempts == 1


def test_house_bill_page_zero_vote_links_logs_info(caplog):
    page = make_bill_page()

    with caplog.at_level("INFO"):
        page.accept_response(FakeResponse(NO_VOTE_LINKS_HTML))

    assert any("No 'See Votes' links found" in record.message for record in caplog.records)


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-66: HouseComVote (hop 3) -- previously had no accept_response at all.
# ═══════════════════════════════════════════════════════════════════════════

def test_house_com_vote_not_found_accepts_immediately_with_no_retry():
    page = make_com_vote_page()

    accepted = page.accept_response(FakeResponse(NOT_FOUND_HTML))

    assert accepted is True
    assert getattr(page, "_house_com_vote_attempts", 0) == 0


def test_house_com_vote_waf_rejected_retries_then_succeeds_on_real_content():
    page = make_com_vote_page()

    first = page.accept_response(FakeResponse(WAF_REJECTED_HTML))
    second = page.accept_response(FakeResponse(REAL_VOTE_TOTALS_HTML))

    assert first is False
    assert second is True


def test_house_com_vote_waf_rejected_exhausts_retries_and_falls_back_to_skip():
    page = make_com_vote_page()

    first = page.accept_response(FakeResponse(WAF_REJECTED_HTML))
    second = page.accept_response(FakeResponse(WAF_REJECTED_HTML))
    third = page.accept_response(FakeResponse(WAF_REJECTED_HTML))

    assert [first, second, third] == [False, False, True]


def test_house_com_vote_real_totals_accepts_immediately():
    page = make_com_vote_page()

    accepted = page.accept_response(FakeResponse(REAL_VOTE_TOTALS_HTML))

    assert accepted is True
    assert page._house_com_vote_attempts == 1


def test_house_com_vote_missing_totals_logs_warning_via_process_page(caplog):
    # accept_response doesn't retry on a missing lblTotal span (unlike a WAF
    # block) -- process_page's own else branch is what surfaces this, since
    # reaching this page at all means a real "See Votes" link was followed,
    # making an empty result here more suspicious than HouseBillPage's case.
    page = HouseComVote(SimpleNamespace(identifier="HB 53"))
    page.source = SimpleNamespace(url="https://flhouse.gov/billvote.aspx?VoteId=1")
    page.root = lxml.html.fromstring(NO_VOTE_TOTALS_HTML)

    with caplog.at_level("WARNING"):
        result = page.process_page()

    assert result is None
    assert any(
        "No vote totals found on House committee vote page" in record.message
        for record in caplog.records
    )


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-66: regression guard -- hop 2 and hop 3 must construct their sources via
# a WAF-aware source, not plain URL, or the exact asymmetry that caused this
# ticket (fix landing on hop 1 only) will silently reappear.
#
# OPEN-84: that WAF-aware source is now _FLHouseCookieProviderSource (FL's real
# resilience profile, OPEN-54) rather than _FLHouseWAFSource's blind
# cookie-drop-and-retry -- these tests were updated in place rather than left
# asserting the superseded class, since the whole point of OPEN-84 is that
# _FLHouseWAFSource is no longer what any of the 3 hops actually fetch through.
# ═══════════════════════════════════════════════════════════════════════════

def test_house_search_page_builds_house_bill_page_source_via_waf_source():
    page = make_page()

    bill_page = page.process_item("https://flhouse.gov/Sections/Bills/billsdetail.aspx?BillId=1")

    assert isinstance(bill_page, HouseBillPage)
    assert isinstance(bill_page.source, _FLHouseCookieProviderSource)
    assert bill_page.source.retries == FLHOUSE_WAF_MAX_ATTEMPTS


def test_house_bill_page_builds_house_com_vote_source_via_waf_source():
    page = make_bill_page()

    vote_page = page.process_item(
        "https://flhouse.gov/Sections/Committees/billvote.aspx?VoteId=1"
    )

    assert isinstance(vote_page, HouseComVote)
    assert isinstance(vote_page.source, _FLHouseCookieProviderSource)
    assert vote_page.source.retries == FLHOUSE_WAF_MAX_ATTEMPTS


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-84: _FLHouseCookieProviderSource itself -- fetches via FL's resilience
# profile (RESILIENCE_PROFILES["fl"]/FL_COOKIE_PROVIDER) instead of blindly
# dropping/retrying cookies.
# ═══════════════════════════════════════════════════════════════════════════

def test_house_search_page_builds_its_own_source_via_cookie_provider():
    page = HouseSearchPage(
        SimpleNamespace(
            identifier="HB 1",
            legislative_session="2026",
            _fl_house_session_number="113",
        )
    )
    source = page.get_source_from_input()
    assert isinstance(source, _FLHouseCookieProviderSource)
    assert source.retries == HouseSearchPage.HOUSE_SEARCH_MAX_ATTEMPTS


def test_cookie_provider_source_attaches_cached_cookies_and_real_user_agent():
    from unittest import mock

    source = _FLHouseCookieProviderSource(
        "https://flhouse.gov/Sections/Bills/billsdetail.aspx?BillId=1", verify=False
    )
    fake_scraper = mock.Mock()
    fake_scraper.request.return_value = mock.Mock(content=b"real content, no block markers")

    with mock.patch(
        "fl.bills.RESILIENCE_PROFILES"
    ) as fake_profiles:
        fake_profile = fake_profiles.__getitem__.return_value
        fake_profile.cookie_provider.fetch_with_retry.side_effect = (
            lambda do_request: do_request(
                {"session_cookie_mfhp": "real-cookie-value"}, "Real Chrome UA"
            )
        )
        response = source.get_response(fake_scraper)

    assert response.content == b"real content, no block markers"
    fake_scraper.request.assert_called_once()
    call_kwargs = fake_scraper.request.call_args.kwargs
    assert call_kwargs["cookies"] == {"session_cookie_mfhp": "real-cookie-value"}
    assert call_kwargs["headers"]["User-Agent"] == "Real Chrome UA"


def test_cookie_provider_source_raises_wafblockdetected_on_block_page():
    from unittest import mock
    from openstates.utils.cookie_provider import WafBlockDetected

    source = _FLHouseCookieProviderSource(
        "https://flhouse.gov/Sections/Bills/billsdetail.aspx?BillId=1", verify=False
    )
    fake_scraper = mock.Mock()
    fake_scraper.request.return_value = mock.Mock(content=b"Request Rejected")

    with mock.patch("fl.bills.RESILIENCE_PROFILES") as fake_profiles:
        fake_profile = fake_profiles.__getitem__.return_value
        fake_profile.cookie_provider.fetch_with_retry.side_effect = (
            lambda do_request: do_request({"session_cookie_mfhp": "stale"}, "Some UA")
        )

        with pytest.raises(WafBlockDetected):
            source.get_response(fake_scraper)


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-774: on 11-22 flhouse.gov redirect-looped every visitor for about 7 minutes. The plain
# request got "Exceeded 30 redirects", the cookie re-visit got the browser's
# net::ERR_TOO_MANY_REDIRECTS, and that stopped the whole session's collection. These run the
# real CookieProvider (core) with a fake browser visit and a fake site: no waiting, no live site.
# ═══════════════════════════════════════════════════════════════════════════

REDIRECT_LOOP = (
    "Page.goto: net::ERR_TOO_MANY_REDIRECTS at "
    "https://flhouse.gov/Sections/Bills/bills.aspx"
)


class _FakeFloridaHouse:
    """The site as the scraper meets it: the next `down_requests` plain visits and
    `down_warm_ups` cookie visits fail the way they did on 11-22, then it answers."""

    def __init__(self, down_requests=0, down_warm_ups=0):
        self.down_requests = down_requests
        self.down_warm_ups = down_warm_ups
        self.warm_ups = 0
        self.requests = 0

    def warm_up(self, url):
        from playwright.sync_api import Error as PlaywrightError

        self.warm_ups += 1
        if self.down_warm_ups > 0:
            self.down_warm_ups -= 1
            raise PlaywrightError(REDIRECT_LOOP)
        cookie = {
            "name": "session_cookie_mfhp",
            "value": f"fresh-{self.warm_ups}",
            "expires": 0,
        }
        return [cookie], "Real Chrome UA"

    def request(self, **kwargs):
        self.requests += 1
        if self.down_requests > 0:
            self.down_requests -= 1
            raise requests.exceptions.TooManyRedirects("Exceeded 30 redirects.")
        return SimpleNamespace(content=b"real content")


def _source_against(site, monkeypatch, tmp_path, cached_cookie=True):
    import json
    import time as real_time
    from openstates.utils.cookie_provider import CookieProvider

    cache = tmp_path / "fl_waf_cookies.json"
    provider = CookieProvider(
        name="fl",
        warm_up_url="https://flhouse.gov/Sections/Bills/bills.aspx",
        cookie_names=("session_cookie_mfhp",),
        cache_path=str(cache),
        warm_up_func=site.warm_up,
    )
    if cached_cookie:  # a long run's cookie from before the outage
        cache.write_text(
            json.dumps(
                {
                    "session_cookie_mfhp": {
                        "value": "old",
                        "expires": real_time.time() + 3600,
                    },
                    "_meta": {"user_agent": "Real Chrome UA"},
                }
            )
        )
    waits = []
    monkeypatch.setattr("fl.bills.time.sleep", waits.append)
    monkeypatch.setattr(
        "fl.bills.RESILIENCE_PROFILES",
        {"fl": SimpleNamespace(cookie_provider=provider)},
    )
    source = _FLHouseCookieProviderSource(
        "https://flhouse.gov/Sections/Bills/bills.aspx?BillNumber=1", verify=False
    )
    return source, SimpleNamespace(request=site.request), waits


def test_a_long_run_outlasts_the_redirect_loop_and_carries_on(monkeypatch, tmp_path):
    # 11-22, the 2024 run: the plain visit loops, the cookie re-visit loops, then the site is back
    site = _FakeFloridaHouse(down_requests=1, down_warm_ups=1)
    source, scraper, waits = _source_against(site, monkeypatch, tmp_path)
    assert source.get_response(scraper).content == b"real content"
    assert waits == [60]
    assert (site.warm_ups, site.requests) == (2, 2)


def test_a_page_that_still_loops_after_a_good_cookie_visit_is_tried_again(
    monkeypatch, tmp_path
):
    # the cookie visit works but the search page loops on both of fetch_with_retry's requests
    site = _FakeFloridaHouse(down_requests=2)
    source, scraper, waits = _source_against(site, monkeypatch, tmp_path)
    assert source.get_response(scraper).content == b"real content"
    assert waits == [60]
    assert (site.warm_ups, site.requests) == (1, 3)


def test_a_new_run_whose_first_cookie_visits_fail_carries_on(monkeypatch, tmp_path):
    # 11-22, the 2025 and 2026 runs: a new task, no cookie yet, and the first visits loop
    site = _FakeFloridaHouse(down_warm_ups=2)
    source, scraper, waits = _source_against(
        site, monkeypatch, tmp_path, cached_cookie=False
    )
    assert source.get_response(scraper).content == b"real content"
    assert waits == [60, 180]
    assert (site.warm_ups, site.requests) == (3, 1)


def test_a_site_that_stays_down_gives_up_after_the_last_try(
    monkeypatch, tmp_path, caplog
):
    from playwright.sync_api import Error as PlaywrightError
    from fl.bills import FLHOUSE_OUTAGE_WAITS

    site = _FakeFloridaHouse(down_requests=99, down_warm_ups=99)
    source, scraper, waits = _source_against(site, monkeypatch, tmp_path)
    with pytest.raises(PlaywrightError):
        source.get_response(scraper)
    assert waits == list(FLHOUSE_OUTAGE_WAITS)
    assert sum(waits) > 7 * 60  # longer than the 11-22 outage
    assert (site.warm_ups, site.requests) == (4, 1)  # the 4th try really happened
    assert "after 4 tries" in caplog.text and "giving up" in caplog.text


def test_a_page_that_keeps_looping_gives_up_with_the_redirect_error(
    monkeypatch, tmp_path
):
    # the cookie visits work every time; the search page loops on every request
    from openstates.utils.cookie_provider import WafBlockDetected
    from fl.bills import FLHOUSE_OUTAGE_WAITS

    site = _FakeFloridaHouse(down_requests=99)
    source, scraper, waits = _source_against(site, monkeypatch, tmp_path)
    with pytest.raises(WafBlockDetected) as raised:
        source.get_response(scraper)
    assert isinstance(raised.value.__cause__, requests.exceptions.TooManyRedirects)
    assert waits == list(FLHOUSE_OUTAGE_WAITS)
    assert site.requests == 8  # 4 tries, each a request and one re-warmed request


def test_the_site_back_on_the_last_try_carries_on(monkeypatch, tmp_path):
    # down through all three waits, answering on the 4th try
    site = _FakeFloridaHouse(down_warm_ups=3)
    source, scraper, waits = _source_against(
        site, monkeypatch, tmp_path, cached_cookie=False
    )
    assert source.get_response(scraper).content == b"real content"
    assert waits == [60, 180, 600]
    assert (site.warm_ups, site.requests) == (4, 1)


def test_a_normal_visit_has_no_wait_and_no_extra_cookie_visit(monkeypatch, tmp_path):
    site = _FakeFloridaHouse()
    source, scraper, waits = _source_against(site, monkeypatch, tmp_path)
    assert source.get_response(scraper).content == b"real content"
    assert waits == []
    assert (site.warm_ups, site.requests) == (0, 1)


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-123: warn when a requested bill_no matched nothing.
#
# FL is the awkward one of the five this ticket covers: it is a spatula
# page-based scraper, so the bill_no comparison lives in
# BillList.process_item() (which raises SkipItem per non-matching row), not in
# FlBillScraper.scrape(). The matched set therefore has to travel back out to
# scrape() to be diffed. It does so via the BillList input dict, which spatula
# hands to every paginated page *by reference* (Page._paginate does
# `type(self)(self.input, source=next_source)`), so one shared set collects
# matches from every list page. test_matched_bill_nos_accumulates_across_
# paginated_list_pages below pins that reference-sharing property, since the
# whole approach depends on it.
# ═══════════════════════════════════════════════════════════════════════════

import collections  # noqa: E402

from fl.bills import BillList, FlBillScraper  # noqa: E402
from fl import Florida  # noqa: E402
from spatula.pages import SkipItem  # noqa: E402
from spatula import URL  # noqa: E402


BILL_LIST_ROW_HTML = """
<table><tbody>
<tr>
  <th><a href="/Session/Bill/2026/53">{bill_id}</a></th>
  <td>A bill about testing</td>
  <td>Some committee</td>
  <td>3/1/2026</td>
</tr>
</tbody></table>
"""


def _bill_list_anchor(bill_id):
    root = lxml.html.fromstring(BILL_LIST_ROW_HTML.format(bill_id=bill_id))
    return root.xpath("//th/a")[0]


def _make_bill_list(bill_nos, matched_bill_nos):
    page = BillList(
        {
            "session": "2026",
            "house_session_number": "104",
            "start": None,
            "bill_nos": bill_nos,
            "matched_bill_nos": matched_bill_nos,
            # FlBillScraper.scrape() fetches the subjects PDF once and hands it to every
            # page of the list; process_item() reads it after the bill_no check.
            "subjects": collections.defaultdict(set),
        }
    )
    return page


def test_process_item_records_a_matching_bill_no_as_matched():
    matched = set()
    page = _make_bill_list({"HB53"}, matched)

    page.process_item(_bill_list_anchor("HB 53"))

    assert matched == {"HB53"}


def test_process_item_skips_and_does_not_record_a_non_matching_bill_no():
    matched = set()
    page = _make_bill_list({"HB53"}, matched)

    with pytest.raises(SkipItem):
        page.process_item(_bill_list_anchor("HB 999"))

    assert matched == set()


def test_process_item_records_match_despite_spacing_and_case_difference():
    # The list page's own "HB 53" must satisfy a requested "hb53" -- the matched
    # set has to be keyed the same way the comparison is, or the diff in scrape()
    # would warn about a bill it actually just scraped.
    matched = set()
    page = _make_bill_list({"HB53"}, matched)

    page.process_item(_bill_list_anchor("HB   53"))

    assert matched == {"HB53"}


def test_matched_bill_nos_accumulates_across_paginated_list_pages():
    # Reproduces what spatula's Page._paginate does between list pages, to prove
    # matches found on page 2 land in the same set FlBillScraper.scrape() holds.
    matched = set()
    page_one = _make_bill_list({"HB53", "SB99"}, matched)
    page_two = type(page_one)(page_one.input, source=URL("https://example.invalid/2"))

    page_one.process_item(_bill_list_anchor("HB 53"))
    page_two.process_item(_bill_list_anchor("SB 99"))

    assert matched == {"HB53", "SB99"}


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-1468: pin the start= cutoff on the bill list. process_item skips a row only when
# its last action is strictly before start. The collector (ddp-open-states OPEN-1467) hands
# every scraper a start lowered by a margin (default 7 days); these tests pin what this
# scraper does with whatever start it receives, so that margin keeps working: the same row
# that is skipped at start is processed when start is 7 days earlier. Rows follow the real
# list's shape: th/a, then the title, committee and last-action tds (the third td is read).
# ═══════════════════════════════════════════════════════════════════════════

from datetime import datetime, timedelta  # noqa: E402

CUTOFF_START = datetime(2026, 11, 22, 1, 0, 44)


def _row_with_last_action(last_action_text):
    html = (
        "<table><tbody><tr>"
        '<th><a href="/Session/Bill/2027/22">SB 22</a></th>'
        "<td>A bill about testing</td><td>Some committee</td>"
        "<td>{}</td></tr></tbody></table>"
    ).format(last_action_text)
    return lxml.html.fromstring(html).xpath("//th/a[contains(@href,'/Session/Bill/')]")[
        0
    ]


def _is_skipped(start, last_action_text):
    page = _make_bill_list(None, None)
    page.input["start"] = start
    try:
        page.process_item(_row_with_last_action(last_action_text))
    except SkipItem:
        return True
    return False


def test_start_row_before_start_is_skipped():
    assert _is_skipped(CUTOFF_START, "11/20/2026")


def test_start_row_at_exactly_start_midnight_is_not_skipped():
    # a date-only row counts as midnight; a start of exactly that midnight keeps it
    assert not _is_skipped(datetime(2026, 11, 22), "11/22/2026")


def test_start_comparison_is_exact_datetime_not_calendar_date():
    # a date-only row is midnight, so against a start later the same day it is already
    # before start and is skipped (CUTOFF_START is 01:00:44). Pinned as the current rule;
    # it is why the collector's margin matters for a bill listed on its last-action day.
    assert _is_skipped(CUTOFF_START, "11/22/2026")


def test_start_row_after_start_is_not_skipped():
    assert not _is_skipped(CUTOFF_START, "11/23/2026")


def test_start_skip_message_names_the_row_and_the_date():
    page = _make_bill_list(None, None)
    page.input["start"] = CUTOFF_START
    with pytest.raises(SkipItem) as excinfo:
        page.process_item(_row_with_last_action("8/7/2026"))
    assert "SB 22" in str(excinfo.value)
    assert "8/7/2026" in str(excinfo.value)


def test_no_start_skips_nothing():
    assert not _is_skipped(None, "8/7/2026")


def test_start_row_without_a_parseable_date_is_not_skipped():
    assert not _is_skipped(CUTOFF_START, "")
    assert not _is_skipped(CUTOFF_START, "no date here")
    assert not _is_skipped(CUTOFF_START, "13/45/2026")


def test_start_seven_days_earlier_processes_the_row_that_was_skipped():
    # the central margin's effect: a row listed late (last action 3 days before start) is
    # skipped at start, and read again once start is handed in 7 days earlier
    last_action = (CUTOFF_START - timedelta(days=3)).strftime("%-m/%-d/%Y")
    assert _is_skipped(CUTOFF_START, last_action)
    assert not _is_skipped(CUTOFF_START - timedelta(days=7), last_action)
    # a row older than the margin is still skipped at the lowered start
    old = (CUTOFF_START - timedelta(days=10)).strftime("%-m/%-d/%Y")
    assert _is_skipped(CUTOFF_START - timedelta(days=7), old)


class _FakeSubjectPDF:
    instances = []

    def __init__(self, page_input):
        self.page_input = page_input
        self.subjects = collections.defaultdict(set)
        type(self).instances.append(self)

    def do_scrape(self, scraper=None):
        return iter([self.subjects])


class _FakeBillIdList:
    identifiers = ["SB 2", "SJR 318", "HB 11A"]

    def __init__(self, page_input):
        self.page_input = page_input

    def do_scrape(self, scraper=None):
        return iter(self.identifiers)


def _make_scraper_for_scrape(monkeypatch, walk):
    """FlBillScraper.scrape() with everything before/around the list walk stubbed.

    `walk` receives the BillList and stands in for _process_bill_list, letting a
    test say exactly which requested numbers the walk managed to match.
    """
    scraper = FlBillScraper(Florida(), "/tmp/")
    monkeypatch.setattr(scraper, "get_house_session_number", lambda session: "104")
    monkeypatch.setattr(scraper, "_create_fresh_session", lambda: None)
    monkeypatch.setattr(scraper, "_process_bill_list", walk)
    # scrape() fetches the subjects PDF up front; never touch the network in a unit test
    monkeypatch.setattr("fl.bills.SubjectPDF", _FakeSubjectPDF)
    # OPEN-642: and the session's bill identifiers (BillIdList walks the same list pages)
    monkeypatch.setattr("fl.bills.BillIdList", _FakeBillIdList)

    warnings = []
    monkeypatch.setattr(scraper, "warning", lambda msg: warnings.append(msg))
    return scraper, warnings


def test_scrape_warns_on_unmatched_bill_no(monkeypatch):
    def walk(bill_list):
        bill_list.input["matched_bill_nos"].add("HB53")
        return iter(())

    scraper, warnings = _make_scraper_for_scrape(monkeypatch, walk)

    list(scraper.scrape(session="2026", bill_no="HB53,HB404"))

    assert any("HB404" in msg for msg in warnings)
    assert not any("HB53" in msg for msg in warnings)
    assert any("2026" in msg for msg in warnings)


def test_scrape_does_not_warn_when_every_requested_bill_no_matched(monkeypatch):
    def walk(bill_list):
        bill_list.input["matched_bill_nos"].update({"HB53", "SB99"})
        return iter(())

    scraper, warnings = _make_scraper_for_scrape(monkeypatch, walk)

    list(scraper.scrape(session="2026", bill_no="HB53,SB99"))

    assert warnings == []


def test_scrape_without_bill_no_never_warns(monkeypatch):
    # bill_no is unset on every scheduled production run -- that path must not
    # gain any new warning behaviour.
    def walk(bill_list):
        return iter(())

    scraper, warnings = _make_scraper_for_scrape(monkeypatch, walk)

    list(scraper.scrape(session="2026"))

    assert warnings == []


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-402: upstream openstates-scrapers #5880 / #5836 brought into the fork.
# ═══════════════════════════════════════════════════════════════════════════


def test_scrape_fetches_the_subjects_pdf_once_and_hands_it_to_the_bill_list(monkeypatch):
    # #5880: BillList used to declare SubjectPDF as a spatula dependency, which fetched the
    # subjects PDF again for the list pages and again after every restarted walk.
    _FakeSubjectPDF.instances.clear()
    seen = []

    def walk(bill_list):
        seen.append(bill_list.input["subjects"])
        return iter(())

    scraper, _ = _make_scraper_for_scrape(monkeypatch, walk)
    list(scraper.scrape(session="2026"))

    assert len(_FakeSubjectPDF.instances) == 1
    assert _FakeSubjectPDF.instances[0].page_input == {"session": "2026"}
    assert seen == [_FakeSubjectPDF.instances[0].subjects]
    assert BillList.dependencies == {}  # no SubjectPDF dependency any more


def test_patched_get_response_gives_every_request_a_default_timeout(monkeypatch):
    # #5880: spatula/scrapelib default to no timeout, so a stalled connection hung the scrape
    import fl.bills as fl_bills

    monkeypatch.setattr(fl_bills, "original_get_response", lambda self, scraper: "response")
    monkeypatch.setattr(fl_bills, "add_random_delay", lambda *a, **k: None)

    no_timeout = URL("https://example.invalid/a")
    assert no_timeout.timeout is None
    assert fl_bills.patched_get_response(no_timeout, object()) == "response"
    assert no_timeout.timeout == 60

    explicit = URL("https://example.invalid/b", timeout=15)
    fl_bills.patched_get_response(explicit, object())
    assert explicit.timeout == 15  # an explicit timeout is kept


def test_cookie_provider_source_gets_the_same_default_timeout(monkeypatch):
    # Our flhouse.gov path overrides get_response, so it never reaches patched_get_response
    from unittest import mock

    def fetch(source):
        fake_scraper = mock.Mock()
        fake_scraper.request.return_value = mock.Mock(content=b"real content")
        with mock.patch("fl.bills.RESILIENCE_PROFILES") as profiles:
            profiles.__getitem__.return_value.cookie_provider.fetch_with_retry.side_effect = (
                lambda do_request: do_request({"c": "v"}, "UA")
            )
            source.get_response(fake_scraper)
        return fake_scraper.request.call_args.kwargs["timeout"]

    assert fetch(_FLHouseCookieProviderSource("https://flhouse.gov/x", verify=False)) == 60
    assert (
        fetch(_FLHouseCookieProviderSource("https://flhouse.gov/x", verify=False, timeout=20))
        == 20
    )


def _fl_text(*lines):
    return "\n".join(lines)


def _floor_vote(lines):
    from fl.bills import FloorVote
    from openstates.scrape import Bill

    page = FloorVote(
        {
            "date": "2026-02-10",
            "chamber": "lower",
            "bill": Bill("HB 1", "2026", "t", chamber="lower", classification="bill"),
        },
        source=URL("https://example.invalid/vote.pdf"),
    )
    page.text = _fl_text(*lines)
    (vote,) = list(page.process_page())
    return vote


def test_floor_vote_not_voting_member_with_an_accent_is_recorded():
    vote = _floor_vote(
        [
            "Calendar Page: 1",
            "",
            "",
            "",
            "Passage",
            "",
            "    Yeas - 1  Nays - 0  Not Voting - 1",
            "",
            "",
            "    Y Smith-12",
            "            López-45",
            "",
        ]
    )
    options = {(v["option"], v["voter_name"]) for v in vote.votes}
    assert ("yes", "Smith") in options
    assert ("not voting", "López") in options


def _upper_com_vote(member_lines):
    from fl.bills import UpperComVote
    from openstates.scrape import Bill

    page = UpperComVote(
        {
            "date": "2026-02-03",
            "bill": Bill("SB 1", "2026", "t", chamber="upper", classification="bill"),
        },
        source=URL("https://example.invalid/senate.pdf"),
    )
    page.text = _fl_text(
        "Senate Committee Vote Sheet",
        "Bill: SB 1",
        "Final Action: Favorable",
        "",
        "      Yea  Nay   Yea  Nay",
        *member_lines,
        "",
        "   3   0   TOTALS",
    )
    (vote,) = list(page.process_page())
    return vote


def test_upper_committee_vote_strips_a_trailing_vote_code_from_every_kind_of_name():
    # #5836: a name followed by lots of spaces and a code (VA vote after roll call, VC vote
    # change). The old code dropped single-word names ("Cruz ... VA") entirely, cut a word off
    # multi-word ones, and left "VC" on the name.
    vote = _upper_com_vote(
        [
            "   X   Smith",
            "   X   Cruz" + " " * 40 + "VA",
            "   X   De La Torre" + " " * 30 + "VC",
        ]
    )
    names = sorted(v["voter_name"] for v in vote.votes)
    assert names == ["Cruz", "De La Torre", "Smith"]


# House committee vote page, current flhouse.gov markup (upstream #5836). Synthetic: shaped
# from the XPaths upstream reads, because no real page is cached. A live smoke test of a real
# page is recorded on the PR.
def _house_vote_html(rows, vote_list_class="vote-list"):
    row_html = "".join(
        f'<div role="row"><span><span aria-hidden="true">{code}</span>'
        f'<span class="sr-only">word</span></span><span>{name}</span></div>'
        for code, name in rows
    )
    return f"""<html><body>
<span id="ctl00_MainContent_lblTotal">5</span>
<span id="ctl00_MainContent_lblDate">02/10/2026 08:30:00 AM</span>
<span id="ctl00_MainContent_lblYeas">2</span>
<span id="ctl00_MainContent_lblNays">1</span>
<span id="ctl00_MainContent_lblMissed">2</span>
<span id="ctl00_MainContent_lblCommittee">Health Committee</span>
<span id="ctl00_MainContent_lblAction">Favorable</span>
<div class="{vote_list_class}">
<div role="row" class="sr-only"><span>Vote</span><span>Member</span></div>
{row_html}
</div></body></html>""".encode()


def _house_com_vote(html):
    from openstates.scrape import Bill

    page = HouseComVote(Bill("HB 53", "2026", "t", chamber="lower", classification="bill"))
    page.source = SimpleNamespace(url="https://flhouse.gov/billvote.aspx?VoteId=1")
    page.root = lxml.html.fromstring(html)
    return page


def test_house_committee_vote_reads_members_from_the_current_markup():
    page = _house_com_vote(
        _house_vote_html(
            [("Y", "Smith"), ("Y", "Jones"), ("N", "Brown"), ("-", "Green"), ("(Y)", "White")]
        )
    )

    vote = page.process_page()

    got = {(v["option"], v["voter_name"]) for v in vote.votes}
    assert got == {
        ("yes", "Smith"),
        ("yes", "Jones"),
        ("no", "Brown"),
        ("not voting", "Green"),
        ("not voting", "White"),  # "(Y)" is shown as Did Not Vote and counted as missed
    }


def test_house_committee_vote_rejects_an_unknown_vote_code():
    page = _house_com_vote(_house_vote_html([("Q", "Smith")]))

    with pytest.raises(ValueError, match="Unknown vote type"):
        page.process_page()


def test_house_committee_vote_warns_when_no_member_row_matches(caplog):
    # The old markup (ul.vote-list/li) silently yielded a vote with tallies and no members for
    # 2,458 stored votes (OPEN-402). If the markup moves again this must not be silent.
    page = _house_com_vote(
        b"""<html><body>
<span id="ctl00_MainContent_lblTotal">5</span>
<span id="ctl00_MainContent_lblDate">02/10/2026 08:30:00 AM</span>
<span id="ctl00_MainContent_lblYeas">2</span><span id="ctl00_MainContent_lblNays">1</span>
<span id="ctl00_MainContent_lblMissed">2</span>
<span id="ctl00_MainContent_lblCommittee">Health Committee</span>
<span id="ctl00_MainContent_lblAction">Favorable</span>
<ul class="vote-list"><li><span>Y</span><span>Smith</span></li></ul>
</body></html>"""
    )

    with caplog.at_level("WARNING"):
        vote = page.process_page()

    assert vote is not None and vote.votes == []
    assert any("do not match the page's totals" in r.message for r in caplog.records)


def test_house_committee_vote_warns_on_a_partial_match_but_not_on_a_full_one(caplog):
    # declared 2 yes / 1 no / 2 not voting (see _house_vote_html)
    full = [("Y", "A"), ("Y", "B"), ("N", "C"), ("-", "D"), ("(Y)", "E")]
    with caplog.at_level("WARNING"):
        _house_com_vote(_house_vote_html(full)).process_page()
    assert not any("do not match" in r.message for r in caplog.records)

    with caplog.at_level("WARNING"):
        _house_com_vote(_house_vote_html(full[:3])).process_page()  # two rows never matched
    assert any("parsed (2, 1, 0), declared (2, 1, 2)" in r.message for r in caplog.records)


def test_scrape_fails_clearly_when_the_subjects_pdf_yields_nothing(monkeypatch):
    class _EmptySubjectPDF:
        def __init__(self, page_input):
            pass

        def do_scrape(self, scraper=None):
            return iter(())

    scraper, _ = _make_scraper_for_scrape(monkeypatch, lambda bill_list: iter(()))
    monkeypatch.setattr("fl.bills.SubjectPDF", _EmptySubjectPDF)

    with pytest.raises(ValueError, match="subjects PDF .* produced no subjects"):
        list(scraper.scrape(session="2026"))


# pm-review (OPEN-402): pin the retry arithmetic and that WAF-blocked flhouse.gov traffic never
# enters it (no real requests, sleeps are recorded, not slept).


def _recorded_sleeps(monkeypatch):
    sleeps = []
    monkeypatch.setattr("fl.utils.time.sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr("fl.utils.random.uniform", lambda a, b: 1.0)  # no jitter
    return sleeps


def test_patched_get_response_gives_up_after_seven_attempts_with_the_expected_waits(monkeypatch):
    import fl.bills as fl_bills
    from requests.exceptions import Timeout

    sleeps = _recorded_sleeps(monkeypatch)
    calls = []

    def always_times_out(self, scraper):
        calls.append(1)
        raise Timeout("stalled")

    monkeypatch.setattr(fl_bills, "original_get_response", always_times_out)
    monkeypatch.setattr(fl_bills, "add_random_delay", lambda *a, **k: None)

    with pytest.raises(Timeout):
        fl_bills.patched_get_response(URL("https://example.invalid/x"), object())

    assert len(calls) == 7  # the first try and 6 retries
    assert sleeps == [30, 60, 120, 240, 480, 600]  # about 25.5 minutes of waiting in all


def test_a_waf_block_on_flhouse_gov_is_not_retried_by_the_long_outage_wait(monkeypatch):
    from unittest import mock
    from openstates.utils.cookie_provider import WafBlockDetected

    sleeps = _recorded_sleeps(monkeypatch)
    source = _FLHouseCookieProviderSource("https://flhouse.gov/x", verify=False)
    fake_scraper = mock.Mock()
    fake_scraper.request.return_value = mock.Mock(content=b"Request Rejected")

    with mock.patch("fl.bills.RESILIENCE_PROFILES") as profiles:
        profiles.__getitem__.return_value.cookie_provider.fetch_with_retry.side_effect = (
            lambda do_request: do_request({"c": "stale"}, "UA")
        )
        with pytest.raises(WafBlockDetected):
            source.get_response(fake_scraper)

    assert fake_scraper.request.call_count == 1  # one request, not seven
    assert sleeps == []  # and no backoff sleep


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-402: what our flhouse.gov cookie handling guarantees, tested end to end.
#
# The tests above replace the whole cookie provider with a mock, so none of them can notice
# the property OPEN-27 / OPEN-84 exist for: a scrape that runs longer than the WAF cookie's
# ~1 hour life must never keep presenting an expired cookie. These use a REAL CookieProvider
# (real disk cache, real expiry check) with a fake warm-up and a fake clock, driven through
# the live source, _FLHouseCookieProviderSource.
#
# Guarantees (each pinned below):
#   G1  a cached cookie past its own expiry is never sent; a freshly warmed one is
#   G2  one scrape longer than the cookie's life re-warms and keeps getting real content
#   G3  a valid cookie is reused: no re-warm per request (no hammering of the WAF)
#   G4  a block page re-warms once and retries with the fresh cookie and its own User-Agent;
#       a second block is raised, not retried a third time
#   G5  every request gets a 60 s default timeout (see test above)
# ═══════════════════════════════════════════════════════════════════════════

import json  # noqa: E402

import fl.bills as fl_bills  # noqa: E402
from openstates.utils import cookie_provider as cookie_provider_module  # noqa: E402
from openstates.utils.cookie_provider import CookieProvider, WafBlockDetected  # noqa: E402

_FL_COOKIE = "session_cookie_mfhp"


class _Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def time(self):
        return self.now


def _fl_harness(tmp_path, monkeypatch, responses):
    """A real CookieProvider whose warm-up mints cookie 'fresh-N' (valid 3600 s from the fake
    clock) and a scraper that records what each request sent. Returns (source, clock, warms,
    sent, cache_path)."""
    from unittest import mock

    clock = _Clock()
    monkeypatch.setattr(cookie_provider_module, "time", clock)
    warms = []

    def warm_up(_url):
        warms.append(clock.now)
        n = len(warms)
        return (
            [{"name": _FL_COOKIE, "value": f"fresh-{n}", "expires": clock.now + 3600}],
            f"UA-{n}",
        )

    cache_path = str(tmp_path / "fl_cookies.json")
    provider = CookieProvider("fl-test", "https://flhouse.gov/", [_FL_COOKIE], cache_path, warm_up_func=warm_up)
    monkeypatch.setattr(fl_bills, "RESILIENCE_PROFILES", {"fl": SimpleNamespace(cookie_provider=provider)})

    sent = []
    queue = list(responses)

    def request(**kwargs):
        sent.append((kwargs["cookies"][_FL_COOKIE], kwargs["headers"]["User-Agent"]))
        return mock.Mock(content=queue.pop(0) if queue else b"real content")

    scraper = mock.Mock()
    scraper.request.side_effect = request
    source = _FLHouseCookieProviderSource("https://flhouse.gov/x", verify=False)
    return source, scraper, clock, warms, sent, cache_path


def test_g1_a_cached_cookie_past_its_expiry_is_never_sent(tmp_path, monkeypatch):
    source, scraper, clock, warms, sent, cache_path = _fl_harness(tmp_path, monkeypatch, [])
    with open(cache_path, "w") as f:
        json.dump(
            {_FL_COOKIE: {"value": "stale", "expires": clock.now - 10}, "_meta": {"user_agent": "old-UA"}}, f
        )

    source.get_response(scraper)

    assert sent == [("fresh-1", "UA-1")]
    assert len(warms) == 1


def test_g2_g3_a_scrape_longer_than_the_cookies_life_rewarms_and_reuses_in_between(tmp_path, monkeypatch):
    source, scraper, clock, warms, sent, _ = _fl_harness(tmp_path, monkeypatch, [])

    source.get_response(scraper)  # t = 0: cold, warms
    clock.now += 100
    source.get_response(scraper)  # still valid: reused, no second warm-up
    clock.now += 3000
    source.get_response(scraper)  # t = 3100 s: still valid
    assert len(warms) == 1
    assert {cookie for cookie, _ in sent} == {"fresh-1"}

    clock.now += 600  # t = 3700 s: past the hour -- the old cookie must not go out again
    source.get_response(scraper)
    clock.now += 100
    source.get_response(scraper)

    assert [cookie for cookie, _ in sent] == ["fresh-1", "fresh-1", "fresh-1", "fresh-2", "fresh-2"]
    assert len(warms) == 2


def test_g4_a_block_page_rewarms_once_and_retries_with_the_fresh_cookie_and_agent(tmp_path, monkeypatch):
    source, scraper, clock, warms, sent, _ = _fl_harness(tmp_path, monkeypatch, [WAF_REJECTED_HTML, b"real content"])

    response = source.get_response(scraper)

    assert response.content == b"real content"
    assert sent == [("fresh-1", "UA-1"), ("fresh-2", "UA-2")]
    assert len(warms) == 2


def test_g4_a_second_block_is_raised_not_retried_again(tmp_path, monkeypatch):
    source, scraper, clock, warms, sent, _ = _fl_harness(
        tmp_path, monkeypatch, [WAF_REJECTED_HTML, WAF_REJECTED_HTML, b"never reached"]
    )

    with pytest.raises(WafBlockDetected):
        source.get_response(scraper)

    assert len(sent) == 2 and len(warms) == 2


def test_scrape_hands_the_sessions_bill_identifiers_to_the_list(monkeypatch):
    # OPEN-642: the Related Bills table writes "S 318"; scrape() reads every identifier first, so the bill pages
    # can name it SJR 318.
    seen = {}

    def walk(bill_list):
        seen.update(bill_list.input["bill_ids"])
        return iter(())

    scraper, _ = _make_scraper_for_scrape(monkeypatch, walk)

    list(scraper.scrape(session="2026"))

    assert seen == {("S", "2"): "SB 2", ("S", "318"): "SJR 318", ("H", "11"): "HB 11A"}
