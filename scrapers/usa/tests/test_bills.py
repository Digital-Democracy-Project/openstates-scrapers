import logging
import os

import lxml.html
import pytest

from openstates.exceptions import EmptyScrape
from openstates.utils import get_pseudo_id

from usa.bills import (
    USBillScraper,
    _US_BILL_URL_RE,
    _normalize_bill_no_input,
    _us_bill_no_key,
)


FIXTURE_DIR = os.path.join(os.path.dirname(__file__))


def make_scraper():
    return USBillScraper(jurisdiction="usa", datadir="/tmp")


def _load_page(filename):
    with open(os.path.join(FIXTURE_DIR, filename), "rb") as f:
        return lxml.html.fromstring(f.read())


class FakeResponse:
    def __init__(self, content):
        self.content = content


SITEMAP_INDEX_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap>
    <loc>https://www.govinfo.gov/sitemap/bulkdata/BILLSTATUS/119hr/sitemap.xml</loc>
    <lastmod>2026-04-21T20:20:00.649Z</lastmod>
  </sitemap>
  <sitemap>
    <loc>https://www.govinfo.gov/sitemap/bulkdata/BILLSTATUS/119s/sitemap.xml</loc>
    <lastmod>2026-04-21T20:20:00.649Z</lastmod>
  </sitemap>
</sitemapindex>
"""

# HR76's lastmod is deliberately much older than the others -- used to prove bill_no
# targeting bypasses the start-date cutoff (see test_scrape_with_bill_no_bypasses_start_cutoff).
HR_SITEMAP_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://www.govinfo.gov/bulkdata/BILLSTATUS/119/hr/BILLSTATUS-119hr160.xml</loc>
    <lastmod>2026-04-21T20:20:00.649Z</lastmod>
  </url>
  <url>
    <loc>https://www.govinfo.gov/bulkdata/BILLSTATUS/119/hr/BILLSTATUS-119hr76.xml</loc>
    <lastmod>2000-01-01T00:00:00.000Z</lastmod>
  </url>
  <url>
    <loc>https://www.govinfo.gov/bulkdata/BILLSTATUS/119/hr/BILLSTATUS-119hr9999.xml</loc>
    <lastmod>2026-07-13T23:39:29.830Z</lastmod>
  </url>
</urlset>
"""

S_SITEMAP_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://www.govinfo.gov/bulkdata/BILLSTATUS/119/s/BILLSTATUS-119s325.xml</loc>
    <lastmod>2026-05-01T00:00:00.000Z</lastmod>
  </url>
  <url>
    <loc>https://www.govinfo.gov/bulkdata/BILLSTATUS/119/s/BILLSTATUS-119s9999.xml</loc>
    <lastmod>2026-06-01T00:00:00.000Z</lastmod>
  </url>
</urlset>
"""

HR160_URL = "https://www.govinfo.gov/bulkdata/BILLSTATUS/119/hr/BILLSTATUS-119hr160.xml"
HR76_URL = "https://www.govinfo.gov/bulkdata/BILLSTATUS/119/hr/BILLSTATUS-119hr76.xml"
HR9999_URL = (
    "https://www.govinfo.gov/bulkdata/BILLSTATUS/119/hr/BILLSTATUS-119hr9999.xml"
)
S325_URL = "https://www.govinfo.gov/bulkdata/BILLSTATUS/119/s/BILLSTATUS-119s325.xml"
S9999_URL = "https://www.govinfo.gov/bulkdata/BILLSTATUS/119/s/BILLSTATUS-119s9999.xml"


def _mock_sitemaps(scraper):
    def fake_get(url):
        if "sitemapindex.xml" in url:
            return FakeResponse(SITEMAP_INDEX_XML)
        if "119hr/sitemap.xml" in url:
            return FakeResponse(HR_SITEMAP_XML)
        if "119s/sitemap.xml" in url:
            return FakeResponse(S_SITEMAP_XML)
        raise ValueError(f"unexpected url in test: {url}")

    scraper.get = fake_get


def _record_parse_bill(scraper):
    processed = []
    scraper.parse_bill = lambda url, scrape_hearings=True: processed.append(
        url
    ) or iter(())
    return processed


# --- unit tests: normalization helpers ---


def test_us_bill_no_key_strips_leading_zeros_and_uppercases():
    assert _us_bill_no_key("hr", "0160") == "HR160"
    assert _us_bill_no_key("S", "325") == "S325"
    assert _us_bill_no_key("hjres", "68") == "HJRES68"


def test_normalize_bill_no_input_matches_us_bill_no_key_regardless_of_formatting():
    assert _normalize_bill_no_input("HR160") == "HR160"
    assert _normalize_bill_no_input("hr160") == "HR160"
    assert _normalize_bill_no_input("HR 0160") == "HR160"
    assert _normalize_bill_no_input("H.R. 160") == "HR160"
    assert _normalize_bill_no_input("S325") == "S325"


def test_us_bill_url_re_extracts_type_and_num_from_a_real_shaped_url():
    match = _US_BILL_URL_RE.search(HR160_URL)
    assert match is not None
    assert match.groups() == ("hr", "160")
    assert _us_bill_no_key(*match.groups()) == "HR160"


# --- scrape()-level tests ---


def test_scrape_with_bill_no_only_processes_the_matching_bill():
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    processed = _record_parse_bill(scraper)

    list(scraper.scrape(session="119", bill_no="HR160"))

    assert processed == [HR160_URL]


def test_scrape_with_multi_bill_no_processes_all_requested_bills_only():
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    processed = _record_parse_bill(scraper)

    list(scraper.scrape(session="119", bill_no="HR160,S325"))

    assert sorted(processed) == sorted([HR160_URL, S325_URL])


def test_scrape_without_bill_no_processes_every_bill_unchanged():
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    processed = _record_parse_bill(scraper)

    list(scraper.scrape(session="119"))

    assert sorted(processed) == sorted(
        [HR160_URL, HR76_URL, HR9999_URL, S325_URL, S9999_URL]
    )


def test_scrape_with_bill_no_bypasses_start_cutoff():
    # Without bill_no, this start value excludes HR76 (lastmod 2000, well before start) but
    # HR160/HR9999/S325/S9999 are all newer than it -- OPEN-216's EmptyScrape guard keys off
    # of whether any real candidate was newer than the cutoff, not whether parse_bill()
    # actually yielded (see the dedicated tests below for why), so this pre-existing
    # zero-yield mock doesn't trip it: 4 of 5 candidates are newer than start=, so this
    # scrape completes normally, unaffected by that fix.
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    processed = _record_parse_bill(scraper)

    list(scraper.scrape(session="119", start="2020-01-01T00:00:00"))

    assert HR76_URL not in processed

    # With bill_no explicitly targeting it, HR76 is fetched regardless of that same
    # start cutoff -- an explicit target shouldn't be silently dropped for staleness.
    scraper2 = make_scraper()
    _mock_sitemaps(scraper2)
    processed2 = _record_parse_bill(scraper2)

    list(scraper2.scrape(session="119", start="2020-01-01T00:00:00", bill_no="HR76"))

    assert processed2 == [HR76_URL]


# --- OPEN-123: warn when a requested bill_no matched nothing ---
#
# US does its per-entry filtering in parse_bill_list(), which scrape() may call
# once per chamber sitemap, so the matched set is threaded into it and diffed
# back in scrape(). Members are keyed with the same _us_bill_no_key() the filter
# uses, so a padding/case difference can't produce a false "not found".


def _capture_warnings(scraper):
    warnings = []
    scraper.warning = lambda msg: warnings.append(msg)
    return warnings


def test_scrape_warns_on_unmatched_bill_no():
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    _record_parse_bill(scraper)
    warnings = _capture_warnings(scraper)

    list(scraper.scrape(session="119", bill_no="HR160,HR40404"))

    assert any("HR40404" in msg for msg in warnings)
    assert not any("HR160" in msg for msg in warnings)
    assert any("119" in msg for msg in warnings)


def test_scrape_does_not_warn_when_every_requested_bill_no_matched():
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    _record_parse_bill(scraper)
    warnings = _capture_warnings(scraper)

    list(scraper.scrape(session="119", bill_no="HR160,S325"))

    assert warnings == []


def test_scrape_does_not_warn_for_matches_spread_across_chamber_sitemaps():
    # HR160 is found walking the 119hr sitemap and S325 the 119s one -- two
    # separate parse_bill_list() calls. Diffing per call would warn about
    # whichever chamber was walked first. Guards that regression.
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    processed = _record_parse_bill(scraper)
    warnings = _capture_warnings(scraper)

    list(scraper.scrape(session="119", bill_no="S325"))

    assert processed == [S325_URL]
    assert warnings == []


def test_scrape_does_not_warn_on_padding_or_punctuation_difference():
    # "H.R. 0160" must satisfy the sitemap's own hr160 entry.
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    _record_parse_bill(scraper)
    warnings = _capture_warnings(scraper)

    list(scraper.scrape(session="119", bill_no="H.R. 0160"))

    assert warnings == []


def test_scrape_without_bill_no_never_warns():
    # bill_no is unset on every scheduled production run -- that path must not
    # gain any new warning behaviour.
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    _record_parse_bill(scraper)
    warnings = _capture_warnings(scraper)

    list(scraper.scrape(session="119"))

    assert warnings == []


# --- OPEN-216: a real incremental window with zero new bills must raise EmptyScrape,
# not let openstates-core's do_scrape() hard-fail the whole run. cloud_collector.py and
# run-scrape.sh both already catch that hard failure and treat it as a benign no-op via
# string-matching the scrape output (OPEN-152/OPEN-244) -- this fix is complementary, not
# a duplicate: it stops the crash at the source instead of relying on a wrapper to
# recognize and reclassify it after the fact, matching the pattern ut/bills.py already
# uses for the same situation.


def test_incremental_scrape_with_zero_new_bills_raises_empty_scrape():
    # All 5 sitemap entries have real lastmod dates well before this start=, so every one
    # is a genuine candidate that gets correctly filtered out -- not a fetch/parse failure.
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    _record_parse_bill(scraper)

    with pytest.raises(EmptyScrape):
        list(scraper.scrape(session="119", start="2027-01-01T00:00:00"))


def test_full_scrape_with_zero_bills_does_not_raise_empty_scrape():
    # No start= -- this is a full scrape, not incremental. scrape() itself never raises
    # ScrapeError directly (that's openstates-core's do_scrape(), one layer up, which this
    # repo doesn't re-test here); what this guards is narrower and specific to this fix:
    # the new EmptyScrape guard must not fire outside the incremental case, so a full
    # scrape finding nothing still just completes quietly, exactly as before this change,
    # leaving do_scrape()'s own existing hard-failure behavior for that case untouched.
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    scraper.parse_bill = lambda url, scrape_hearings=True: iter(())

    assert list(scraper.scrape(session="119")) == []


def test_incremental_scrape_with_no_real_candidates_does_not_raise_empty_scrape():
    # The session filter matches nothing at all in the sitemap index -- candidates_seen
    # stays 0, so this must NOT be mistaken for "asked and got nothing new". A real
    # unreachable-source failure would instead raise directly out of the earlier sitemap
    # fetch/parse calls; this covers the complementary "nothing to even consider" shape of
    # "no real candidates", which is the one this function's own logic can tell apart from
    # a genuine empty-window result.
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    _record_parse_bill(scraper)

    assert (
        list(scraper.scrape(session="999-no-such-session", start="2020-01-01T00:00:00"))
        == []
    )


def test_incremental_scrape_with_newer_entry_yielding_nothing_does_not_raise_empty_scrape():
    # pm-review (round 1): the key boundary this fix has to get right. HR160/HR9999/S325/
    # S9999 are all newer than this start=, so real work was found and attempted -- but
    # parse_bill() is mocked to yield nothing for any of them, simulating a real per-bill
    # parse failure that doesn't itself raise (a malformed detail page, say). This must NOT
    # be swallowed as EmptyScrape -- a real problem should still surface as a real failure
    # (openstates-core's own do_scrape(), not exercised directly here, is what raises
    # ScrapeError for this exact "yielded nothing at all" shape one layer up).
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    scraper.parse_bill = lambda url, scrape_hearings=True: iter(())

    assert list(scraper.scrape(session="119", start="2020-01-01T00:00:00")) == []


def test_incremental_scrape_with_a_real_yield_does_not_raise_empty_scrape():
    # The ordinary successful case: a real incremental run where at least one newer bill
    # actually yields a real object. EmptyScrape must never fire here -- confirms the fix
    # doesn't accidentally swallow real, successful incremental results too.
    scraper = make_scraper()
    _mock_sitemaps(scraper)
    scraper.parse_bill = lambda url, scrape_hearings=True: iter([object()])

    results = list(scraper.scrape(session="119", start="2020-01-01T00:00:00"))

    assert (
        len(results) == 4
    )  # HR160, HR9999, S325, S9999 -- everything newer than start=


# --- OPEN-293 (correction): the LIVE production vote-scraping code lives here, in
# bills.py's scrape_house_votes()/scrape_senate_votes() -- not in usa/votes.py. "votes" is
# commented out of UnitedStates.scrapers (scrapers/usa/__init__.py), so USVoteScraper is
# never invoked by any real run; os-update's own scraper lookup (`juris.scrapers[name]`)
# would KeyError on "votes" if anything ever tried. votes.py is a parallel, unused
# reimplementation of the identical Clerk/Senate-LIS parsing logic -- confirmed by diffing
# the two side by side, xpath for xpath. PRs #47/#48 fixed votes.py's copy of this bug; this
# fixes the same bug in the copy that actually runs. Fixtures mirror votes.py's own
# tests/roll293_hjres_fixture.xml (unmodified, identical XML shape) and
# tests/senate_*_fixture.xml (with <congress> added -- bills.py's scrape_senate_votes()
# reads session from the page itself, while votes.py's scrape_senate_vote() takes it as a
# parameter instead; that's the one real structural difference between the two copies).


def test_scrape_house_votes_normalizes_hjres_bill_id():
    """Real case: HJRES 1's roll-293 vote had bill_identifier "HJ RES 1" before this fix --
    matches no real bill, so the vote never linked to anything and was silently dropped."""
    scraper = make_scraper()
    page = _load_page("roll293_hjres_fixture.xml")

    vote = scraper.scrape_house_votes(
        bill=None, page=page, url="https://clerk.house.gov/evs/2026/roll293.xml"
    )

    assert vote.bill_identifier == "HJRES 1"


def test_scrape_senate_votes_normalizes_sjres_bill_id():
    """Real case: SJRES 55's roll-275 vote had bill_identifier "SJRes 55" before this fix --
    correct spacing, wrong case, so it still matched no real bill and was dropped."""
    scraper = make_scraper()
    page = _load_page("bills_senate_sjres_fixture.xml")

    votes = list(
        scraper.scrape_senate_votes(
            page,
            "https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_275.xml",
        )
    )

    assert len(votes) == 1
    assert votes[0].bill_identifier == "SJRES 55"


def test_scrape_senate_votes_normalizes_amendment_to_document_number():
    """The amendment_to_document_number branch (a vote on a free-standing amendment, not the
    bill itself) goes through the same normalize_senate_bill_id() call as document_name --
    confirms that branch actually gets normalized too, not just exercised structurally."""
    scraper = make_scraper()
    page = _load_page("bills_senate_amendment_fixture.xml")

    votes = list(
        scraper.scrape_senate_votes(
            page,
            "https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_280.xml",
        )
    )

    assert len(votes) == 1
    assert votes[0].bill_identifier == "SCONRES 10"


def test_scrape_senate_votes_still_skips_nominations_after_normalization():
    """Confirms the PN-nomination skip-check downstream of the normalization change still
    works -- a nomination vote (document_name "PN123", already bare/upper by convention) must
    still yield nothing, not get treated as a real bill vote."""
    scraper = make_scraper()
    page = _load_page("bills_senate_nomination_fixture.xml")

    votes = list(
        scraper.scrape_senate_votes(
            page,
            "https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_281.xml",
        )
    )

    assert votes == []


# OPEN-305: scrape_senate_votes()/scrape_house_votes() built each voter's pseudo-id from `name`
# alone -- `note=lis_id`/`note=bioguide` was stored on PersonVote for a later backfill script to
# read, but VoteEvent.vote() only adds "id" to the pseudo-id itself when passed explicitly, and
# neither call passed it. That meant resolve_person()'s identifier-based lookup (added for
# OPEN-2) never actually ran at import time, in either chamber -- only name-matching did, which
# fails 100% of the time for Senate `member_full` values and ambiguates for a real fraction of
# House ones. Confirmed against real production data via the RDS replica before this fix: every
# `note` value already had a correct PersonIdentifier row, so this was never a data problem.


def test_scrape_senate_votes_includes_lis_id_in_pseudo_id():
    scraper = make_scraper()
    page = _load_page("bills_senate_sjres_fixture.xml")

    votes = list(
        scraper.scrape_senate_votes(
            page,
            "https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_275.xml",
        )
    )

    assert len(votes) == 1
    voter_ids = {
        v["note"]: get_pseudo_id(v["voter_id"]).get("id") for v in votes[0].votes
    }
    assert voter_ids == {"S307": "S307", "S308": "S308"}


def test_scrape_house_votes_includes_bioguide_in_pseudo_id():
    scraper = make_scraper()
    page = _load_page("roll293_hjres_fixture.xml")

    vote = scraper.scrape_house_votes(
        bill=None, page=page, url="https://clerk.house.gov/evs/2026/roll293.xml"
    )

    voter_ids = {v["note"]: get_pseudo_id(v["voter_id"]).get("id") for v in vote.votes}
    assert voter_ids == {"A000370": "A000370", "G000598": "G000598"}


# OPEN-306: senate_statuses/vote_codes are hardcoded enums for fields Senate/House publish no
# schema for -- a bare dict[key] used to crash the whole remaining chamber scrape the first
# time a legislature used a phrasing not yet seen (real case: "Concurrent Resolution Rejected",
# HCONRES 89, 2026-09-26). These confirm the fix: an unmapped vote *result* skips just that one
# vote (real fixture's own result_text is "Joint Resolution Passed"); an unmapped vote *choice*
# skips just that one voter's row, not the whole vote.


def test_concurrent_resolution_rejected_maps_to_fail():
    scraper = make_scraper()
    assert scraper.senate_statuses["Concurrent Resolution Rejected"] == "fail"


def test_scrape_senate_votes_skips_the_whole_vote_on_an_unmapped_result():
    scraper = make_scraper()
    scraper.senate_statuses = {
        k: v
        for k, v in scraper.senate_statuses.items()
        if k != "Joint Resolution Passed"
    }
    page = _load_page("bills_senate_sjres_fixture.xml")

    votes = list(
        scraper.scrape_senate_votes(
            page,
            "https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_275.xml",
        )
    )

    assert votes == []


def test_scrape_senate_votes_skips_only_the_one_voter_with_an_unmapped_choice():
    scraper = make_scraper()
    scraper.vote_codes = {k: v for k, v in scraper.vote_codes.items() if k != "Nay"}
    page = _load_page("bills_senate_sjres_fixture.xml")

    votes = list(
        scraper.scrape_senate_votes(
            page,
            "https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_275.xml",
        )
    )

    assert len(votes) == 1
    voter_notes = {v["note"] for v in votes[0].votes}
    assert voter_notes == {"S307"}  # S308 (the "Nay" voter) was skipped, not crashed on


def test_scrape_house_votes_skips_only_the_one_voter_with_an_unmapped_choice():
    scraper = make_scraper()
    scraper.vote_codes = {k: v for k, v in scraper.vote_codes.items() if k != "Nay"}
    page = _load_page("roll293_hjres_fixture.xml")

    vote = scraper.scrape_house_votes(
        bill=None, page=page, url="https://clerk.house.gov/evs/2026/roll293.xml"
    )

    voter_notes = {v["note"] for v in vote.votes}
    assert voter_notes == {
        "G000598"
    }  # A000370 (the "Nay" voter) was skipped, not crashed on


# pm-review (OPEN-306): a single unmapped choice used by MANY voters -- not just one -- would
# otherwise look like a complete, trustworthy vote with a much smaller voter count than reality.
# These confirm the per-vote summary warning fires in that systemic case (both voters unmapped,
# not just the "Nay" one), giving an operator a single, clear signal instead of scattered
# per-voter noise.


def test_scrape_senate_votes_warns_with_a_summary_when_every_voter_is_unmapped(caplog):
    scraper = make_scraper()
    scraper.vote_codes = {}
    page = _load_page("bills_senate_sjres_fixture.xml")

    with caplog.at_level(logging.WARNING, logger="openstates"):
        votes = list(
            scraper.scrape_senate_votes(
                page,
                "https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_275.xml",
            )
        )

    assert len(votes) == 1
    assert votes[0].votes == []
    assert "2 voter(s) skipped due to an unmapped vote choice" in caplog.text


def test_scrape_house_votes_warns_with_a_summary_when_every_voter_is_unmapped(caplog):
    scraper = make_scraper()
    scraper.vote_codes = {}
    page = _load_page("roll293_hjres_fixture.xml")

    with caplog.at_level(logging.WARNING, logger="openstates"):
        vote = scraper.scrape_house_votes(
            bill=None, page=page, url="https://clerk.house.gov/evs/2026/roll293.xml"
        )

    assert vote.votes == []
    assert "2 voter(s) skipped due to an unmapped vote choice" in caplog.text


# --- OPEN-1274: each US vote carries a dedupe_key (congress + year-chamber-roll call number + bill).
# Fixtures are the saved Clerk/Senate pages above; a changed congress/year is set on the parsed page.

HOUSE_URL = "https://clerk.house.gov/evs/2026/roll205.xml"
SENATE_URL = (
    "https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_275.xml"
)


def _house_key(fixture="roll205_fixture.xml", congress=None, date=None):
    page = _load_page(fixture)
    if congress:
        page.xpath("//rollcall-vote/vote-metadata/congress")[0].text = congress
    if date:
        page.xpath("//rollcall-vote/vote-metadata/action-date")[0].text = date
    return make_scraper().scrape_house_votes(None, page, HOUSE_URL).dedupe_key


def _senate_key(fixture="bills_senate_sjres_fixture.xml", congress=None, date=None):
    page = _load_page(fixture)
    if congress:
        page.xpath("//roll_call_vote/congress")[0].text = congress
    if date:
        page.xpath("//roll_call_vote/vote_date")[0].text = date
    return list(make_scraper().scrape_senate_votes(page, SENATE_URL))[0].dedupe_key


def test_house_vote_key_is_congress_year_chamber_roll_call_and_bill():
    assert _house_key() == "119#us-2026-lower-205#HR 8646"


def test_senate_vote_key_is_congress_year_chamber_roll_call_and_bill():
    assert _senate_key() == "119#us-2025-upper-275#SJRES 55"


def test_vote_keys_for_the_120th_congress_are_exact():
    assert (
        _house_key(congress="120", date="4-Jun-2027") == "120#us-2027-lower-205#HR 8646"
    )
    assert (
        _senate_key(congress="120", date="May 21, 2027, 11:06 PM")
        == "120#us-2027-upper-275#SJRES 55"
    )


def test_vote_keys_differ_for_another_roll_call_chamber_congress_or_year():
    house = _house_key()
    assert _house_key("roll293_hjres_fixture.xml") != house  # another roll call
    assert _senate_key("bills_senate_amendment_fixture.xml") != _senate_key()
    assert _house_key(congress="120") != house  # another Congress
    assert _house_key(date="4-Jun-2027") != house  # numbers restart every year
    assert _senate_key(congress="120") != _senate_key()
    assert _senate_key(date="May 21, 2026, 11:06 PM") != _senate_key()
    # the same number in the two chambers never collides
    assert len({_house_key(), _senate_key()}) == 2
