"""OPEN-1391: Wisconsin's vote page is requested at its final address, not through the 302.

/document/votes/2025/av0301 answers a 302 to /2025/related/votes/assembly/av0301. In every cloud probe the first vote page was
refused (429) on that second request, which the client made in the same second as the 302 (OPEN-1189, OPEN-1287 request log:
429 on the redirect TARGET). The page-save step, which asks for final URLs, got 200. The URLs below are the real ones named in
the probe reports and prod notes (av0301, av0302, av0084, sv0261, sv0001); the page bodies are CONSTRUCTED in the shape the
parser reads, because no vote-page body was saved with the probe samples (only the 134-byte 429). Nothing is requested.
"""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402
import scrapelib  # noqa: E402
import wi  # noqa: E402
from openstates.scrape import VoteEvent  # noqa: E402
from wi.bills import WIBillScraper  # noqa: E402

BASE = "https://docs.legis.wisconsin.gov"

# (stored vote URL, the final URL the site's 302 leads to)
MAPPED = [
    (
        f"{BASE}/document/votes/2025/av0301",
        f"{BASE}/2025/related/votes/assembly/av0301",
    ),
    (
        f"{BASE}/document/votes/2025/av0084",
        f"{BASE}/2025/related/votes/assembly/av0084",
    ),
    (
        f"{BASE}/document/votes/2025/av0302",
        f"{BASE}/2025/related/votes/assembly/av0302",
    ),
    (f"{BASE}/document/votes/2025/sv0261", f"{BASE}/2025/related/votes/senate/sv0261"),
    (f"{BASE}/document/votes/2025/sv0001", f"{BASE}/2025/related/votes/senate/sv0001"),
    (
        f"{BASE}/document/votes/2026/av0007",
        f"{BASE}/2026/related/votes/assembly/av0007",
    ),
    (f"{BASE}/document/votes/2026/sv0007", f"{BASE}/2026/related/votes/senate/sv0007"),
]

# not a /document/votes/<year>/(av|sv)N address: these keep the old route
UNMAPPED = [
    f"{BASE}/document/journals/2025/hist233770",  # a committee vote's journal link
    f"{BASE}/2025/related/votes/assembly/av0301",  # already final
    f"{BASE}/document/votes/2025/av0301/extra",
    f"{BASE}/document/votes/2025/xv0301",
    f"{BASE}/document/votes/2025/av",
    "https://example.com/document/votes/2025/av0301",
]


def house_page(n):
    names = [("Y", f"ADAMS{n}"), ("Y", "SPEAKER"), ("N", f"BAKER{n}"), ("x", "CLARK")]
    trs = "".join(
        f"<tr><td>{v if v == 'Y' else ''}</td><td>{v if v == 'N' else ''}</td>"
        f"<td>{v if v == 'x' else ''}</td><td>{name}</td></tr>"
        for v, name in names
    )
    return (
        f"<html><div><p><b>x</b><b>Motion {n}</b></p>"
        f"<p>AYES - 2 NAYS - 1 NOT VOTING - 1</p></div>"
        f"<div><strong>Speaker Vos</strong></div><table><tbody>{trs}</tbody></table></html>"
    )


def senate_page(n):
    def row(label, names):
        inner = "".join(f"<tr><td>{x}</td></tr>" for x in names)
        return (
            f'<tr><td class="vote-count">{label}-{len(names)}</td>'
            f"<td><table>{inner}</table></td></tr>"
        )

    return (
        f"<html><div><p><b>x</b><b>Motion {n}</b></p></div>"
        f'<table class="senate"><tbody>'
        + row("Ayes", [f"Smith{n}", "Jones"])
        + row("Noes", [f"Lee{n}"])
        + row("Not voting", [])
        + "</tbody></table></html>"
    )


def make(monkeypatch, served):
    scraper = WIBillScraper(wi.Wisconsin(), "/tmp/wi-final-url-test")
    scraper._sleep = lambda s: None
    scraper.requested, scraper.served = [], served

    def fake_get(self, url, *a, **k):
        self.requested.append(url)
        body = self.served[url]
        return types.SimpleNamespace(text=body, content=body.encode())

    monkeypatch.setattr(scrapelib.Scraper, "get", fake_get)
    return scraper


def vote(chamber):
    return VoteEvent(
        chamber=chamber,
        start_date="2025-01-01",
        motion_text="m",
        result="pass",
        classification=[],
        legislative_session="2025",
        bill="AB 1",
    )


@pytest.mark.parametrize("stored,final", MAPPED)
def test_the_final_address_is_requested_once_without_the_redirect(
    monkeypatch, stored, final
):
    s = make(monkeypatch, {final: "<html/>"})
    s.get_vote_page(stored)
    assert s.requested == [final]


@pytest.mark.parametrize("url", UNMAPPED)
def test_any_other_address_goes_the_old_way(monkeypatch, url):
    s = make(monkeypatch, {url: "<html/>"})
    s.get_vote_page(url)
    assert s.requested == [url]


@pytest.mark.parametrize("n,pair", list(enumerate(MAPPED)))
def test_the_parsed_vote_is_the_same_as_through_the_redirect(monkeypatch, n, pair):
    stored, final = pair
    house = "/assembly/" in final
    page = house_page(n) if house else senate_page(n)
    # the old route: the stored URL answers (after its 302) with this very page; the new route asks the final address
    old = make(monkeypatch, {stored: page})
    old.final_vote_page_url = (
        lambda url: url
    )  # the 302 route: ask the stored URL as it is
    new = make(monkeypatch, {final: page})
    results = []
    for s in (old, new):
        v = vote("lower" if house else "upper")
        (s.add_house_votes if house else s.add_senate_votes)(v, stored)
        results.append(
            (
                v.motion_text,
                sorted((x["option"], x["voter_name"]) for x in v.votes),
                sorted((c["option"], c["value"]) for c in v.counts),
            )
        )
    assert results[0] == results[1]
    assert results[1][0] == f"Motion {n}"
    assert len(results[1][1]) == (
        4 if house else 3
    )  # house: 3 named + not voting; senate: 2+1
    assert old.requested == [stored] and new.requested == [final]


def test_the_votes_pages_use_the_final_address_and_the_gap_still_applies(monkeypatch):
    s = make(monkeypatch, {f: "<html/>" for _, f in MAPPED})
    sleeps = []
    s._sleep = sleeps.append
    s._clock = lambda: 1000.0
    for stored, _ in MAPPED[:2]:
        s.get_vote_page(stored)
    assert s.requested == [f for _, f in MAPPED[:2]]
    assert sleeps == [10]  # the OPEN-1191 gap is untouched


@pytest.mark.parametrize(
    "method,stored",
    [("add_house_votes", MAPPED[0][0]), ("add_senate_votes", MAPPED[3][0])],
)
@pytest.mark.parametrize("status,raises", [(404, False), (429, True), (500, True)])
def test_a_404_still_warns_and_any_other_refusal_still_raises(
    monkeypatch, method, stored, status, raises
):
    s = WIBillScraper(wi.Wisconsin(), "/tmp/wi-final-url-test")
    s._sleep = lambda s: None
    s.warnings = []
    s.warning = lambda m, *a: s.warnings.append(m % a if a else m)

    def fake_get(self, url, *a, **k):
        raise scrapelib.HTTPError(
            types.SimpleNamespace(status_code=status, url=url, text="")
        )

    monkeypatch.setattr(scrapelib.Scraper, "get", fake_get)
    v = vote("lower")
    if raises:
        with pytest.raises(ValueError, match="refused") as err:
            getattr(s, method)(v, stored)
        assert stored in str(err.value) and str(status) in str(err.value)
    else:
        getattr(s, method)(v, stored)
        assert len(s.warnings) == 1 and v.votes == []
