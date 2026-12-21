"""OPEN-1780: a lost "Shall the bill pass?" roll call is stored as a failed passage vote, and a scrape counts the
journal lines it skips (the journal text below is synthetic, in the layout of the House and Senate journals)."""
import unittest
from unittest import mock

from ..votes import IAVoteScraper

HOUSE_LOST = b"""
On the question "Shall the bill pass?" (H.F. 100)
The ayes were 40:
Alpha          Bravo          Charlie
The nays were 58:
Delta          Echo           Foxtrot
Absent or not voting, 2:
Golf           Hotel
The bill lost.
"""

SENATE_LOST = b"""
On the question "Shall the bill pass?" S.F. 200, the vote was:
Yeas, 20:
Alpha          Bravo
Nays, 30:
Delta          Echo
Absent, 0:
Bill failed to pass.
"""

SKIPPED = b"""
On the question "Shall the bill pass?" the vote was:
On the question "Is the committee excused?" the vote was:
"""


def scrape_text(text, chamber="lower"):
    scraper = IAVoteScraper.__new__(IAVoteScraper)
    scraper.skipped_votes = __import__("collections").Counter()
    scraper.urlretrieve = lambda url: ("x.pdf", None)
    scraper.warning = lambda *a, **k: None
    scraper.logger = mock.Mock()
    with mock.patch("scrapers.ia.votes.convert_pdf", return_value=text):
        votes = list(
            scraper.scrape_journal("http://x/j.pdf", chamber, "2025", mock.sentinel.d)
        )
    return scraper, votes


class TestLostBill(unittest.TestCase):
    def test_house_lost_bill_is_failed_passage(self):
        _, votes = scrape_text(HOUSE_LOST)
        self.assertEqual(len(votes), 1)
        vote = votes[0]
        self.assertEqual(vote.result, "fail")
        self.assertIn("HF 100", str(vote.bill))
        self.assertEqual(vote.motion_classification, ["passage"])
        counts = {c["option"]: c["value"] for c in vote.counts}
        self.assertEqual(counts["yes"], 40)
        self.assertEqual(counts["no"], 58)
        self.assertEqual(counts["absent"], 2)

    def test_senate_lost_bill_is_failed_passage(self):
        _, votes = scrape_text(SENATE_LOST, "upper")
        self.assertEqual(len(votes), 1)
        self.assertEqual(votes[0].result, "fail")
        self.assertIn("SF 200", str(votes[0].bill))
        self.assertEqual(votes[0].motion_classification, ["passage"])
        counts = {c["option"]: c["value"] for c in votes[0].counts}
        self.assertEqual((counts["yes"], counts["no"]), (20, 30))


class TestSkippedLines(unittest.TestCase):
    def test_skipped_lines_are_counted_by_reason(self):
        scraper, votes = scrape_text(SKIPPED)
        self.assertEqual(votes, [])
        self.assertEqual(
            dict(scraper.skipped_votes),
            {"no bill named": 1, "question without shall": 1},
        )

    def test_a_stored_vote_is_not_counted_as_skipped(self):
        scraper, votes = scrape_text(HOUSE_LOST)
        self.assertEqual(len(votes), 1)
        self.assertEqual(dict(scraper.skipped_votes), {})


class TestRunLine(unittest.TestCase):
    def test_run_logs_skips_and_votes_stored(self):
        scraper = IAVoteScraper.__new__(IAVoteScraper)
        scraper.jurisdiction = mock.Mock(legislative_sessions=[])
        scraper.info = mock.Mock()

        def chamber_journals(chamber, session):
            scraper.skipped_votes["no bill named"] += 1
            scraper.skipped_votes["journal in no session"] += 1
            return iter([["vote-a", "vote-b"]])

        scraper.scrape_chamber = chamber_journals
        with mock.patch("scrapers.ia.votes.of_general_assembly"), mock.patch(
            "scrapers.ia.votes.ordinal"
        ), mock.patch("scrapers.ia.votes.link_to_general_assembly", lambda e, a: e):
            events = list(scraper.scrape(session="2025"))
        self.assertEqual(len(events), 4)  # two chambers, two votes each
        scraper.info.assert_called_once_with(
            "IA votes skipped: %s votes stored=%d"
            % ({"no bill named": 2, "journal in no session": 2}, 4)
        )


class TestJournalInNoSession(unittest.TestCase):
    def test_journal_that_maps_to_no_session_is_counted(self):
        scraper = IAVoteScraper.__new__(IAVoteScraper)
        scraper.skipped_votes = __import__("collections").Counter()
        scraper.jurisdiction = mock.Mock(legislative_sessions=[])
        scraper.get = lambda url, params=None: mock.Mock(
            content=b'<a href="/journals/20250115_HJNL.pdf">j</a>'
        )
        scraper.scrape_journal = mock.Mock()
        with mock.patch("scrapers.ia.votes.ordinal"), mock.patch(
            "scrapers.ia.votes.is_regular", return_value=True
        ), mock.patch("scrapers.ia.votes.session_for_journal", return_value=None):
            list(scraper.scrape_chamber("lower", "2025"))
        scraper.scrape_journal.assert_not_called()
        self.assertEqual(dict(scraper.skipped_votes), {"journal in no session": 2})
