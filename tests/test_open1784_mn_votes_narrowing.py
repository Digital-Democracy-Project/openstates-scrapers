"""OPEN-1784: Minnesota's House votes scraper honours the same narrowing as its bills scraper.

Call 1 of the Minnesota load ran the bills scraper with bill_type=resolution but the votes scraper walked the
whole session, so House votes of ~143 non-resolution bills were emitted for bills the run did not otherwise touch
and the importer deleted those bills' stored Senate votes (OPEN-1753). The votes scraper now takes the bills
scraper's filters; a narrowed call emits House votes only for the bills its bills scraper lists.
"""
import datetime
import os
import re
import sys
import types
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import VoteEvent  # noqa: E402
from mn.bills import MNBillScraper  # noqa: E402
from mn.vote_events import MNVoteScraper  # noqa: E402

# the shapes of the session's House vote summary ("Number"): bills, resolutions, concurrent resolutions of both
# chambers, low and high numbers
NUMBERS = [
    "HF0001",
    "HF0002",
    "HF0500",
    "HF0501",
    "SF0003",
    "SF0900",
    "HR0004",
    "SR0005",
    "HC0006",
    "SC0007",
]
# each bill's House vote dates: (old only) / (old and new) / (new only)
OLD, NEW = datetime.date(2025, 3, 13), datetime.date(2026, 12, 5)
DATES = {n: [OLD] for n in NUMBERS}
DATES["HF0002"] = [OLD, NEW]
DATES["SF0003"] = [NEW]


def _scraper(numbers=NUMBERS):
    scraper = MNVoteScraper.__new__(MNVoteScraper)
    scraper.warning = mock.Mock()
    scraper.post = lambda url, data: types.SimpleNamespace(
        json=lambda: [{"Number": n} for n in numbers]
    )

    def scrape_votes(session, bill_id, with_leading):
        return iter(
            VoteEvent(
                identifier=f"{bill_id} {n}",
                chamber="lower",
                start_date=d,
                motion_text="m",
                result="pass",
                classification="passage",
                legislative_session=session,
                bill=bill_id,
                bill_chamber="lower",
            )
            for n, d in enumerate(DATES[with_leading])
        )

    scraper.scrape_votes = scrape_votes
    return scraper


def _walked(**kw):
    out = []
    for e in _scraper().scrape(session="2025-2026", **kw):
        letters, number = e.identifier.rsplit(" ", 1)[0].split(" ")
        out.append(f"{letters}{int(number):04d}")
    return sorted(set(out))


def test_no_filter_emits_every_bill_as_before():
    assert _walked() == sorted(NUMBERS)


def test_no_number_range_means_every_number_not_a_default_window(monkeypatch):
    # the unfiltered scrape has no 1..9999 window: numbers outside it are still emitted
    scraper = _scraper(["HF0001", "HF10000", "SF12345"])
    monkeypatch.setitem(DATES, "HF10000", [OLD])
    monkeypatch.setitem(DATES, "SF12345", [OLD])
    out = {e.identifier.rsplit(" ", 1)[0] for e in scraper.scrape(session="2025-2026")}
    assert out == {"HF 1", "HF 10000", "SF 12345"}


def test_unfiltered_emits_every_event_of_every_bill():
    events = list(_scraper().scrape(session="2025-2026"))
    assert len(events) == sum(len(v) for v in DATES.values())


def test_bill_type_resolution_emits_only_resolutions():
    # call 1's shape: the bills scraper narrowed to resolutions; no HF/SF bill gets a House vote emitted
    assert _walked(bill_type="resolution") == ["HR0004", "SR0005"]


def test_bill_type_bill_and_concurrent():
    assert _walked(bill_type="bill") == [
        "HF0001",
        "HF0002",
        "HF0500",
        "HF0501",
        "SF0003",
        "SF0900",
    ]
    assert _walked(bill_type="concurrent") == ["HC0006", "SC0007"]


def test_chamber_filter():
    assert _walked(chamber="lower") == [
        "HC0006",
        "HF0001",
        "HF0002",
        "HF0500",
        "HF0501",
        "HR0004",
    ]
    assert _walked(chamber="upper") == ["SC0007", "SF0003", "SF0900", "SR0005"]


def test_bill_number_range_is_start_inclusive_end_exclusive():
    assert _walked(bill_num_start="2", bill_num_end="501") == [
        "HC0006",
        "HF0002",
        "HF0500",
        "HR0004",
        "SC0007",
        "SF0003",
        "SR0005",
    ]
    assert _walked(bill_num_start="500") == ["HF0500", "HF0501", "SF0900"]


def test_filters_combine():
    assert _walked(chamber="upper", bill_type="bill", bill_num_end="100") == ["SF0003"]


def test_action_since_emits_a_bill_whole_or_not_at_all():
    events = list(
        _scraper().scrape(session="2025-2026", bill_has_action_since="2026-12-01")
    )
    # HF 2 has an old and a new vote: BOTH are emitted (a partial set would make the importer delete the old one)
    assert sorted(e.identifier.rsplit(" ", 1)[0] for e in events) == [
        "HF 2",
        "HF 2",
        "SF 3",
    ]


def test_start_watermark_maps_to_the_day_before_like_the_bills_scraper():
    # start 12-06 -> since 12-05 (the vote day itself is kept)
    assert _walked(start="2026-12-06T04:00:00") == ["HF0002", "SF0003"]
    assert _walked(start="2026-12-07T04:00:00") == []


def test_explicit_action_since_wins_over_start():
    assert _walked(bill_has_action_since="2026-12-01", start="2020-01-01T00:00:00") == [
        "HF0002",
        "SF0003",
    ]


def test_unreadable_start_walks_every_bill_and_warns():
    scraper = _scraper()
    assert len(list(scraper.scrape(session="2025-2026", start="yesterday"))) == sum(
        len(v) for v in DATES.values()
    )
    scraper.warning.assert_called()


def _bills_scraper_walk(**kw):
    """The bill numbers MNBillScraper lists for these arguments on a fake revisor site that holds NUMBERS."""
    scraper = MNBillScraper.__new__(MNBillScraper)
    scraper.testing = False
    scraper.logger = mock.Mock()
    scraper.debug = mock.Mock()
    seen = []

    def get(url):
        body = re.search(r"body=(\w+)", url).group(1)
        lo, hi = map(int, re.search(r"bill=(\d+)-(\d+)", url).groups())
        kind = re.search(r"bill_type=(\w+)", url).group(1)
        letter = {"bill": "F", "resolution": "R", "concurrent": "C"}[kind]
        rows = ""
        for n in NUMBERS:
            if n[0] == body[0] and n[1] == letter and lo <= int(n[2:]) <= hi:
                rows += (
                    f'<tr><td>x</td><td><a href="/bills/bill.php?f={n}">{n}</a></td><td>t</td>'
                    f"<td><a>12/05/2026</a></td></tr>"
                )
        return mock.Mock(
            text=f'<html><body><table class="table"><tbody>{rows}</tbody></table></body></html>'
        )

    scraper.get = get
    scraper.get_bill_topics = mock.Mock()
    scraper.get_bill_info = lambda c, s, url, v: seen.append(
        url.rsplit("=", 1)[-1]
    ) or iter(())
    list(scraper.scrape(session="2025-2026", **kw))
    return sorted(set(seen))


def test_a_narrowed_votes_call_touches_only_bills_the_bills_scraper_lists():
    for kw in (
        {"bill_type": "resolution"},
        {"bill_type": "concurrent"},
        {"bill_type": "bill", "chamber": "upper"},
        {"chamber": "lower"},
        {"bill_num_start": "2", "bill_num_end": "501"},
    ):
        bills = set(_bills_scraper_walk(**kw))
        # the bills scraper walks both chambers' lists and the votes scraper only has House votes: it must
        # never emit a bill the bills scraper does not list
        assert set(_walked(**kw)) <= bills, kw
        # and for these filters the bills scraper's list is exactly the votes scraper's (its fake site holds
        # every NUMBERS entry, and every one has a House vote)
        assert set(_walked(**kw)) == bills, kw
