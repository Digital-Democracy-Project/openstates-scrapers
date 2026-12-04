import unittest
from unittest import mock

from al import bills
from al.bills import ALBillScraper


def response(content: bytes, status=200, content_type="text/html"):
    return mock.Mock(
        content=content, status_code=status, headers={"Content-Type": content_type}
    )


def make_scraper(*responses):
    scraper = ALBillScraper.__new__(ALBillScraper)
    scraper.post = mock.Mock(side_effect=list(responses))
    scraper.warning = mock.Mock()
    return scraper


class TestGqlNonJson(unittest.TestCase):
    def setUp(self):
        sleep = mock.patch.object(bills.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def test_json_body_is_returned_without_retry(self):
        scraper = make_scraper(response(b'{"data": {"instruments": {"count": 0}}}'))
        out = scraper.gql({"q": 1}, "the bill list")
        self.assertEqual(out, {"data": {"instruments": {"count": 0}}})
        self.assertEqual(scraper.post.call_count, 1)
        scraper.warning.assert_not_called()

    def test_html_then_json_retries_and_logs_the_body(self):
        scraper = make_scraper(
            response(b"<html>Service busy</html>", status=200),
            response(b'{"data": 1}', content_type="application/json"),
        )
        self.assertEqual(scraper.gql({}, "the bill list"), {"data": 1})
        self.assertEqual(scraper.post.call_count, 2)
        message = scraper.warning.call_args[0][0]
        for part in ("the bill list", "HTTP 200", "text/html", "Service busy"):
            self.assertIn(part, message)
        self.sleep.assert_called_once()

    def test_always_html_fails_after_three_attempts_naming_the_request(self):
        scraper = make_scraper(*[response(b"<html>blocked</html>")] * 3)
        with self.assertRaises(ValueError):
            scraper.gql({}, "the bill list (type B, offset 0, limit 50)")
        self.assertEqual(scraper.post.call_count, 3)
        self.assertEqual(scraper.warning.call_count, 3)
        self.assertIn("type B, offset 0", scraper.warning.call_args[0][0])
        # waits between attempts only (5 s, then 10 s), not after the last
        self.assertEqual([c[0][0] for c in self.sleep.call_args_list], [5, 10])

    def test_empty_body_is_handled_and_body_is_cut_to_500_bytes(self):
        scraper = make_scraper(*[response(b"")] * 2, response(b"x" * 900))
        with self.assertRaises(ValueError):
            scraper.gql({}, "r")
        self.assertNotIn("x" * 501, scraper.warning.call_args[0][0])
        self.assertIn("x" * 500, scraper.warning.call_args[0][0])
