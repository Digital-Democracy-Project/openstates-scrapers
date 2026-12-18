import json
import unittest
from unittest import mock

from al import bills
from al.bills import ALBillScraper

NO_DATA = {"data": None, "errors": [{"message": "Unexpected error."}]}
NO_DATA_NO_KEY = {"errors": [{"message": "Unexpected error."}]}
GOOD = {"data": {"instruments": {"count": 0, "data": []}}}


def response(body, status=200):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return mock.Mock(
        content=raw, status_code=status, headers={"Content-Type": "application/json"}
    )


def make_scraper(*responses):
    scraper = ALBillScraper.__new__(ALBillScraper)
    scraper.post = mock.Mock(side_effect=list(responses))
    scraper.warning = mock.Mock()
    scraper.info = mock.Mock()
    return scraper


WHAT = "the bill list (type B, offset 50, limit 50)"


class TestGqlNoDataRetry(unittest.TestCase):
    def setUp(self):
        sleep = mock.patch.object(bills.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def waits(self):
        return [c[0][0] for c in self.sleep.call_args_list]

    def test_no_data_once_then_good_reply(self):
        scraper = make_scraper(response(NO_DATA_NO_KEY), response(GOOD))
        self.assertEqual(scraper.gql({}, WHAT), GOOD)
        self.assertEqual(scraper.post.call_count, 2)
        self.assertEqual(self.waits(), [5])
        message = scraper.warning.call_args[0][0]
        self.assertIn("attempt 1 of 3", message)
        self.assertIn("Unexpected error.", message)

    def test_data_none_also_retries(self):
        scraper = make_scraper(response(NO_DATA), response(GOOD))
        self.assertEqual(scraper.gql({}, WHAT), GOOD)
        self.assertEqual(scraper.post.call_count, 2)

    def test_no_data_three_times_raises_the_unchanged_error(self):
        scraper = make_scraper(*[response(NO_DATA_NO_KEY)] * 3)
        with self.assertRaises(RuntimeError) as caught:
            scraper.gql({}, WHAT)
        self.assertEqual(
            str(caught.exception),
            f"ALISON answered {WHAT} with HTTP 200 and a reply with no data "
            "(top-level keys ['errors'])",
        )
        self.assertEqual(scraper.post.call_count, 3)
        self.assertEqual(self.waits(), [5, 10])  # none after the last attempt
        self.assertEqual(scraper.warning.call_count, 3)
        self.assertIn("attempt 3 of 3", scraper.warning.call_args[0][0])

    def test_data_with_partial_errors_is_returned_without_retry(self):
        body = {"data": {"instruments": {"count": 0}}, "errors": [{"message": "x"}]}
        scraper = make_scraper(response(body))
        self.assertEqual(scraper.gql({}, WHAT), body)
        self.assertEqual(scraper.post.call_count, 1)
        self.sleep.assert_not_called()
        scraper.warning.assert_not_called()

    def test_non_json_retry_unchanged(self):
        scraper = make_scraper(response(b"<html>busy</html>"), response(GOOD))
        self.assertEqual(scraper.gql({}, WHAT), GOOD)
        self.assertEqual(scraper.post.call_count, 2)
        self.assertEqual(self.waits(), [5])
        self.assertIn("not JSON", scraper.warning.call_args[0][0])

    def test_warning_holds_no_request_body_or_header_values(self):
        scraper = make_scraper(response(NO_DATA), response(GOOD))
        scraper.gql_headers = {"Cookie": "SECRET-COOKIE", "Authorization": "TOK"}
        scraper.gql({"query": "SECRET-QUERY", "variables": {"k": "SECRET-VAR"}}, WHAT)
        message = scraper.warning.call_args[0][0]
        for secret in ("SECRET-COOKIE", "TOK", "SECRET-QUERY", "SECRET-VAR"):
            self.assertNotIn(secret, message)


class TestScrapeBillTypeReplay(unittest.TestCase):
    """The 12-18 shape: page 1 fine, page 2 (type B, offset 50) no data once."""

    def setUp(self):
        sleep = mock.patch.object(bills.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def row(self, n):
        return {
            "body": "House",
            "shortTitle": f"T{n}",
            "subject": "s",
            "instrumentNbr": f"HB{n}",
            "instrumentType": "B",
            "sponsor": None,
            "companionInstrumentNbr": None,
            "id": n,
        }

    def run_replay(self, page2_replies):
        page1 = {"data": {"instruments": {"count": 60, "data": [self.row(1)]}}}
        page2 = {"data": {"instruments": {"count": 50, "data": [self.row(2)]}}}
        replies = [response(page1)] + [response(r) for r in page2_replies(page2)]
        scraper = make_scraper(*replies)
        scraper.bill_ids = set()
        seen = []
        scraper.scrape_rest = lambda bill, row: seen.append(row["instrumentNbr"]) or []
        scraper.scrape_versions = lambda *a: None
        scraper.session_type = "Regular Session 2027"
        scraper.sponsorless = 0
        scraper.count = 0
        return scraper, seen

    def drive(self, scraper):
        # the scraper pages itself: offset 0, then 50 (count 60 > 0), then stops (count 50)
        return list(scraper.scrape_bill_type("2027rs", "B", 0, 50))

    def test_scrape_continues_past_one_bad_page(self):
        scraper, seen = self.run_replay(lambda p2: [NO_DATA_NO_KEY, p2])
        self.drive(scraper)
        self.assertEqual(seen, ["HB1", "HB2"])
        self.assertEqual(scraper.post.call_count, 3)

    def test_three_bad_pages_still_raise(self):
        scraper, seen = self.run_replay(lambda p2: [NO_DATA_NO_KEY] * 3)
        with self.assertRaisesRegex(RuntimeError, "reply with no data"):
            self.drive(scraper)
        self.assertEqual(seen, ["HB1"])


if __name__ == "__main__":
    unittest.main()
