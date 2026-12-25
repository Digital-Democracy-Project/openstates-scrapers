import logging
import os
import re
import tempfile

import lxml.html
import pytest
import scrapelib

from mi._waf_circuit_breaker import MAX_CONSECUTIVE_WAF_BLOCKS
from mi.bills import MIBillScraper
from openstates.exceptions import ScrapeError
from openstates.scrape import Bill
from openstates.utils.cookie_provider import WafBlockDetected

# Minimal valid bill page -- just enough structure for scrape_bill() to parse
# a Bill successfully once the WAF-block circuit breaker lets it through.
VALID_BILL_HTML = b"""
<html><body>
<div id="ObjectSubject">A bill about testing</div>
<h1 id="BillHeading">House Bill No. 1</h1>
<div id="History"><table><tbody></tbody></table></div>
</body></html>
"""

BILL_URL = "https://legislature.mi.gov/Bills/Bill?ObjectName=2025-HB-0001"


def _make_scraper():
    return MIBillScraper(None, tempfile.mkdtemp())


def _always_blocked(monkeypatch):
    monkeypatch.setattr(
        "mi.bills.mi_waf_get",
        lambda request_func: (_ for _ in ()).throw(WafBlockDetected("blocked")),
    )


def test_scrape_bill_skips_and_continues_below_threshold(monkeypatch):
    scraper = _make_scraper()
    _always_blocked(monkeypatch)

    result = list(scraper.scrape_bill("2025-2026", "HB 0001", BILL_URL))

    assert result == []
    assert scraper._consecutive_waf_blocks == 1


def test_scrape_bill_aborts_after_max_consecutive_blocks(monkeypatch):
    scraper = _make_scraper()
    _always_blocked(monkeypatch)

    for _ in range(MAX_CONSECUTIVE_WAF_BLOCKS - 1):
        result = list(scraper.scrape_bill("2025-2026", "HB 0001", BILL_URL))
        assert result == []

    with pytest.raises(ScrapeError):
        list(scraper.scrape_bill("2025-2026", "HB 0001", BILL_URL))

    assert scraper._consecutive_waf_blocks == MAX_CONSECUTIVE_WAF_BLOCKS


def test_scrape_bill_resets_counter_after_successful_fetch(monkeypatch):
    scraper = _make_scraper()

    class FakeResponse:
        content = VALID_BILL_HTML

    calls = {"count": 0}

    def flaky_then_success(request_func):
        calls["count"] += 1
        if calls["count"] <= 2:
            raise WafBlockDetected("blocked")
        return FakeResponse()

    monkeypatch.setattr("mi.bills.mi_waf_get", flaky_then_success)

    # Two blocks (below threshold), then a successful fetch -- must yield the
    # bill and reset the counter, not carry the near-threshold count forward.
    list(scraper.scrape_bill("2025-2026", "HB 0001", BILL_URL))
    list(scraper.scrape_bill("2025-2026", "HB 0001", BILL_URL))
    bills = list(scraper.scrape_bill("2025-2026", "HB 0001", BILL_URL))

    assert len(bills) == 1
    assert bills[0].identifier == "HB 0001"
    assert scraper._consecutive_waf_blocks == 0

    # Confirms the reset actually took effect: a single subsequent block must
    # not abort (only 1 of MAX_CONSECUTIVE_WAF_BLOCKS since the reset).
    monkeypatch.setattr(
        "mi.bills.mi_waf_get",
        lambda request_func: (_ for _ in ()).throw(WafBlockDetected("blocked")),
    )
    result = list(scraper.scrape_bill("2025-2026", "HB 0001", BILL_URL))
    assert result == []
    assert scraper._consecutive_waf_blocks == 1


# --- OPEN-30: parse_roll_call()/scrape_votes() failure-path coverage ---
#
# Before OPEN-30, parse_roll_call()'s except block just logged and returned
# None on scrapelib.HTTPError/WafBlockDetected -- invisible to
# _consecutive_waf_blocks, the abort threshold, and OPEN-22's escalation
# history. These tests mirror the scrape_bill()/scrape_event_page() shape
# above, applied to the per-vote-document fetch.

ROLL_CALL_URL = "https://legislature.mi.gov/documents/2025-2026/Journal/House/htm/2025-HJ-07-03-300.htm"

# Minimal valid roll-call journal document -- just enough <p> structure for
# parse_roll_call() to find "Roll Call No. 1", collect a Yeas and a Nays
# piece, then stop at the next "In The Chair:" marker.
VALID_ROLL_CALL_HTML = """
<html><body>
<p>In The Chair: Speaker Someone</p>
<p>Roll Call No. 1</p>
<p>Yeas</p>
<p>  Smith    Jones  </p>
<p>Nays</p>
<p>  Doe  </p>
<p>In The Chair: Someone Else</p>
</body></html>
"""

# scrape_votes()'s History-table page with a single roll-call row, wired to
# ROLL_CALL_URL's objectname via the journal link's ObjectName param.
HISTORY_PAGE_WITH_ONE_VOTE_HTML = b"""
<html><body>
<div id="History"><table><tbody>
<tr>
<td>07/03/2026</td>
<td><a href="https://legislature.mi.gov/mileg.aspx?page=getObject&objectName=2025-HJ-07-03-300">HJ 123</a></td>
<td>Roll Call #300 YEAS 55 NAYS 45</td>
</tr>
</tbody></table></div>
</body></html>
"""


class FakeVoteResponse:
    def __init__(self, text, encoding="utf-8"):
        self.text = text
        # parse_roll_call() parses the bytes (upstream #5889: journals are UTF-8 but the
        # response headers do not say so), so the fake has to carry them too.
        self.content = text.encode(encoding)


def test_parse_roll_call_registers_waf_block_on_waf_block_detected(monkeypatch):
    scraper = _make_scraper()
    _always_blocked(monkeypatch)

    result = scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")

    assert result is None
    assert scraper._consecutive_waf_blocks == 1


def test_parse_roll_call_notes_the_skipped_roll_call_for_the_importer(monkeypatch):
    """OPEN-1823: a blocked roll call below the abort threshold is on record (the scrape then
    writes a marker and the import keeps stored votes); a roll call that was read is not."""
    from openstates.utils import scrape_incomplete

    scrape_incomplete.reset_skipped_items()
    scraper = _make_scraper()
    _always_blocked(monkeypatch)
    scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
    assert len(scrape_incomplete.take_skipped_items()) == 1

    monkeypatch.setattr(
        "mi.bills.mi_waf_get",
        lambda request_func: FakeVoteResponse(VALID_ROLL_CALL_HTML),
    )
    scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
    assert scrape_incomplete.take_skipped_items() == []


def test_parse_roll_call_registers_waf_block_on_http_error(monkeypatch):
    scraper = _make_scraper()

    class FakeHTTPResponse:
        status_code = 503
        url = ROLL_CALL_URL
        text = "Service Unavailable"

    http_error = scrapelib.HTTPError(FakeHTTPResponse())
    monkeypatch.setattr(
        "mi.bills.mi_waf_get",
        lambda request_func: (_ for _ in ()).throw(http_error),
    )

    result = scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")

    assert result is None
    assert scraper._consecutive_waf_blocks == 1


def test_parse_roll_call_aborts_after_max_consecutive_blocks(monkeypatch):
    scraper = _make_scraper()
    _always_blocked(monkeypatch)

    for _ in range(MAX_CONSECUTIVE_WAF_BLOCKS - 1):
        result = scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
        assert result is None

    with pytest.raises(ScrapeError):
        scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")

    assert scraper._consecutive_waf_blocks == MAX_CONSECUTIVE_WAF_BLOCKS


def test_parse_roll_call_resets_counter_after_successful_fetch(monkeypatch):
    scraper = _make_scraper()
    calls = {"count": 0}

    def flaky_then_success(request_func):
        calls["count"] += 1
        if calls["count"] <= 2:
            raise WafBlockDetected("blocked")
        return FakeVoteResponse(VALID_ROLL_CALL_HTML)

    monkeypatch.setattr("mi.bills.mi_waf_get", flaky_then_success)

    # Two blocks (below threshold), then a successful fetch -- must parse the
    # vote and reset the counter, not carry the near-threshold count forward.
    scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
    scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
    results = scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")

    assert results["yes"] == ["Smith", "Jones"]
    assert results["no"] == ["Doe"]
    assert scraper._consecutive_waf_blocks == 0

    # Confirms the reset actually took effect: a single subsequent block must
    # not abort (only 1 of MAX_CONSECUTIVE_WAF_BLOCKS since the reset).
    _always_blocked(monkeypatch)
    result = scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
    assert result is None
    assert scraper._consecutive_waf_blocks == 1


def test_scrape_votes_skips_vote_on_persistent_fetch_failure_but_continues(monkeypatch):
    # End-to-end through scrape_votes() (not just parse_roll_call() in
    # isolation) -- proves a persistently-blocked per-vote fetch yields no
    # VoteEvent (not a crash) while making the failure visible via the shared
    # circuit-breaker counter, instead of silently disappearing (OPEN-30 AC2).
    scraper = _make_scraper()
    _always_blocked(monkeypatch)

    bill = Bill(
        "HB 0001",
        "2025-2026",
        "A bill about testing",
        chamber="lower",
        classification="bill",
    )
    page = lxml.html.fromstring(HISTORY_PAGE_WITH_ONE_VOTE_HTML)

    votes = list(scraper.scrape_votes(bill, page))

    assert votes == []
    assert scraper._consecutive_waf_blocks == 1


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-81: bill_no= targeting -- scopes scrape() to just the requested bill(s)
# within the one search-results fetch, instead of every matching bill.
# ═══════════════════════════════════════════════════════════════════════════

# Real search-result link text is short form ("HB 0001 of 2025"), confirmed live against
# legislature.mi.gov -- distinct from the bill *detail* page's <h1 id="BillHeading"> long-form
# heading ("House Bill No. 1") used elsewhere in this file. Conflating the two was a real bug
# caught by a live test (OPEN-81): the original version of this fixture used the long form,
# which made _mi_bill_id_to_no() match nothing against a real search page and yielded zero bills.
# OPEN-134: rows now carry the two further cells the real results page has -- Type in td[2] and
# the description ending in "Last Action: <text>" in td[3]. Previously each row was a bare link
# cell, which no longer models the page: the scraper reads recency off td[3] and refuses to make
# skip decisions when a page that lists bills yields no parseable last actions. Adding them keeps
# these fixtures a faithful model of the page rather than a shape the site never serves.
SEARCH_RESULTS_HTML = b"""
<html><body>
<div class="tableScrollWrapper">
<table><tbody>
<tr><td><a href="/Bills/Bill?objectName=2025-HB-4023">HB 4023 of 2025</a></td>
    <td>House Bill</td>
    <td>An act about something.<br />Last Action: referred to Committee on Rules</td></tr>
<tr><td><a href="/Bills/Bill?objectName=2025-SB-0205">SB 0205 of 2025</a></td>
    <td>Senate Bill</td>
    <td>An act about something else.<br />Last Action: adopted</td></tr>
<tr><td><a href="/Bills/Bill?objectName=2025-HB-9999">HB 9999 of 2025</a></td>
    <td>House Bill</td>
    <td>A third act.<br />Last Action: reported with recommendation</td></tr>
</tbody></table>
</div>
</body></html>
"""


def _mock_search_page(monkeypatch):
    class FakeResponse:
        content = SEARCH_RESULTS_HTML

    monkeypatch.setattr("mi.bills.mi_waf_get", lambda request_func: FakeResponse())
    # OPEN-134: a full run persists its last-action baseline under settings.CACHE_DIR. Left
    # unpatched that is the REAL cache directory, so a test run would overwrite the production
    # baseline for the live session -- a scraper-correctness landmine set by a unit test.
    # Redirect it per test; monkeypatch restores the original afterwards.
    monkeypatch.setattr("mi.bills.settings.CACHE_DIR", tempfile.mkdtemp())


def test_mi_bill_id_to_no_normalizes_search_result_text():
    from mi.bills import _mi_bill_id_to_no

    assert _mi_bill_id_to_no("HB 4023") == "HB4023"
    assert _mi_bill_id_to_no("SB 0205") == "SB205"
    assert _mi_bill_id_to_no("HB 0001") == "HB1"
    assert _mi_bill_id_to_no("HJR A") == "HJRA"
    assert _mi_bill_id_to_no("SCR 0003") == "SCR3"


def test_scrape_with_bill_no_only_scrapes_the_matching_bill(monkeypatch):
    scraper = _make_scraper()
    _mock_search_page(monkeypatch)

    scraped_ids = []
    monkeypatch.setattr(
        scraper,
        "scrape_bill",
        lambda session, bill_id, url: scraped_ids.append(bill_id) or iter(()),
    )

    list(scraper.scrape("2025-2026", bill_no="HB4023"))

    assert scraped_ids == ["HB 4023"]


def test_scrape_with_multi_bill_no_scrapes_all_requested_bills_only(monkeypatch):
    scraper = _make_scraper()
    _mock_search_page(monkeypatch)

    scraped_ids = []
    monkeypatch.setattr(
        scraper,
        "scrape_bill",
        lambda session, bill_id, url: scraped_ids.append(bill_id) or iter(()),
    )

    list(scraper.scrape("2025-2026", bill_no="HB4023,SB205"))

    assert scraped_ids == ["HB 4023", "SB 0205"]


def test_scrape_without_bill_no_scrapes_every_bill_unchanged(monkeypatch):
    scraper = _make_scraper()
    _mock_search_page(monkeypatch)

    scraped_ids = []
    monkeypatch.setattr(
        scraper,
        "scrape_bill",
        lambda session, bill_id, url: scraped_ids.append(bill_id) or iter(()),
    )

    list(scraper.scrape("2025-2026"))

    assert scraped_ids == [
        "HB 4023",
        "SB 0205",
        "HB 9999",
    ]


# ---------------------------------------------------------------------------
# OPEN-132: a single-match search redirects to the bill page
#
# Both fixtures are real, unmodified response bodies lifted out of the production
# scrapelib cache (openstates-scrapers/_cache/), not hand-written approximations --
# the point of the ticket is that the live site's actual behaviour was misread, so a
# fixture that encoded our own assumption about the shape would prove nothing.
#
#   mi_search_single_match_redirect.html
#     ExecuteSearch?...&dateFrom=2026-07-19&...  cached 2026-07-25 22:00
#     This IS the response from the production run that silently dropped the bill:
#     <title>Senate Resolution 135 of 2026</title>, zero tableScrollWrapper elements.
#
#   mi_search_empty_results.html
#     ExecuteSearch?...&dateFrom=2026-08-16&...  cached 2026-08-22 22:00
#     A genuinely empty window: a real <title>Search Results</title> page with one
#     tableScrollWrapper and a header row only.
# ---------------------------------------------------------------------------

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def _fixture(name):
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return f.read()


def _mock_response(monkeypatch, body):
    class FakeResponse:
        content = body

    monkeypatch.setattr("mi.bills.mi_waf_get", lambda request_func: FakeResponse())


def test_single_match_redirect_yields_the_dropped_bill(monkeypatch):
    """The 2026-07-25 response must now produce SR 0135 instead of nothing."""
    scraper = _make_scraper()
    # The search request and the follow-up bill fetch both land on this same page,
    # which is exactly what the redirect means.
    _mock_response(monkeypatch, _fixture("mi_search_single_match_redirect.html"))

    bills = [obj for obj in scraper.scrape("2025-2026") if isinstance(obj, Bill)]

    assert len(bills) == 1
    # Identical to what the results-table path yields for this bill: the same window's
    # sibling searches list it as "SR 0135 of 2026" -> "SR 0135".
    assert bills[0].identifier == "SR 0135"
    assert bills[0].legislative_session == "2025-2026"


def test_single_match_redirect_resolves_identity_from_the_page():
    scraper = _make_scraper()
    page = lxml.html.fromstring(_fixture("mi_search_single_match_redirect.html"))

    assert scraper._redirected_single_bill(page) == (
        "SR 0135",
        "https://legislature.mi.gov/Bills/Bill?ObjectName=2026-SR-0135",
    )


def test_single_match_redirect_ignores_the_adjacent_bill_link():
    """SR 0135's page also links to SR 0134 and to journal ObjectNames.

    Reading identity from 'the first objectName= anywhere on the page' would pass on
    this fixture purely because of document order, so pin the real requirement: the
    bill we resolve is the page's own, never a neighbour.
    """
    scraper = _make_scraper()
    body = _fixture("mi_search_single_match_redirect.html")
    assert b"2026-SR-0134" in body, "fixture no longer exercises the neighbour hazard"

    page = lxml.html.fromstring(body)
    bill_id, bill_url = scraper._redirected_single_bill(page)

    assert "0134" not in bill_id and "0134" not in bill_url


def test_genuinely_empty_results_page_yields_nothing(monkeypatch):
    scraper = _make_scraper()
    _mock_response(monkeypatch, _fixture("mi_search_empty_results.html"))

    assert list(scraper.scrape("2025-2026")) == []


def test_empty_and_redirect_are_distinguishable(monkeypatch, caplog):
    """The core of the ticket: the two zero-row cases must not look alike."""
    caplog.set_level(logging.INFO)

    scraper = _make_scraper()
    _mock_response(monkeypatch, _fixture("mi_search_empty_results.html"))
    with caplog.at_level(logging.INFO):
        list(scraper.scrape("2025-2026"))
    empty_log = caplog.text
    caplog.clear()

    scraper = _make_scraper()
    _mock_response(monkeypatch, _fixture("mi_search_single_match_redirect.html"))
    with caplog.at_level(logging.INFO):
        list(scraper.scrape("2025-2026"))
    redirect_log = caplog.text

    assert "genuine empty result" in empty_log
    assert "redirect" not in empty_log
    assert "redirected to its page" in redirect_log
    assert "SR 0135" in redirect_log
    assert empty_log != redirect_log


def test_unrecognised_response_shape_warns_instead_of_silent_no_op(monkeypatch, caplog):
    """Neither a results table nor a bill page must not pass as a clean no-op."""
    scraper = _make_scraper()
    _mock_response(
        monkeypatch, b"<html><body><p>nothing familiar here</p></body></html>"
    )

    with caplog.at_level(logging.WARNING):
        assert list(scraper.scrape("2025-2026")) == []

    assert "neither a results page nor a usable bill page" in caplog.text
    # This one really has no heading, so it must say so -- the "looks like a bill page"
    # wording is reserved for the case where h1#BillHeading is present.
    assert "no tableScrollWrapper and no h1#BillHeading" in caplog.text


# --- OPEN-132 follow-ups from review: the partial / bill-like-but-unusable shapes ---


def test_heading_confirms_bill_number_rejects_lookalikes():
    from mi.bills import _heading_confirms_bill_number

    heading = "Senate Resolution 135 of 2026"
    # the real number, padded and unpadded
    assert _heading_confirms_bill_number("0135", heading)
    assert _heading_confirms_bill_number("135", heading)
    # the adjacent bill, whose link is also present on the page
    assert not _heading_confirms_bill_number("0134", heading)
    # the year, and substrings of it -- a naive `num in heading` passes all of these
    assert not _heading_confirms_bill_number("2026", heading)
    assert not _heading_confirms_bill_number("26", heading)
    assert not _heading_confirms_bill_number("202", heading)
    # a substring of the real number
    assert not _heading_confirms_bill_number("13", heading)
    # an all-zero number must not match via the empty string
    assert not _heading_confirms_bill_number("0000", heading)


def test_heading_confirms_bill_number_accepts_real_heading_variants():
    from mi.bills import _heading_confirms_bill_number

    # Non-numeric bill numbers (joint resolutions are lettered).
    assert _heading_confirms_bill_number("AA", "House Joint Resolution AA of 2026")
    # 95 of the 3,924 cached MI bill pages carry a "(Public Act NN of YYYY)" suffix. A check
    # keyed on the heading ending in "of <year>" would reject every one of them -- a false
    # negative here is itself a silently dropped bill, which is the bug this guard exists for.
    assert _heading_confirms_bill_number(
        "4961", "House Bill 4961 of 2025 (Public Act 24 of 2025)"
    )


def test_bill_page_without_self_referential_link_is_not_scraped_silently(
    monkeypatch, caplog
):
    """A bill page we cannot identify must warn, and say that it looked like a bill page."""
    scraper = _make_scraper()
    # h1#BillHeading present, but no printerFriendly/RSS link to read ObjectName from.
    _mock_response(
        monkeypatch,
        b"<html><body><h1 id='BillHeading'>Senate Resolution 135 of 2026</h1>"
        b"<a href='/Bills/Bill?ObjectName=2026-SR-0134'>SR 134</a></body></html>",
    )

    with caplog.at_level(logging.WARNING):
        assert list(scraper.scrape("2025-2026")) == []

    # Must not be described as "no BillHeading" when the heading is right there, and must
    # not have quietly adopted the neighbouring bill's ObjectName either.
    assert "looks like a bill page" in caplog.text
    assert "no h1#BillHeading" not in caplog.text
    assert "0134" not in caplog.text


def test_bill_page_with_mismatched_object_name_is_not_scraped(monkeypatch, caplog):
    scraper = _make_scraper()
    # Self-referential link present, but pointing at a different bill than the heading.
    _mock_response(
        monkeypatch,
        b"<html><body><h1 id='BillHeading'>Senate Resolution 135 of 2026</h1>"
        b"<a href='/Home/GetRSSFile?objectName=2026-SR-0134'>rss</a></body></html>",
    )

    with caplog.at_level(logging.WARNING):
        assert list(scraper.scrape("2025-2026")) == []

    assert "disagrees with page heading" in caplog.text


def test_malformed_object_name_is_not_scraped(monkeypatch, caplog):
    scraper = _make_scraper()
    # Not the "<year>-<type>-<number>" shape at all.
    _mock_response(
        monkeypatch,
        b"<html><body><h1 id='BillHeading'>Senate Resolution 135 of 2026</h1>"
        b"<a href='/Home/GetRSSFile?objectName=nonsense'>rss</a></body></html>",
    )

    with caplog.at_level(logging.WARNING):
        assert list(scraper.scrape("2025-2026")) == []

    assert "looks like a bill page" in caplog.text


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-123: warn when a requested bill_no matched nothing. Before this, a typo
# or stale number in a targeted backfill (MI's own OPEN-30/OPEN-81 vote
# backfill was exactly this workflow) scraped zero bills and exited cleanly.
# ═══════════════════════════════════════════════════════════════════════════


def _capture_warnings(scraper, monkeypatch):
    warnings = []
    monkeypatch.setattr(scraper, "warning", lambda msg: warnings.append(msg))
    monkeypatch.setattr(scraper, "scrape_bill", lambda session, bill_id, url: iter(()))
    return warnings


def test_scrape_warns_on_unmatched_bill_no(monkeypatch):
    scraper = _make_scraper()
    _mock_search_page(monkeypatch)
    warnings = _capture_warnings(scraper, monkeypatch)

    list(scraper.scrape("2025-2026", bill_no="HB4023,HB404"))

    assert any("HB404" in msg for msg in warnings)
    assert not any("HB4023" in msg for msg in warnings)
    assert any("2025-2026" in msg for msg in warnings)


def test_scrape_does_not_warn_when_every_requested_bill_no_matched(monkeypatch):
    scraper = _make_scraper()
    _mock_search_page(monkeypatch)
    warnings = _capture_warnings(scraper, monkeypatch)

    list(scraper.scrape("2025-2026", bill_no="HB4023,SB205"))

    assert warnings == []


def test_scrape_does_not_warn_on_leading_zero_difference(monkeypatch):
    # The search page's "SB 0205" must satisfy a requested "SB205": the matched
    # set is keyed with the same _mi_bill_id_to_no() used to filter, so the
    # padding difference cannot produce a false "not found".
    scraper = _make_scraper()
    _mock_search_page(monkeypatch)
    warnings = _capture_warnings(scraper, monkeypatch)

    list(scraper.scrape("2025-2026", bill_no="SB205"))

    assert warnings == []


def test_scrape_without_bill_no_never_warns(monkeypatch):
    # bill_no is unset on every scheduled production run -- that path must not
    # gain any new warning behaviour.
    scraper = _make_scraper()
    _mock_search_page(monkeypatch)
    warnings = _capture_warnings(scraper, monkeypatch)

    list(scraper.scrape("2025-2026"))

    assert warnings == []


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-132 x OPEN-123 interaction. The single-match-redirect branch returns
# before scrape()'s end-of-run unmatched check, so it needs its own call to
# the same warning. Without these tests, a targeted request the redirect
# didn't land on is a silent no-op -- the very failure class both tickets
# exist to remove, reintroduced in the one path OPEN-123 predates.
# ═══════════════════════════════════════════════════════════════════════════


def test_single_match_redirect_warns_when_it_is_not_the_requested_bill(monkeypatch):
    scraper = _make_scraper()
    _mock_response(monkeypatch, _fixture("mi_search_single_match_redirect.html"))
    warnings = _capture_warnings(scraper, monkeypatch)

    # The redirect lands on SR 0135; HB9999 is what the operator asked for.
    yielded = list(scraper.scrape("2025-2026", bill_no="HB9999"))

    assert yielded == []
    assert any("HB9999" in msg for msg in warnings)
    assert any("2025-2026" in msg for msg in warnings)


def test_single_match_redirect_warns_only_about_the_bills_it_did_not_land_on(
    monkeypatch,
):
    scraper = _make_scraper()
    _mock_response(monkeypatch, _fixture("mi_search_single_match_redirect.html"))
    warnings = _capture_warnings(scraper, monkeypatch)

    list(scraper.scrape("2025-2026", bill_no="SR135,HB9999"))

    # SR135 is the bill the redirect resolved to, so it must not be reported missing.
    assert any("HB9999" in msg for msg in warnings)
    assert not any("SR135" in msg for msg in warnings)


def test_single_match_redirect_still_scrapes_the_requested_bill(monkeypatch):
    # The guard above must not cost us the bill when it IS the one requested.
    scraper = _make_scraper()
    _mock_response(monkeypatch, _fixture("mi_search_single_match_redirect.html"))

    bills = [
        obj
        for obj in scraper.scrape("2025-2026", bill_no="SR135")
        if isinstance(obj, Bill)
    ]

    assert len(bills) == 1


def test_single_match_redirect_never_warns_when_no_bill_no_was_requested(monkeypatch):
    # bill_no is unset on every scheduled production run. That path must gain no
    # filtering and no new warnings from the helper the redirect branch now calls.
    scraper = _make_scraper()
    _mock_response(monkeypatch, _fixture("mi_search_single_match_redirect.html"))
    warnings = _capture_warnings(scraper, monkeypatch)

    list(scraper.scrape("2025-2026"))

    assert warnings == []


def test_single_match_redirect_matches_across_a_leading_zero_difference(monkeypatch):
    # The redirect resolves "SR 0135"; a requested "SR135" must satisfy it. Both
    # sides go through _mi_bill_id_to_no(), so the padding difference must not
    # produce a bill that is scraped AND simultaneously reported missing.
    scraper = _make_scraper()
    _mock_response(monkeypatch, _fixture("mi_search_single_match_redirect.html"))
    warnings = _capture_warnings(scraper, monkeypatch)

    list(scraper.scrape("2025-2026", bill_no="sr 0135"))

    assert warnings == []


# --- Upstream openstates-scrapers #5882 / #5830 / #5889 (OPEN-407) ---------------------------

# #5882: a bill the search results repeat at a pagination boundary is scraped once.
SEARCH_RESULTS_WITH_DUPLICATE_BILL = """
<html><body>
  <div class="tableScrollWrapper">
    <table><tbody>
      <tr><td><a href="/Home/GetObject?objectName=2025-HB-4841">HB 4841 of 2025</a></td></tr>
      <tr><td><a href="/Home/GetObject?objectName=2025-HB-4842">HB 4842 of 2025</a></td></tr>
      <tr><td><a href="/Home/GetObject?objectName=2025-HB-4841">HB 4841 of 2025</a></td></tr>
    </tbody></table>
  </div>
</body></html>
"""


def test_scrape_skips_duplicate_bill_urls_from_search_results(monkeypatch):
    scraper = _make_scraper()

    class FakeResponse:
        content = SEARCH_RESULTS_WITH_DUPLICATE_BILL

    monkeypatch.setattr("mi.bills.mi_waf_get", lambda request_func: FakeResponse())
    # A full run persists its last-action baseline under settings.CACHE_DIR (see
    # _mock_search_page); keep it off the real cache directory.
    monkeypatch.setattr("mi.bills.settings.CACHE_DIR", tempfile.mkdtemp())

    scraped_urls = []
    monkeypatch.setattr(
        scraper,
        "scrape_bill",
        lambda session, bill_id, url: scraped_urls.append(url) or iter(()),
    )

    list(scraper.scrape("2025-2026"))

    assert scraped_urls == [
        "https://legislature.mi.gov/Bills/Bill?ObjectName=2025-HB-4841",
        "https://legislature.mi.gov/Bills/Bill?ObjectName=2025-HB-4842",
    ]


# #5830: Senate journals print a row of members as one line with single spaces ("Hauck
# Hoitenga Johnson"), and a few surnames contain a space ("McDonald Rivet"). The strings below
# are real voter names that were stored as ONE voter before this change (2025-2026 Senate).
SENATE_ROSTER = {
    "Albert", "Bellino", "Bumstead", "Daley", "Hauck", "Hoitenga", "Johnson", "Lindsey",
    "McBroom", "McDonald Rivet", "Nesbitt", "Runestad", "Theis", "Victory", "Webber", "Wojno",
}  # fmt: skip


@pytest.mark.parametrize(
    "line,expected",
    [
        ("Hauck Hoitenga Johnson", ["Hauck", "Hoitenga", "Johnson"]),
        ("Runestad Theis Victory", ["Runestad", "Theis", "Victory"]),
        ("Albert Bellino Bumstead", ["Albert", "Bellino", "Bumstead"]),
        ("Webber Wojno", ["Webber", "Wojno"]),
        ("Bumstead Daley", ["Bumstead", "Daley"]),
        # a single name, and a name that itself contains a space, stay whole
        ("Lindsey", ["Lindsey"]),
        ("McDonald Rivet", ["McDonald Rivet"]),
        ("Theis McDonald Rivet Victory", ["Theis", "McDonald Rivet", "Victory"]),
    ],
)
def test_split_names_splits_a_collapsed_row_on_the_journals_roster(line, expected):
    assert MIBillScraper.split_names(line, SENATE_ROSTER) == expected


def test_split_names_leaves_a_line_that_is_not_entirely_member_names_untouched():
    # a sentence, or a name missing from the roster, must not be half-split
    assert MIBillScraper.split_names("Hauck Nobody Johnson", SENATE_ROSTER) == [
        "Hauck Nobody Johnson"
    ]
    assert MIBillScraper.split_names(
        "House Bill No. 4451, entitled", SENATE_ROSTER
    ) == ["House Bill No. 4451, entitled"]


def _journal(*pieces, charset="utf-8"):
    # The response headers do not name a charset, so the page has to: parse_roll_call() hands
    # lxml the bytes and lxml reads the declaration (see the tests at the end).
    head = f'<head><meta http-equiv="Content-Type" content="text/html; charset={charset}"></head>'
    return "<html>" + head + "<body>" + "".join(pieces) + "</body></html>"


# Synthetic journal built from the shapes upstream's change describes (no real Michigan page
# was fetched: the site is bot-protected, see OPEN-232/OPEN-333). The opening roll names every
# member; each header is a <p> or, for Excused/Not Voting, an <h4>.
SENATE_OPENING_ROLL = (
    "<p>Albert—present</p><p>Bellino—present</p><p>Hauck—present</p><p>Hoitenga—present</p>"
    "<p>Johnson—present</p><p>McDonald Rivet—present</p><p>Victory—excused</p>"
)


def _parse(monkeypatch, html, rc_num="184", session="2025-2026", encoding="utf-8"):
    scraper = _make_scraper()
    monkeypatch.setattr(
        "mi.bills.mi_waf_get", lambda request_func: FakeVoteResponse(html, encoding)
    )
    return scraper.parse_roll_call(ROLL_CALL_URL, rc_num, session)


def test_parse_roll_call_splits_fused_senate_names(monkeypatch):
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 184</p><p>Yeas—4</p>",
        "<p>Albert Bellino</p><p>Hauck Hoitenga</p>",
        "<p>Nays—1</p><p>McDonald Rivet</p>",
        "<p>In The Chair: Brinks</p>",
    )
    results = _parse(monkeypatch, html)

    assert results["yes"] == ["Albert", "Bellino", "Hauck", "Hoitenga"]
    assert results["no"] == ["McDonald Rivet"]


def test_parse_roll_call_reads_excused_header_printed_as_h4_without_adding_nays(
    monkeypatch,
):
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 184</p><p>Yeas—2</p><p>Albert Bellino</p>",
        "<p>Nays—1</p><p>Hauck</p>",
        "<h4>Excused—1</h4><p>Victory</p>",
        "<p>In The Chair: Brinks</p>",
    )
    results = _parse(monkeypatch, html)

    assert results["no"] == ["Hauck"]
    assert results["other"] == ["Victory"]


def test_parse_roll_call_handles_two_headers_on_one_line(monkeypatch):
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 184</p><p>Yeas—3</p><p>Albert Bellino Hauck</p>",
        "<p>Nays—0 Excused—1</p><p>Victory</p>",
        "<p>In The Chair: Brinks</p>",
    )
    results = _parse(monkeypatch, html)

    assert results["yes"] == ["Albert", "Bellino", "Hauck"]
    assert results["no"] == []
    assert results["other"] == ["Victory"]


def test_parse_roll_call_stops_at_the_next_roll_call_and_at_in_the_chair(monkeypatch):
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 184</p><p>Yeas—2</p><p>Albert Bellino</p>",
        # the last voters share a line with the chair marker
        "<p>Nays—1</p><p>Hauck In The Chair: Brinks</p>",
        "<p>Roll Call No. 185</p><p>Yeas—1</p><p>Johnson</p>",
    )
    results = _parse(monkeypatch, html)

    assert results["yes"] == ["Albert", "Bellino"]
    assert results["no"] == ["Hauck"]  # not Johnson from roll call 185
    assert "Johnson" not in sum(results.values(), [])


def test_parse_roll_call_decodes_a_declared_charset_in_the_bytes(monkeypatch):
    """#5889 parses the response bytes so lxml honours the charset the page declares. Word-made
    journals declare windows-1252, where the em dash is byte 0x97 and the apostrophe 0x92."""
    html = _journal(
        "<p>O’Neal—present</p><p>Roll Call No. 5</p><p>Yeas—1</p><p>O’Neal</p>",
        "<p>In The Chair: Someone</p>",
        charset="windows-1252",
    )
    results = _parse(monkeypatch, html, rc_num="5", encoding="cp1252")

    assert results["yes"] == ["O’Neal"]


def test_parse_roll_call_without_a_declared_charset_keeps_names_fused_but_does_not_crash(
    monkeypatch,
):
    """Documents the dependency in #5889/#5830: with no charset declared the em dash in the
    opening roll is not read, the roster comes out empty, and a collapsed row stays one
    string -- the pre-change result -- rather than raising."""
    html = (
        "<html><body>" + SENATE_OPENING_ROLL
        + "<p>Roll Call No. 184</p><p>Yeas—2</p><p>Albert Bellino</p>"
        + "<p>In The Chair: Brinks</p></body></html>"
    )  # fmt: skip
    results = _parse(monkeypatch, html)

    assert results["yes"] == ["Albert Bellino"]


# pm-review (OPEN-407): behaviour that must NOT change. House journals carry no "Name—present"
# opening roll, so the roster is empty and every line is passed through as it always was; the
# 2017-2018 branch still splits on whitespace. Both tests pass on the pre-change file too.


def test_parse_roll_call_house_journal_without_an_opening_roll_is_unchanged(
    monkeypatch,
):
    html = _journal(
        "<p>Roll Call No. 12</p><p>Yeas</p><p>Smith\tJones\tDoe</p>",
        "<p>Nays</p><p>Brown</p><p>Excused</p><p>Green</p>",
        "<p>In The Chair: Speaker Someone</p>",
    )
    results = _parse(monkeypatch, html, rc_num="12")

    assert results["yes"] == ["Smith", "Jones", "Doe"]
    assert results["no"] == ["Brown"]
    assert results["other"] == ["Green"]


def test_parse_roll_call_2017_2018_still_splits_on_whitespace(monkeypatch):
    html = _journal(
        "<p>Roll Call No. 7</p><p>Yeas</p><p>Smith  Jones</p><p>Nays</p><p>Brown</p>",
        "<p>In The Chair: Someone</p>",
    )
    results = _parse(monkeypatch, html, rc_num="7", session="2017-2018")

    assert results["yes"] == ["Smith", "Jones"]
    assert results["no"] == ["Brown"]


# Real Senate journal pages (public record), trimmed to the "Name—present" roll and one roll
# call each, kept byte-for-byte in the encoding the site served them in. Michigan serves some
# pages as UTF-8 and some as windows-1252, all labelled ISO-8859-1 by the response headers, so
# decoding the response text (the pre-change code) garbles the UTF-8 ones. Each journal prints
# its own counts ("Yeas—22 ... Nays—13 ... Excused—2"), which is what these tests check.


class RealJournalResponse:
    def __init__(self, name):
        path = os.path.join(os.path.dirname(__file__), "fixtures", name)
        with open(path, "rb") as f:
            self.content = f.read()
        # what requests handed the old code: headers say ISO-8859-1
        self.text = self.content.decode("iso-8859-1")


def _parse_real_journal(monkeypatch, name, rc_num):
    scraper = _make_scraper()
    monkeypatch.setattr(
        "mi.bills.mi_waf_get", lambda request_func: RealJournalResponse(name)
    )
    return scraper.parse_roll_call(ROLL_CALL_URL, rc_num, "2025-2026")


def test_real_utf8_senate_journal_matches_the_journals_own_counts(monkeypatch):
    # SJ 2025-05-07, Roll Call 79 (SB 160): Yeas 22, Nays 13, Excused 2, Not Voting 0.
    # The pre-change parser returned 4 yes / 6 no for this page.
    results = _parse_real_journal(monkeypatch, "senate_journal_utf8_rc79.htm", "79")

    assert (len(results["yes"]), len(results["no"]), len(results["other"])) == (
        22,
        13,
        2,
    )
    assert results["other"] == ["Camilleri", "Johnson"]
    assert not [
        n for n in sum(results.values(), []) if " " in n.strip()
    ]  # no fused names


def test_real_windows_1252_senate_journal_still_matches_the_journals_own_counts(
    monkeypatch,
):
    # SJ 2025-01-29, Roll Call 1: Yeas 33, Nays 2, Excused 2, Not Voting 0 (parsed correctly
    # before the change too; this pins that the byte parsing does not regress it).
    results = _parse_real_journal(monkeypatch, "senate_journal_cp1252_rc1.htm", "1")

    assert (len(results["yes"]), len(results["no"]), len(results["other"])) == (
        33,
        2,
        2,
    )


# OPEN-424: the journals lay a roll call out as an HTML table, and the option headers
# ("Nays—19") sit in a cell of the row that ENDS the option before them, so a row can carry
# names that come after the next header, and "In The Chair:" can sit in a cell in the middle of
# the last row. Reading the pieces in document order credited those names to the wrong option
# (or dropped them). Real pages (public record), trimmed to the roll and one roll call, UTF-8.
# Each journal prints its own counts, which is what these tests check.


def test_real_senate_journal_names_in_the_row_of_the_nays_header_are_yeas(monkeypatch):
    # SJ 2026-04-30, Roll Call 91: Yeas 18, Nays 19. Eight Yeas sit in the row that holds the
    # "Nays—19" header; the catch-up parser returned 10 yes / 27 no.
    results = _parse_real_journal(
        monkeypatch, "senate_journal_nays_header_mid_row_rc91.htm", "91"
    )

    assert (len(results["yes"]), len(results["no"]), len(results["other"])) == (
        18,
        19,
        0,
    )
    assert {"Lindsey", "McBroom", "Nesbitt", "Outman"} <= set(results["yes"])
    assert not {"Lindsey", "McBroom", "Nesbitt", "Outman"} & set(results["no"])


def test_real_senate_journal_names_after_a_nays_zero_header_are_yeas(monkeypatch):
    # SJ 2026-07-03, Roll Call 217 (SB 415): Yeas 36, Nays 0, Excused 2. "Nesbitt" and "Wojno"
    # follow the "Nays—0" header; a unanimous vote must not store two nays.
    results = _parse_real_journal(
        monkeypatch, "senate_journal_unanimous_spill_rc217.htm", "217"
    )

    assert (len(results["yes"]), len(results["no"]), len(results["other"])) == (
        36,
        0,
        2,
    )
    assert {"Nesbitt", "Wojno"} <= set(results["yes"])
    assert results["other"] == ["Lauwers", "Santana"]


def test_real_house_journal_names_after_in_the_chair_cell_are_still_read(monkeypatch):
    # HJ 2026-07-03, Roll Call 292: Yeas 84, Nays 24. The last row's first cell holds
    # "In The Chair: DeBoyer"; Herzberg, Schriver and Wortz are in the cells after it.
    results = _parse_real_journal(
        monkeypatch, "house_journal_chair_cell_mid_table_rc292.htm", "292"
    )

    assert (len(results["yes"]), len(results["no"])) == (84, 24)
    assert {"Herzberg", "Schriver", "Wortz"} <= set(results["no"])
    assert not [n for n in results["yes"] + results["no"] if "Chair" in n]


def test_parse_roll_call_a_header_outside_a_table_still_takes_effect_at_once(
    monkeypatch,
):
    # Behaviour that must NOT change: with no table rows, a header labels the very next line.
    html = _journal(
        "<p>Roll Call No. 5</p><p>Yeas—2</p><p>Smith  Jones</p><p>Nays—1</p><p>Brown</p>",
        "<p>Excused—0 Not Voting—0</p><p>In The Chair: Someone</p>",
    )
    results = _parse(monkeypatch, html, rc_num="5")

    assert results["yes"] == ["Smith", "Jones"]
    assert results["no"] == ["Brown"]


def test_parse_roll_call_a_header_in_the_last_table_row_does_not_leak_past_the_table(
    monkeypatch,
):
    # The "Nays" header is in the same row as the last Yea, so that row's name stays a Yea;
    # the next paragraph is outside the table, so the header takes effect there.
    html = _journal(
        "<table><tr><td><p>Roll Call No. 8</p></td><td><p>Yeas—2</p></td></tr>"
        "<tr><td><p>Smith</p></td><td><p>Nays—1</p></td><td><p>Jones</p></td></tr></table>",
        "<p>Brown</p><p>In The Chair: Someone</p>",
    )
    results = _parse(monkeypatch, html, rc_num="8")

    assert results["yes"] == ["Smith", "Jones"]
    assert results["no"] == ["Brown"]


# --- OPEN-628: each roll call carries its journal number under the chamber's roll-call key ---
#
# The broker orders two same-day votes in one chamber by that key (Michigan's dates carry no
# time). The rows are HB 4079's real history lines for 2026-02-19: the House passed it as Roll
# Call #45, reconsidered, and passed it again as #47.
HB4079_HISTORY_HTML = b"""
<html><body>
<div id="History"><table><tbody>
<tr>
<td>02/19/2026</td>
<td><a href="https://legislature.mi.gov/mileg.aspx?page=getObject&objectName=2026-HJ-02-19-013">HJ 13 Pg. 239</a></td>
<td>passed; given immediate effect Roll Call #45 Yeas 96 Nays 12 Excused 0 Not Voting 2</td>
</tr>
<tr>
<td>02/19/2026</td>
<td><a href="https://legislature.mi.gov/mileg.aspx?page=getObject&objectName=2026-HJ-02-19-013">HJ 13 Pg. 240</a></td>
<td>passed Roll Call #47 Yeas 98 Nays 10 Excused 0 Not Voting 2</td>
</tr>
</tbody></table></div>
</body></html>
"""


def test_scrape_votes_keeps_each_roll_call_number(monkeypatch):
    scraper = _make_scraper()
    # No journal fetch: parse_roll_call's own parsing is covered above; this pins what
    # scrape_votes writes on the VoteEvent.
    monkeypatch.setattr(
        scraper,
        "parse_roll_call",
        lambda url, rc_num, session: {"yes": ["Smith"], "no": ["Doe"], "other": []},
    )
    bill = Bill(
        "HB 4079", "2025-2026", "A bill", chamber="lower", classification="bill"
    )
    votes = list(scraper.scrape_votes(bill, lxml.html.fromstring(HB4079_HISTORY_HTML)))
    assert [(str(v.start_date), v.extras) for v in votes] == [
        ("2026-02-19", {"house-rollcall-num": "45"}),
        ("2026-02-19", {"house-rollcall-num": "47"}),
    ]


# ═══════════════════════════════════════════════════════════════════════════
# OPEN-1082: actions stored oldest day first; a bare roll-call row takes its motion from
# the row before it.
# The rows below are the stored rows of real 2025-2026 bills (Mac replica, 2026-12-09); the
# page is rebuilt from them, because no saved bill page has these shapes and the site is not
# read from the Mac.
# ═══════════════════════════════════════════════════════════════════════════


def _history_html(rows):
    body = "".join(
        f'<tr><td>{d}</td><td><a href="https://legislature.mi.gov/mileg.aspx?page=getObject&objectName=2025-{j}">{j}</a></td>'
        f"<td>{a}</td></tr>"
        for d, j, a in rows
    )
    return lxml.html.fromstring(
        f'<html><body><div id="History"><table><tbody>{body}</tbody></table></div></body></html>'
    )


def _stub_roll_calls(monkeypatch, scraper, yes, no):
    monkeypatch.setattr(
        scraper,
        "parse_roll_call",
        lambda url, rc_num, session: {
            "yes": [f"Y{i}" for i in range(yes)],
            "no": [f"N{i}" for i in range(no)],
            "other": [],
        },
    )


def _bill(identifier="HB 0001"):
    return Bill(identifier, "2025-2026", "t", chamber="lower", classification="bill")


def test_actions_are_stored_oldest_day_first_and_keep_a_days_own_order():
    # HB 4052: "PASSED BY HOUSE WITH IMMEDIATE EFFECT" is dated 02-19 but listed after
    # "transmitted" (02-25). SB 888: both rows listed newest first.
    scraper = _make_scraper()
    bill = _bill("HB 4052")
    scraper.scrape_actions(
        bill,
        _history_html(
            [
                ("02/18/2025", "HJ 9", "REFERRED TO COMMITTEE ON ELECTIONS"),
                ("02/19/2025", "HJ 10", "PLACED ON ORDER OF THIRD READING"),
                ("02/25/2025", "HJ 11", "transmitted"),
                ("02/19/2025", "HJ 10", "PASSED BY HOUSE WITH IMMEDIATE EFFECT"),
                ("02/19/2025", "HJ 10", "FULL TITLE AGREED TO"),
            ]
        ),
    )
    assert [a["description"] for a in bill.actions] == [
        "REFERRED TO COMMITTEE ON ELECTIONS",
        "PLACED ON ORDER OF THIRD READING",
        "PASSED BY HOUSE WITH IMMEDIATE EFFECT",
        "FULL TITLE AGREED TO",
        "transmitted",
    ]
    dates = [a["date"] for a in bill.actions]
    assert dates == sorted(dates)

    newest_first = _bill("SB 888")
    scraper.scrape_actions(
        newest_first,
        _history_html(
            [
                ("03/26/2026", "SJ 20", "INTRODUCED BY SENATOR JEFF IRWIN"),
                ("03/25/2026", "SJ 19", "REFERRED TO COMMITTEE ON EDUCATION"),
            ]
        ),
    )
    assert [str(a["date"]) for a in newest_first.actions] == [
        "2026-03-25",
        "2026-03-26",
    ]


def _vote_labels(monkeypatch, rows, yes=22, no=14):
    scraper = _make_scraper()
    _stub_roll_calls(monkeypatch, scraper, yes, no)
    bill = _bill()
    return [
        (v.motion_text.split(" ")[0], v.motion_classification, v.result)
        for v in scraper.scrape_votes(bill, _history_html(rows))
    ]


def test_senate_roll_call_after_a_concurrence_row_is_passage(monkeypatch):
    # SB 81, 2026-07-03 (Senate concurs in the House substitute: the bill's last vote).
    got = _vote_labels(
        monkeypatch,
        [
            ("07/03/2026", "SJ 80", "RULES SUSPENDED FOR IMMEDIATE CONSIDERATION"),
            ("07/03/2026", "SJ 80", "HOUSE SUBSTITUTE (H-1) CONCURRED IN"),
            (
                "07/03/2026",
                "SJ 80",
                "ROLL CALL: ROLL CALL # 215 YEAS 23 NAYS 13 EXCUSED 2 NOT VOTING 0",
            ),
        ],
    )
    assert got == [("ROLL", ["passage"], "pass")]


def test_house_roll_call_after_adopted_or_senate_concurrence_is_passage(monkeypatch):
    got = _vote_labels(
        monkeypatch,
        [
            ("05/14/2025", "HJ 50", "adopted"),
            (
                "05/14/2025",
                "HJ 50",
                "roll call Roll Call #117 Yeas 58 Nays 48 Excused 0 Not Voting 4",
            ),
            ("04/30/2026", "HJ 90", "Senate substitute (S-3) concurred in"),
            (
                "04/30/2026",
                "HJ 90",
                "roll call Roll Call #134 Yeas 105 Nays 0 Excused 0 Not Voting 5",
            ),
        ],
        yes=58,
        no=48,
    )
    assert [g[1] for g in got] == [["passage"], ["passage"]]


def test_roll_call_after_nonconcurrence_or_rules_suspended_stays_unlabelled(
    monkeypatch,
):
    got = _vote_labels(
        monkeypatch,
        [
            ("10/01/2025", "HJ 70", "Senate substitute (S-1) nonconcurred in"),
            (
                "10/01/2025",
                "HJ 70",
                "roll call Roll Call #237 Yeas 21 Nays 10 Excused 0 Not Voting 0",
            ),
            ("06/24/2026", "SJ 60", "RULES SUSPENDED"),
            (
                "06/24/2026",
                "SJ 60",
                "ROLL CALL: ROLL CALL # 153 YEAS 36 NAYS 1 EXCUSED 1 NOT VOTING 0",
            ),
        ],
    )
    assert [g[1] for g in got] == [[], []]


def test_defeated_roll_call_is_a_failed_passage_vote_even_with_more_yeas(monkeypatch):
    # HB 4214 2025-06-26: "defeated Roll Call #167 Yeas 52 Nays 51" (stored as result pass before).
    got = _vote_labels(
        monkeypatch,
        [
            ("06/26/2025", "HJ 60", "substitute (H-3) adopted"),
            (
                "06/26/2025",
                "HJ 60",
                "defeated Roll Call #167 Yeas 52 Nays 51 Excused 0 Not Voting 7",
            ),
        ],
        yes=52,
        no=51,
    )
    assert got == [("defeated", ["passage"], "fail")]


def test_a_roll_call_that_names_its_motion_ignores_the_row_before(monkeypatch):
    # An adopted amendment before a "PASSED ... ROLL CALL" row does not change what the row decides, and a bare
    # roll call after "substitute (S-1) adopted" is not passage.
    got = _vote_labels(
        monkeypatch,
        [
            ("12/18/2025", "SJ 5", "SUBSTITUTE (S-2) ADOPTED"),
            (
                "12/18/2025",
                "SJ 5",
                "PASSED ROLL CALL # 359 YEAS 30 NAYS 5 EXCUSED 2 NOT VOTING 0",
            ),
            ("12/19/2025", "SJ 6", "SUBSTITUTE (S-3) ADOPTED"),
            (
                "12/19/2025",
                "SJ 6",
                "ROLL CALL: ROLL CALL # 360 YEAS 30 NAYS 5 EXCUSED 2 NOT VOTING 0",
            ),
        ],
        yes=30,
        no=5,
    )
    assert [g[1] for g in got] == [["passage"], []]


def test_bare_roll_call_after_not_adopted_is_a_failed_adoption(monkeypatch):
    # HJR M, 2025-08-21: "not adopted", then the tally on its own row (70 yeas, 30 nays: short of the two thirds).
    got = _vote_labels(
        monkeypatch,
        [
            ("08/21/2025", "HJ 80", "not adopted"),
            (
                "08/21/2025",
                "HJ 80",
                "roll call Roll Call #180 Yeas 70 Nays 30 Excused 0 Not Voting 10",
            ),
        ],
        yes=70,
        no=30,
    )
    assert got == [("roll", ["passage"], "fail")]


def test_bare_roll_call_as_the_first_row_does_not_crash(monkeypatch):
    got = _vote_labels(
        monkeypatch,
        [
            (
                "01/08/2025",
                "HJ 1",
                "roll call Roll Call #2 Yeas 110 Nays 0 Excused 0 Not Voting 0",
            )
        ],
        yes=110,
        no=0,
    )
    assert got == [("roll", [], "pass")]


# --- OPEN-1082: a roll call the journal page does not hold; several members on one roster line ---
#
# The action texts below are the real stored texts of the four Senate votes of 2026-07-03 that
# were stored as "fail" 0-0-0 with no voters (HB 5249 #191, SB 373 #193, HB 4746 #176, HB 5570
# #174), and of the two "defeated" rows in the 7 lost votes. The journal PAGES are constructed
# (the real Senate Journal No. 62 was not read: Michigan is a WAF state), shaped as the
# diagnosis infers: a readable journal with an opening roll and other roll calls, but no
# "Roll Call No. <n>" paragraph for the one asked for.

_JOURNAL_WITHOUT_THE_ROLL_CALL = _journal(
    SENATE_OPENING_ROLL,
    "<p>Roll Call No. 1</p><p>Yeas—1</p><p>Albert</p><p>In The Chair: Brinks</p>",
)


def _votes_from_page(monkeypatch, journal, journal_ref, action):
    scraper = _make_scraper()
    monkeypatch.setattr(
        "mi.bills.mi_waf_get", lambda request_func: FakeVoteResponse(journal)
    )
    return list(
        scraper.scrape_votes(
            _bill("SB 1"), _history_html([("07/03/2026", journal_ref, action)])
        )
    )


@pytest.mark.parametrize(
    "action, yes, no, other",
    [
        (  # HB 5249
            "PASSED; GIVEN IMMEDIATE EFFECT ROLL CALL # 191 YEAS 36 NAYS 0 EXCUSED 2 NOT VOTING 0",
            36,
            0,
            2,
        ),
        (
            "PASSED ROLL CALL # 193 YEAS 24 NAYS 12 EXCUSED 2 NOT VOTING 0",
            24,
            12,
            2,
        ),  # SB 373
        (
            "PASSED ROLL CALL # 176 YEAS 35 NAYS 1 EXCUSED 2 NOT VOTING 0",
            35,
            1,
            2,
        ),  # HB 4746
        (
            "PASSED ROLL CALL # 174 YEAS 33 NAYS 3 EXCUSED 2 NOT VOTING 0",
            33,
            3,
            2,
        ),  # HB 5570
        ("PASSED ROLL CALL # 9 YEAS 30 NAYS 1 EXCUSED 3 NOT VOTING 4", 30, 1, 7),
    ],
)
def test_missing_roll_call_keeps_the_action_texts_tally_and_passes(
    monkeypatch, action, yes, no, other
):
    (vote,) = _votes_from_page(
        monkeypatch, _JOURNAL_WITHOUT_THE_ROLL_CALL, "SJ 62", action
    )
    counts = {c["option"]: c["value"] for c in vote.counts}
    assert counts == {"yes": yes, "no": no, "other": other}
    assert vote.result == "pass"
    assert vote.votes == []  # no voter is invented
    assert vote.motion_classification == ["passage"]


@pytest.mark.parametrize(
    "action, yes, no",
    [
        (
            "defeated Roll Call #167 Yeas 52 Nays 51 Excused 0 Not Voting 7",
            52,
            51,
        ),  # HB 4214
        ("PASSED ROLL CALL # 5 YEAS 10 NAYS 20 EXCUSED 0 NOT VOTING 0", 10, 20),
    ],
)
def test_missing_roll_call_result_follows_the_texts_wording_and_counts(
    monkeypatch, action, yes, no
):
    (vote,) = _votes_from_page(
        monkeypatch, _JOURNAL_WITHOUT_THE_ROLL_CALL, "HJ 62", action
    )
    assert vote.result == "fail"
    assert (vote.counts[0]["value"], vote.counts[1]["value"]) == (yes, no)


def test_missing_roll_call_page_is_warned_about(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        _votes_from_page(
            monkeypatch,
            _JOURNAL_WITHOUT_THE_ROLL_CALL,
            "SJ 62",
            "PASSED ROLL CALL # 193 YEAS 24 NAYS 12 EXCUSED 2 NOT VOTING 0",
        )
    assert "Roll Call No. 193 not found" in caplog.text


# CONSTRUCTED fixture (not a real page): SB 49's stored yes count was 12 of 20 because two roll
# lines held five names each and the roster took one name per line.
_FIVE_PER_LINE_ROLL = (
    "<p>Albert—present</p><p>Bellino—present</p>"
    "<p>Chang—present Cherry—present Geiss—present Greene—present McDonald Rivet—present</p>"
    "<p>Hauck—present Hertel—present Irwin—present Klinefelt—present McCann—present</p>"
)


def test_a_roster_line_holding_several_members_splits_them_all(monkeypatch):
    html = _journal(
        _FIVE_PER_LINE_ROLL,
        "<p>Roll Call No. 151</p><p>Yeas—12</p>",
        "<p>Albert Bellino</p>",
        "<p>Chang Cherry Geiss Greene McDonald Rivet</p>",
        "<p>Hauck Hertel Irwin Klinefelt McCann</p>",
        "<p>Nays—0</p><p>Excused—0</p><p>In The Chair: Brinks</p>",
    )
    results = _parse(monkeypatch, html, rc_num="151")

    assert results["yes"] == [
        "Albert", "Bellino", "Chang", "Cherry", "Geiss", "Greene",
        "McDonald Rivet", "Hauck", "Hertel", "Irwin", "Klinefelt", "McCann",
    ]  # fmt: skip


# --- OPEN-1082: a roll call that IS found takes its counts from the action text's tally ---
#
# The action texts are the real stored texts (Mac replica); the journal PAGES are CONSTRUCTED
# (the real Senate Journal pages were never read: Michigan is a WAF state).


def _counts(vote):
    return {c["option"]: c["value"] for c in vote.counts}


def test_found_roll_call_with_no_names_takes_the_text_tally_and_passes(
    monkeypatch, caplog
):
    # HB 5249 #191-like: the paragraph is found, every option is empty
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 191</p><p>Yeas—0</p><p>Nays—0</p><p>In The Chair: Brinks</p>",
    )
    with caplog.at_level(logging.WARNING):
        (vote,) = _votes_from_page(
            monkeypatch,
            html,
            "SJ 62",
            "PASSED; GIVEN IMMEDIATE EFFECT ROLL CALL # 191 YEAS 36 NAYS 0 EXCUSED 2 NOT VOTING 0",
        )
    assert _counts(vote) == {"yes": 36, "no": 0, "other": 2}
    assert vote.result == "pass"
    assert vote.votes == []  # no voter is invented
    assert "vote count mismatch" in caplog.text


def test_found_roll_call_with_a_short_roster_takes_text_counts_and_keeps_names(
    monkeypatch, caplog
):
    # SB 49 #151-like: 3 names read, the journal printed 20 yeas, 15 nays
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 151</p><p>Yeas—20</p><p>Albert Bellino</p>",
        "<p>Nays—15</p><p>Hauck</p><p>In The Chair: Brinks</p>",
    )
    with caplog.at_level(logging.WARNING):
        (vote,) = _votes_from_page(
            monkeypatch,
            html,
            "SJ 62",
            "PASSED ROLL CALL # 151 YEAS 20 NAYS 15 EXCUSED 3 NOT VOTING 0",
        )
    assert _counts(vote) == {"yes": 20, "no": 15, "other": 3}
    assert vote.result == "pass"
    assert sorted((v["option"], v["voter_name"]) for v in vote.votes) == [
        ("no", "Hauck"),
        ("yes", "Albert"),
        ("yes", "Bellino"),
    ]
    assert "vote count mismatch for SB 1" in caplog.text


def test_found_roll_call_with_names_under_the_wrong_header_takes_text_counts(
    monkeypatch,
):
    # HB 4543 #343-like: all names landed under Yeas, none under Nays
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 343</p><p>Yeas—35</p><p>Albert Bellino Hauck Hoitenga</p>",
        "<p>Nays—0</p><p>In The Chair: Brinks</p>",
    )
    (vote,) = _votes_from_page(
        monkeypatch,
        html,
        "SJ 62",
        "PASSED; GIVEN IMMEDIATE EFFECT ROLL CALL # 343 YEAS 31 NAYS 4 EXCUSED 2 NOT VOTING 0",
    )
    assert _counts(vote) == {"yes": 31, "no": 4, "other": 2}
    assert vote.result == "pass"


def test_found_roll_call_without_a_tally_in_the_text_keeps_the_roster_counts(
    monkeypatch,
):
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 184</p><p>Yeas—2</p><p>Albert Bellino</p>",
        "<p>Nays—1</p><p>Hauck</p><p>In The Chair: Brinks</p>",
    )
    (vote,) = _votes_from_page(monkeypatch, html, "SJ 62", "PASSED ROLL CALL # 184")
    assert _counts(vote) == {"yes": 2, "no": 1, "other": 0}
    assert vote.result == "pass"


def test_found_roll_call_with_no_names_and_no_tally_stays_zero(monkeypatch):
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 184</p><p>Yeas—0</p><p>Nays—0</p><p>In The Chair: Brinks</p>",
    )
    (vote,) = _votes_from_page(monkeypatch, html, "SJ 62", "PASSED ROLL CALL # 184")
    assert _counts(vote) == {"yes": 0, "no": 0, "other": 0}


def test_found_roll_call_defeated_wording_still_fails_with_more_yeas(monkeypatch):
    # HB 4214 #167-like: the chamber's own word "defeated" beats 52 > 51
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 167</p><p>Yeas—1</p><p>Albert</p>",
        "<p>Nays—0</p><p>In The Chair: Brinks</p>",
    )
    (vote,) = _votes_from_page(
        monkeypatch,
        html,
        "HJ 62",
        "defeated Roll Call #167 Yeas 52 Nays 51 Excused 0 Not Voting 7",
    )
    assert _counts(vote) == {"yes": 52, "no": 51, "other": 7}
    assert vote.result == "fail"


def test_found_roll_call_that_agrees_with_the_text_is_unchanged(monkeypatch, caplog):
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 184</p><p>Yeas—2</p><p>Albert Bellino</p>",
        "<p>Nays—1</p><p>Hauck</p><p>In The Chair: Brinks</p>",
    )
    with caplog.at_level(logging.WARNING):
        (vote,) = _votes_from_page(
            monkeypatch,
            html,
            "SJ 62",
            "PASSED ROLL CALL # 184 YEAS 2 NAYS 1 EXCUSED 0 NOT VOTING 0",
        )
    assert _counts(vote) == {"yes": 2, "no": 1, "other": 0}
    assert len(vote.votes) == 3
    assert "vote count mismatch" not in caplog.text


def test_found_roll_call_with_only_a_nays_figure_in_the_text_still_uses_the_text(
    monkeypatch,
):
    html = _journal(
        SENATE_OPENING_ROLL,
        "<p>Roll Call No. 184</p><p>Yeas—1</p><p>Albert</p><p>Nays—0</p><p>In The Chair: Brinks</p>",
    )
    (vote,) = _votes_from_page(
        monkeypatch, html, "SJ 62", "FAILED ROLL CALL # 184 NAYS 30"
    )
    assert _counts(vote) == {"yes": 0, "no": 30, "other": 0}


@pytest.mark.parametrize(
    "action, yes, no, other",
    [  # the eight real stored action texts of OPEN-1082, each against a found-but-empty roll call
        ("PASSED; GIVEN IMMEDIATE EFFECT ROLL CALL # 191 YEAS 36 NAYS 0 EXCUSED 2 NOT VOTING 0", 36, 0, 2),  # HB 5249
        ("PASSED ROLL CALL # 193 YEAS 24 NAYS 12 EXCUSED 2 NOT VOTING 0", 24, 12, 2),  # SB 373
        ("PASSED ROLL CALL # 176 YEAS 35 NAYS 1 EXCUSED 2 NOT VOTING 0", 35, 1, 2),  # HB 4746
        ("PASSED ROLL CALL # 174 YEAS 33 NAYS 3 EXCUSED 2 NOT VOTING 0", 33, 3, 2),  # HB 5570
        ("PASSED ROLL CALL # 151 YEAS 20 NAYS 15 EXCUSED 3 NOT VOTING 0", 20, 15, 3),  # SB 49
        ("PASSED ROLL CALL # 152 YEAS 20 NAYS 15 EXCUSED 3 NOT VOTING 0", 20, 15, 3),  # SB 50
        ("PASSED; GIVEN IMMEDIATE EFFECT ROLL CALL # 343 YEAS 31 NAYS 4 EXCUSED 2 NOT VOTING 0", 31, 4, 2),  # HB 4543
        ("HOUSE AMENDMENT(S) CONCURRED IN ROLL CALL # 117 YEAS 36 NAYS 1 EXCUSED 1 NOT VOTING 0", 36, 1, 1),  # SB 240
    ],
)  # fmt: skip
def test_the_eight_real_action_texts_give_their_printed_tally_on_a_found_roll_call(
    monkeypatch, action, yes, no, other
):
    rc = re.search(r"ROLL CALL # (\d+)", action).group(1)
    html = _journal(
        SENATE_OPENING_ROLL,
        f"<p>Roll Call No. {rc}</p><p>Yeas—0</p><p>Nays—0</p><p>In The Chair: Brinks</p>",
    )
    (vote,) = _votes_from_page(monkeypatch, html, "SJ 62", action)
    assert _counts(vote) == {"yes": yes, "no": no, "other": other}
    assert vote.result == "pass"


# ═══════════════════════════════════════════════════════════════════════════
# Each vote carries a dedupe_key from the roll call's own address (journal page + number + bill).
# The rows are the stored rows of HB 4518 (Mac replica, 2026-12-16: Senate roll call #183 of
# 2026-07-03 is stored twice, under two motion texts); the page is rebuilt from them, so the
# fixture is CONSTRUCTED in the shape the other tests here use, not a saved site page.
# ═══════════════════════════════════════════════════════════════════════════


def test_vote_dedupe_key_is_journal_page_number_and_bill(monkeypatch):
    scraper = _make_scraper()
    _stub_roll_calls(monkeypatch, scraper, 3, 1)
    rows = [
        (
            "07/03/2026",
            "SJ 62",
            "PASSED ROLL CALL # 183 YEAS 35 NAYS 1 EXCUSED 2 NOT VOTING 0",
        ),
        ("07/03/2026", "HJ 56", "roll call Roll Call #322 Yeas 107 Nays 1"),
        # same number, other day and other chamber: other votes
        ("07/09/2026", "SJ 70", "PASSED ROLL CALL # 183 YEAS 30 NAYS 6"),
        ("07/09/2026", "HJ 70", "roll call Roll Call #183 Yeas 60 Nays 40"),
    ]
    votes = list(scraper.scrape_votes(_bill("HB 4518"), _history_html(rows)))
    keys = [v.dedupe_key for v in votes]
    assert len(keys) == 4 and len(set(keys)) == 4
    assert keys[0] == (
        "https://legislature.mi.gov/documents/2025-2026/Journal/Senate/htm/"
        "2025-SJ 62.htm#183#HB 4518"
    )
    assert keys[1].endswith("/House/htm/2025-HJ 56.htm#322#HB 4518")


def test_vote_dedupe_key_differs_per_bill(monkeypatch):
    scraper = _make_scraper()
    _stub_roll_calls(monkeypatch, scraper, 3, 1)
    rows = [("07/03/2026", "SJ 62", "PASSED ROLL CALL # 183 YEAS 35 NAYS 1")]
    a = list(scraper.scrape_votes(_bill("HB 4518"), _history_html(rows)))
    b = list(scraper.scrape_votes(_bill("HB 4519"), _history_html(rows)))
    assert a[0].dedupe_key != b[0].dedupe_key


def test_one_roll_call_listed_twice_is_one_vote(monkeypatch):
    # HB 4518: "PASSED ROLL CALL # 183" and "PASSED; GIVEN IMMEDIATE EFFECT ROLL CALL # 183" are
    # the same Senate roll call. A repeated key fails the import, so it is yielded once.
    scraper = _make_scraper()
    _stub_roll_calls(monkeypatch, scraper, 3, 1)
    rows = [
        (
            "07/03/2026",
            "SJ 62",
            "PASSED ROLL CALL # 183 YEAS 35 NAYS 1 EXCUSED 2 NOT VOTING 0",
        ),
        (
            "07/03/2026",
            "SJ 62",
            "PASSED; GIVEN IMMEDIATE EFFECT ROLL CALL # 183 YEAS 35 NAYS 1 EXCUSED 2 NOT VOTING 0",
        ),
    ]
    votes = list(scraper.scrape_votes(_bill("HB 4518"), _history_html(rows)))
    assert len(votes) == 1
    assert votes[0].motion_text.startswith("PASSED ROLL CALL")


def test_vote_dedupe_key_differs_across_sessions(monkeypatch):
    # the importer looks a key up across every session: the same bill number and roll call number
    # in another session must not match this one (the journal address carries the session)
    scraper = _make_scraper()
    _stub_roll_calls(monkeypatch, scraper, 3, 1)
    rows = [("07/03/2026", "SJ 62", "PASSED ROLL CALL # 183 YEAS 35 NAYS 1")]
    old = Bill("HB 4518", "2023-2024", "t", chamber="lower", classification="bill")
    keys = [
        next(scraper.scrape_votes(b, _history_html(rows))).dedupe_key
        for b in (_bill("HB 4518"), old)
    ]
    assert keys[0] != keys[1]
    assert "/2023-2024/" in keys[1]


# --- OPEN-1082: a real 404 on a roll-call document is not a WAF block ---
#
# Prod's 12-18 Michigan run logged 16 "WAF block detected" skip lines, all one HTTP 404: the
# House journal of the newest sitting day, not published when the nightly runs. A 404 now gets
# its own wording and is not counted; a 403, a challenge page, a 429 or a refused connection
# (all WafBlockDetected, or a non-404 HTTPError) keep the old wording and the old count.

JOURNAL_404_URL = "https://legislature.mi.gov/documents/2025-2026/Journal/House/htm/2026-HJ-12-17-090.htm?x=1"


def _http_error(status):
    class FakeHTTPResponse:
        status_code = status
        url = JOURNAL_404_URL
        text = "Not Found"

    return scrapelib.HTTPError(FakeHTTPResponse())


def _fetch_raises(monkeypatch, *excs):
    """Each call of mi_waf_get raises the next exception, or returns a good journal page."""
    queue = list(excs)

    def fake(request_func):
        if queue:
            exc = queue.pop(0)
            if exc is not None:
                raise exc
        return FakeVoteResponse(VALID_ROLL_CALL_HTML)

    monkeypatch.setattr("mi.bills.mi_waf_get", fake)


def _capture_scraper_warnings(scraper):
    lines = []
    scraper.warning = lines.append
    return lines


def test_404_is_skipped_with_its_own_wording_and_not_counted(monkeypatch):
    scraper = _make_scraper()
    lines = _capture_scraper_warnings(scraper)
    _fetch_raises(monkeypatch, _http_error(404))

    assert scraper.parse_roll_call(JOURNAL_404_URL, "7", "2025-2026") is None

    assert scraper._consecutive_waf_blocks == 0
    assert lines == [
        "Skipping roll call #7 document: 404 while retrieving "
        "(page not published or wrong address) "
        "(/documents/2025-2026/Journal/House/htm/2026-HJ-12-17-090.htm)"
    ]
    assert "waf block" not in lines[0].lower()


def test_many_404s_in_a_row_never_abort_the_run(monkeypatch):
    scraper = _make_scraper()
    lines = _capture_scraper_warnings(scraper)
    n = MAX_CONSECUTIVE_WAF_BLOCKS * 6  # the 12-18 run had 16 of them
    _fetch_raises(monkeypatch, *[_http_error(404) for _ in range(n)])

    for _ in range(n):
        assert scraper.parse_roll_call(JOURNAL_404_URL, "7", "2025-2026") is None

    assert scraper._consecutive_waf_blocks == 0
    assert len(lines) == n
    assert not any("WAF block detected" in line for line in lines)
    # the run really continues: the next page that exists parses normally
    assert scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")["no"] == ["Doe"]


def test_403_keeps_the_old_wording_counts_and_aborts_at_three(monkeypatch):
    scraper = _make_scraper()
    lines = _capture_scraper_warnings(scraper)
    _fetch_raises(monkeypatch, *[_http_error(403) for _ in range(3)])

    for expected in (1, 2):
        assert scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026") is None
        assert scraper._consecutive_waf_blocks == expected
    with pytest.raises(ScrapeError):
        scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")

    assert lines[0].startswith("Skipping roll call #1 document (")
    assert "WAF block detected even after cookie re-warm" in lines[0]
    assert "consecutive blocks: 1" in lines[0]


def test_429_and_challenge_page_and_connection_error_still_count(monkeypatch):
    for exc in (
        _http_error(429),
        WafBlockDetected("response matched known WAF block-page marker 'captcha'"),
        WafBlockDetected("connection refused"),
    ):
        scraper = _make_scraper()
        lines = _capture_scraper_warnings(scraper)
        _fetch_raises(monkeypatch, exc)
        scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
        assert scraper._consecutive_waf_blocks == 1
        assert "WAF block detected" in lines[0]


def test_404_between_blocks_neither_hides_nor_resets_them(monkeypatch):
    # The rule: only real blocks are counted, and only a real success resets. Block, 404,
    # block, block aborts at the third BLOCK (the fourth failure), not at the third failure.
    scraper = _make_scraper()
    _capture_scraper_warnings(scraper)
    _fetch_raises(
        monkeypatch,
        _http_error(403),
        _http_error(404),
        _http_error(403),
        _http_error(403),
    )

    scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
    scraper.parse_roll_call(JOURNAL_404_URL, "2", "2025-2026")
    assert scraper._consecutive_waf_blocks == 1  # the 404 did not reset it
    scraper.parse_roll_call(ROLL_CALL_URL, "3", "2025-2026")
    assert scraper._consecutive_waf_blocks == 2  # ...and was not counted
    with pytest.raises(ScrapeError):
        scraper.parse_roll_call(ROLL_CALL_URL, "4", "2025-2026")


def test_real_success_after_a_404_still_resets_the_counter(monkeypatch):
    scraper = _make_scraper()
    _capture_scraper_warnings(scraper)
    _fetch_raises(monkeypatch, _http_error(403), _http_error(404), None)

    scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
    scraper.parse_roll_call(JOURNAL_404_URL, "2", "2025-2026")
    scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")
    assert scraper._consecutive_waf_blocks == 0


def test_a_block_that_carries_a_404_response_is_still_a_block(monkeypatch):
    # a fake-404 block page is raised as WafBlockDetected: whatever it carries, it is a block
    scraper = _make_scraper()
    lines = _capture_scraper_warnings(scraper)
    blocked = WafBlockDetected("404 response matched fake-404 WAF block-page heuristic")
    blocked.response = _http_error(404).response
    _fetch_raises(monkeypatch, blocked)

    scraper.parse_roll_call(ROLL_CALL_URL, "1", "2025-2026")

    assert scraper._consecutive_waf_blocks == 1
    assert "WAF block detected" in lines[0]
