"""OPEN-1174: Arkansas's scrape() yields the votes it reads from each bill page.

scrape_bill used to drain scrape_bill_page and drop the VoteEvents, so no Arkansas vote was ever stored.
The pages below are small hand-written HTML fragments with the structure the scraper's xpaths read (a
bill page with a vote link row; a vote page with counts and four name lists). They are NOT saved copies
of arkleg.state.ar.us pages: no live read was made.
"""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import ar  # noqa: E402
from ar.bills import ARBillScraper  # noqa: E402
from openstates.scrape import Bill, VoteEvent  # noqa: E402

LIST_TXT = "H|B|1004|A bill about votes|x|x|x|x|x|2027R\n"
ACTIONS_TXT = ""

VOTE_URL = "https://www.arkleg.state.ar.us/Bills/Votes?id=1&chamber=House"

BILL_PAGE_WITH_VOTE = f"""<html><body><div id="tableDataWrapper"><div>
<div>row</div><div>01/12/2027 10:00:00 AM</div><div>Do Pass</div>
<div><a href="{VOTE_URL}">vote</a></div></div></div></body></html>"""

BILL_PAGE_NO_VOTE = "<html><body><div id='tableDataWrapper'></div></body></html>"


def vote_page(extra=""):
    def names(*n):
        return "".join(
            f'<a href="/Legislators/Detail?member={x.replace(" ", "+")}&x=1">x</a>'
            for x in n
        )

    return f"""<html><body><div id="bodyContent"><div><div>
<div><b>Yeas: 2</b><b>Nays: 1</b><b>Non Voting: 0</b><b>Present: 0</b></div>
<div class="voteList">{names("Ann Lee", "Bo Chan")}</div>
<div class="voteList">{names("Cy Doe")}</div>
<div class="voteList"></div><div class="voteList"></div>
{extra}</div></div></div></body></html>"""


def run(bill_page, vote_html):
    scraper = ARBillScraper(ar.Arkansas(), "/tmp/")
    scraper.bills = {}
    pages = {"LegislativeMeasures.txt": LIST_TXT, "ChamberActions.txt": ACTIONS_TXT}
    scraper.get_utf_16_ftp_content = lambda name: pages[name]

    def fake_get(url, **kwargs):
        text = vote_html if "/Bills/Votes" in url else bill_page
        return mock.Mock(text=text)

    scraper.get = fake_get
    with mock.patch.object(ARBillScraper, "scrape_chamber", return_value="lower"):
        return list(scraper.scrape(session="2027"))


def test_vote_on_bill_page_is_yielded_with_counts_equal_to_names():
    out = run(BILL_PAGE_WITH_VOTE, vote_page())
    bills = [o for o in out if isinstance(o, Bill)]
    votes = [o for o in out if isinstance(o, VoteEvent)]
    assert [b.identifier for b in bills] == ["HB 1004"]
    assert len(votes) == 1
    v = votes[0]
    assert {c["option"]: c["value"] for c in v.counts if c["value"]} == {
        "yes": 2,
        "no": 1,
    }
    assert sorted((r["option"], r["voter_name"]) for r in v.votes) == [
        ("no", "Cy Doe"),
        ("yes", "Ann Lee"),
        ("yes", "Bo Chan"),
    ]
    assert v.motion_text == "Do Pass"


def test_bill_page_without_vote_link_yields_only_the_bill():
    out = run(BILL_PAGE_NO_VOTE, vote_page())
    assert [type(o) for o in out] == [Bill]


def test_vote_page_not_yet_official_yields_no_vote_and_no_error():
    out = run(BILL_PAGE_WITH_VOTE, "<html>The vote is not yet official</html>")
    assert [type(o) for o in out] == [Bill]
