import unittest
from unittest import mock

from al import bills, events
from al.bills import ALBillScraper
from al.events import ALEventScraper

# OPEN-1479: ALISON's old host 308-redirects to alaleg.gov; every GraphQL request must go there
# once, with an Origin and Referer that match it. Stored source links are not requests.
URL = "https://alaleg.gov/graphql"
ORIGIN = "https://alaleg.gov"
REFERER = "https://alaleg.gov/"
# OPEN-1541: without this header the site answers the POST with an empty 403
REQUESTED_WITH = "XMLHttpRequest"


class StopAfterPost(Exception):
    pass


def make_scraper(cls, post):
    scraper = cls.__new__(cls)
    scraper.post = post
    scraper.warning = mock.Mock()
    scraper.info = mock.Mock()
    return scraper


def recording_post(body=b"not json"):
    return mock.Mock(
        return_value=mock.Mock(
            content=body, status_code=200, headers={"Content-Type": "text/html"}
        )
    )


class TestGqlHost(unittest.TestCase):
    def setUp(self):
        sleep = mock.patch.object(bills.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def assert_every_call_matches(self, post):
        self.assertGreaterEqual(post.call_count, 1)
        for call in post.call_args_list:
            self.assertEqual(call[0][0], URL)
            headers = call[1]["headers"]
            self.assertEqual(headers["Origin"], ORIGIN)
            self.assertEqual(headers["Referer"], REFERER)
            self.assertEqual(headers["X-Requested-With"], REQUESTED_WITH)

    def test_bill_list_request(self):
        post = recording_post()
        scraper = make_scraper(ALBillScraper, post)
        scraper.session_identifier = "2026rs"
        with self.assertRaises(ValueError):
            list(scraper.scrape_bill_type("2026rs", "B", 0, 50))
        self.assert_every_call_matches(post)

    def test_bill_detail_request(self):
        post = recording_post()
        scraper = make_scraper(ALBillScraper, post)
        bill = mock.Mock(identifier="HB1")
        with self.assertRaises(ValueError):
            scraper.scrape_rest(
                bill, {"instrumentNbr": "HB1", "sessionAbbreviation": "2026rs"}
            )
        self.assert_every_call_matches(post)

    def test_roll_call_request(self):
        post = recording_post()
        scraper = make_scraper(ALBillScraper, post)
        scraper.vote_keys = set()
        bill = mock.Mock(identifier="HB1")
        row = {"body": "House", "rollCallNbr": "7", "sessionAbbreviation": "2026rs"}
        with self.assertRaises(ValueError):
            list(scraper.scrape_vote(bill, row) or [])
        self.assert_every_call_matches(post)

    def test_events_request(self):
        post = mock.Mock(side_effect=StopAfterPost)
        scraper = make_scraper(ALEventScraper, post)
        with self.assertRaises(StopAfterPost):
            list(scraper.scrape(start="2026-12-01"))
        self.assert_every_call_matches(post)

    def test_no_request_url_or_header_names_the_old_host(self):
        self.assertNotIn("alison", ALBillScraper.gql_url)
        self.assertNotIn("alison", " ".join(ALBillScraper.gql_headers.values()))

    def test_bill_headers_carry_requested_with(self):
        self.assertEqual(ALBillScraper.gql_headers["X-Requested-With"], REQUESTED_WITH)
