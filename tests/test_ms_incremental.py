"""OPEN-1187: a Mississippi run given start= reads only the measures the all-measures file shows new or changed.

fixtures/ms_open1187/allmsrs_cut.xml is three real rows (HB 1, HB 2, SB 2001) of the file read 2026-12-01 with its real
header; each measure's history page is the real one saved for OPEN-807 (fixtures/ms_open807). The server's answer to a
conditional request (304 to If-None-Match with the file's ETag) was measured the same day. A changed or new row is made by
editing that text.
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ms import catchup  # noqa: E402
from ms.bills import MSBillScraper  # noqa: E402
from openstates import settings  # noqa: E402
from openstates.exceptions import EmptyScrape  # noqa: E402
from openstates.scrape import Bill  # noqa: E402
import scrapelib  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
LIST = open(os.path.join(FIX, "ms_open1187", "allmsrs_cut.xml"), "rb").read()
HB1001_ROW = b"""<MSRGROUP><MEASURE>HB 1001</MEASURE><MEASURELINK>../../../documents/2026/pdf/HB/1001-1099/HB1001IN.pdf</MEASURELINK>
<SHORTTITLE>x</SHORTTITLE><AUTHOR>A</AUTHOR><ACTION>01/12 Referred To Ways and Means</ACTION><ACTIONLINK>../history/HB/HB1001.xml</ACTIONLINK></MSRGROUP>"""


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path))
    return tmp_path


class Resp:
    def __init__(self, content, status=200, etag=None):
        self.content = content
        self.status_code = status
        self.headers = {"ETag": etag} if etag else {}


def scraper(lst=LIST, etag='"v1"', broken=()):
    """A scraper over a fake site: `lst` is the list, `etag` its ETag; returns it with the log of what it was asked."""
    s = MSBillScraper.__new__(MSBillScraper)
    s.asked = []
    s.infos = []
    s.info = s.infos.append
    s.warning = lambda *a, **k: None

    def get(url, headers=None, verify=False):
        s.asked.append((url, dict(headers or {})))
        if "all_measures" in url:
            if headers and headers.get("If-None-Match") == etag:
                return Resp(b"", 304)
            return Resp(lst, 200, etag)
        name = url.rsplit("/", 1)[-1][:-4]  # HB0001
        if name in broken:
            response = types.SimpleNamespace(
                status_code=500, url=url, text="", content=b"", headers={}, request=None
            )
            raise scrapelib.HTTPError(response)
        return Resp(
            open(
                os.path.join(FIX, "ms_open807", name + "_2026_history.xml"), "rb"
            ).read()
        )

    s.get = get
    s.scrape_votes = lambda *a, **k: iter(())
    return s


def run(s, **kw):
    kw.setdefault("session", "2026")
    return sorted(o.identifier for o in s.scrape(**kw) if isinstance(o, Bill))


def history_reads(s):
    return sorted(u.rsplit("/", 1)[-1][:-4] for u, _ in s.asked if "/history/" in u)


def snapshot():
    return catchup.load("2026")


def test_a_run_without_start_reads_every_measure_and_saves_the_snapshot():
    s = scraper()
    assert run(s) == ["HB1", "HB2", "SB2001"]
    assert history_reads(s) == ["HB0001", "HB0002", "SB2001"]
    snap = snapshot()
    assert snap["etag"] == '"v1"' and snap["complete"] is True
    assert snap["measures"]["HB2"] == [
        "03/03 (S) Died In Committee",
        "../../../documents/2026/pdf/HB/0001-0099/HB0002PS.pdf",
    ]


def test_an_unchanged_file_is_one_conditional_request_and_an_empty_scrape():
    run(scraper())

    s = scraper()
    with pytest.raises(EmptyScrape):
        run(s, start="2026-12-01T00:00:00")

    assert history_reads(s) == []
    assert s.asked == [
        (s.asked[0][0], {"If-None-Match": '"v1"'})
    ], "one request, carrying the stored ETag"


def test_only_the_measure_whose_last_action_changed_is_read():
    run(scraper())
    changed = LIST.replace(b"03/03 (S) Died In Committee", b"03/09 (S) Reconsidered")

    s = scraper(changed, etag='"v2"')
    assert run(s, start="2026-12-01T00:00:00") == ["HB2"]

    assert history_reads(s) == ["HB0002"]
    assert snapshot()["etag"] == '"v2"'
    assert snapshot()["measures"]["HB2"][0] == "03/09 (S) Reconsidered"


def test_a_new_document_link_alone_is_a_change():
    run(scraper())
    changed = LIST.replace(b"SB2001PS.pdf", b"SB2001EN.pdf")

    s = scraper(changed, etag='"v2"')
    assert run(s, start="2026-12-01T00:00:00") == ["SB2001"]


def test_a_new_measure_is_read():
    run(scraper())
    grown = LIST.replace(b"</LASTACTION>", HB1001_ROW + b"</LASTACTION>")

    s = scraper(grown, etag='"v2"')
    assert run(s, start="2026-12-01T00:00:00") == ["HB1001"]
    assert "HB1001" in snapshot()["measures"]


def test_a_changed_file_with_no_changed_measure_is_quiet_and_keeps_the_new_etag():
    run(scraper())

    s = scraper(LIST, etag='"v2"')
    with pytest.raises(EmptyScrape):
        run(s, start="2026-12-01T00:00:00")

    assert history_reads(s) == []
    assert snapshot()["etag"] == '"v2"'


def test_a_measure_whose_page_failed_is_left_out_and_read_again_even_if_the_file_is_unchanged():
    s = scraper(broken={"HB0002"})
    assert run(s) == ["HB1", "SB2001"]
    snap = snapshot()
    assert "HB2" not in snap["measures"] and snap["complete"] is False

    s = scraper()
    assert run(s, start="2026-12-01T00:00:00") == ["HB2"]
    # the stored ETag is not sent while a measure is unread: the file would answer 304
    assert not any("If-None-Match" in h for _, h in s.asked)
    assert snapshot()["complete"] is True


def test_start_without_a_snapshot_is_a_full_walk():
    s = scraper()
    assert run(s, start="2026-12-01T00:00:00") == ["HB1", "HB2", "SB2001"]
    assert snapshot() is not None  # and it saved one


@pytest.mark.parametrize("junk", ["", "{", "[]", '{"measures": {}}', '{"etag": "x"}'])
def test_a_damaged_or_empty_snapshot_is_a_full_walk(cache, junk):
    run(scraper())
    (path,) = [p for p in cache.iterdir() if p.name.startswith("ms_catchup_")]
    path.write_text(junk)

    s = scraper()
    assert run(s, start="2026-12-01T00:00:00") == ["HB1", "HB2", "SB2001"]


def test_one_chamber_reads_that_chamber_whole_and_neither_reads_nor_writes_the_snapshot(
    cache,
):
    s = scraper()
    assert run(s, chamber="upper", start="2026-12-01T00:00:00") == ["SB2001"]
    assert snapshot() is None

    run(scraper())
    before = snapshot()
    s = scraper(LIST.replace(b"03/03 (S)", b"03/04 (S)"), etag='"v9"')
    assert run(s, chamber="upper", start="2026-12-01T00:00:00") == ["SB2001"]
    assert snapshot() == before


def test_snapshots_are_per_session(cache):
    run(scraper())
    assert catchup.load("2026") is not None
    assert catchup.load("2027") is None


def test_a_run_without_start_is_a_full_walk_even_with_a_snapshot():
    # a manual or forced-full run (collector full=true sends no start=) must read everything
    run(scraper())

    s = scraper()
    assert run(s) == ["HB1", "HB2", "SB2001"]
    assert history_reads(s) == ["HB0001", "HB0002", "SB2001"]
    assert not any("If-None-Match" in h for _, h in s.asked)
