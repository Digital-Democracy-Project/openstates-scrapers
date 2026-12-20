"""OPEN-1762 follow-up: in the range path an unseen page shape skips THAT measure, not the run.

Part B (2026S1) died once on an unseen page shape (a member page with no h1). The range path could still
raise on others (a vote count that is not a number, a history date in another format). Now each measure is
read completely into locals first; only when the whole read succeeded do its bill, votes and history reach
the scraper. A measure that fails is skipped with a WARNING (measure, exception class, page URL) and counted
in the closing line; if EVERY measure is skipped the scrape raises.

Real saved pages: the HB 1001 and SB 1 bill pages (2026S1) and the 2026S1 range page. NOT real (built here,
no real one is saved): the vote pages (a stub with the structure the scraper reads), the member pages (a stub
h1 page), and every "bad" page, which is a real page edited on purpose (a count changed to a word, a date
changed to another format).
"""
import os
import re
import sys
from unittest import mock

import pytest
from openstates.exceptions import EmptyScrape, ScrapeError
from openstates.scrape import Bill, VoteEvent

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ar import Arkansas  # noqa: E402
from ar.bills import ARBillScraper  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "ar")


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return handle.read()


RANGE_PAGE = fixture("arkleg_search_by_range_2026S1_page.html")
HB1001 = fixture("arkleg_2026S1_bill_information_HB1001_cosponsors.html")
SB1 = fixture("arkleg_2026S1_bill_information_SB1.html")
CURRENT_ONLY = "H|B|1004|An act to test|x|2027R\nS|B|1|A senate act|x|2027R"


def vote_page(yeas="2"):
    """A BUILT vote page (not a real one): the counts and four name lists the scraper's xpaths read."""
    return f"""<html><body><div id="bodyContent"><div><div>
<div><b>Yeas: {yeas}</b><b>Nays: 1</b><b>Non Voting: 0</b><b>Present: 0</b></div>
<div class="voteList"><a href="/Legislators/Detail?member=Ann+Lee&x=1">x</a></div>
<div class="voteList"><a href="/Legislators/Detail?member=Cy+Doe&x=1">x</a></div>
<div class="voteList"></div><div class="voteList"></div>
</div></div></div></body></html>"""


class Site:
    """scraper.get(url) over the saved pages. `vote_pages` maps a url fragment to a replacement vote page."""

    def __init__(self, hb=HB1001, sb=SB1, vote_pages=None):
        self.hb, self.sb = hb, sb
        self.vote_pages = vote_pages or {}
        self.urls = []

    def get(self, url, *args, **kwargs):
        self.urls.append(url)
        if "SearchByRange" in url:
            return mock.Mock(text=RANGE_PAGE)
        if "measureno=HB1001" in url:
            return mock.Mock(text=self.hb)
        if "measureno=SB1" in url:
            return mock.Mock(text=self.sb)
        if "/Bills/Votes" in url:
            for fragment, page in self.vote_pages.items():
                if fragment in url:
                    return mock.Mock(text=page)
            return mock.Mock(text=vote_page())
        raise AssertionError(f"unexpected url {url}")


def make_scraper(site):
    scraper = ARBillScraper(Arkansas(), "/tmp/")
    scraper.jurisdiction = Arkansas()
    scraper.get = site.get
    scraper.bills = {}  # the class attribute is shared between instances
    return scraper


def run(site, measures=CURRENT_ONLY, session="2026S1"):
    """The real scrape() (both chambers) over the pages; returns (scraper, yielded objects, warnings, infos)."""
    scraper = make_scraper(site)
    with mock.patch.object(
        scraper, "get_utf_16_ftp_content", return_value=measures
    ), mock.patch.object(
        scraper, "scrape_chamber", return_value="lower"
    ), mock.patch.object(
        scraper, "scrape_actions"
    ), mock.patch.object(
        scraper, "warning"
    ) as warning, mock.patch.object(
        scraper, "info"
    ) as info:
        out = list(scraper.scrape(session=session))
    return scraper, out, [c.args[0] for c in warning.call_args_list], info


DATE = re.compile(r"\d+/\d+/2026\s+\d+:\d+:\d+\s+[AP]M")


def with_bad_date(html, which):
    """The real page with ONE history date (the `which`-th, negative counts from the end) in another format."""
    spans = [m.span() for m in DATE.finditer(html)]
    start, end = spans[which]
    return html[:start] + "May 5, 2026" + html[end:]


def skips(warnings):
    return [
        w
        for w in warnings
        if w.startswith("Skipping") and not w.startswith("Skipping row")
    ]


def bills_of(out):
    return {o.identifier: o for o in out if isinstance(o, Bill)}


def votes_of(out):
    return [o for o in out if isinstance(o, VoteEvent)]


def closing_line(info):
    lines = [c.args[0] for c in info.call_args_list if "Range list" in c.args[0]]
    return lines[-1]


def test_ordinary_path_is_unchanged_hb1001_and_sb1_counts():
    scraper, out, warnings, info = run(Site())
    bills = bills_of(out)
    assert sorted(bills) == ["HB 1001", "SB 1"]
    hb, sb = bills["HB 1001"].as_dict(), bills["SB 1"].as_dict()
    # the same numbers as the #704 replay (sponsorships = primary + co-sponsors)
    assert len(hb["sponsorships"]) == 75 and len(sb["sponsorships"]) == 30
    assert len(hb["actions"]) == 13 and len(sb["actions"]) == 15
    assert [v["note"] for v in hb["versions"]] == ["Introduced", "Act 1"]
    assert [v["note"] for v in sb["versions"]] == ["Introduced", "Act 2"]
    assert len(votes_of(out)) == 4  # two roll calls on each page (stub vote pages)
    assert skips(warnings) == []
    assert sorted(scraper.history) == ["HB 1001", "SB 1"]
    assert (
        closing_line(info) == "Range list for 2026S1: 2 bills read, 0 measures skipped"
    )


def test_a_vote_page_with_a_non_integer_count_skips_that_measure_and_reads_the_next():
    # BUILT page: the stub vote page with "Yeas: many" (no real one exists); only HB 1001's House vote
    site = Site(vote_pages={"id=HB1001&rcs=1695": vote_page(yeas="many")})
    scraper, out, warnings, info = run(site)
    assert sorted(bills_of(out)) == [
        "SB 1"
    ]  # SB 1 is still read and yielded, with its votes
    assert len(votes_of(out)) == 2
    skipped = skips(warnings)
    assert len(skipped) == 1
    assert "HB1001" in skipped[0] and "ValueError" in skipped[0]
    assert (
        "https://www.arkleg.state.ar.us/assembly/2025/2026S1/Pages/BillInformation.aspx?measureno=HB1001"
        in skipped[0]
    )
    assert (
        closing_line(info)
        == "Range list for 2026S1: 1 bills read, 1 measures skipped (HB1001)"
    )


def test_a_bad_history_date_skips_that_measure_the_same_way():
    # BUILT page: SB 1's real page with one history date written in another format
    bad = with_bad_date(SB1, 1)  # [0] is a date outside the history table
    scraper, out, warnings, info = run(Site(sb=bad))
    assert sorted(bills_of(out)) == ["HB 1001"]
    skipped = skips(warnings)
    assert len(skipped) == 1
    assert "SB1" in skipped[0] and "ValueError" in skipped[0]
    assert "measureno=SB1" in skipped[0]
    assert (
        closing_line(info)
        == "Range list for 2026S1: 1 bills read, 1 measures skipped (SB1)"
    )


def test_a_measure_that_fails_halfway_leaves_nothing_half_built():
    # HB 1001: its sponsors, versions and all 13 actions are read, its FIRST vote is read, then the
    # second vote page (BUILT, a non-integer count) fails: the bill must not appear without its votes.
    site = Site(vote_pages={"id=HB1001&rcs=1695": vote_page(yeas="many")})
    scraper, out, warnings, info = run(site)
    assert "HB 1001" not in bills_of(out) and "HB 1001" not in scraper.bills
    assert "HB 1001" not in scraper.history
    assert [b for (b, v) in scraper.votes if b == "HB 1001"] == []
    assert all(v.bill_identifier != "HB 1001" for v in votes_of(out))
    # and the same for a failure in the middle of the actions: a LATE history row is bad, so the
    # earlier rows were already added to the Bill object when it fails
    scraper, out, warnings, info = run(Site(hb=with_bad_date(HB1001, 8)))
    assert len(skips(warnings)) == 1
    assert "HB 1001" not in scraper.history and "HB 1001" not in bills_of(out)
    assert [b for (b, v) in scraper.votes if b == "HB 1001"] == []
    assert sorted(bills_of(out)) == ["SB 1"]


def test_every_measure_skipped_raises_instead_of_looking_like_an_empty_run():
    site = Site(
        vote_pages={
            "id=HB1001&rcs=1695": vote_page(yeas="many"),
            "id=SB1&rcs=1697": vote_page(yeas="many"),
        }
    )
    with pytest.raises(ScrapeError) as error:
        run(site)
    assert "HB1001" in str(error.value) and "SB1" in str(error.value)
    assert not isinstance(error.value, EmptyScrape)  # the runner swallows EmptyScrape


def test_some_read_and_some_skipped_exits_normally():
    site = Site(vote_pages={"id=SB1&rcs=1697": vote_page(yeas="many")})
    scraper, out, warnings, info = run(site)
    assert sorted(bills_of(out)) == ["HB 1001"]


def test_the_regular_session_path_is_not_wrapped():
    # A current-session row (the non-range path): a bad vote count still raises, as before.
    site = Site(vote_pages={"/Bills/Votes": vote_page(yeas="many")})
    measures = "H|B|1001|A bill|x|2026S1"
    scraper = make_scraper(site)
    scraper.slug = "2026S1"
    scraper.biennium = "2025"
    scraper.session_name = "2026 First Extraordinary Session"
    scraper.votes, scraper.history = [], {}
    with mock.patch.object(
        scraper, "get_utf_16_ftp_content", return_value=measures
    ), mock.patch.object(scraper, "scrape_chamber", return_value="lower"):
        with pytest.raises(ValueError):
            scraper.scrape_bill("lower", "2026S1")
