"""OPEN-1545: a GraphQL reply with no `data` logs one diagnostic line and raises a clear error.

Fakes only: no request goes to alaleg.gov. The line holds status, key names and error messages,
never the request body or any header or cookie value."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from al import bills  # noqa: E402
from al.bills import ALBillScraper  # noqa: E402
from al.events import ALEventScraper  # noqa: E402

SECRET = "s3cr3t-sentinel-value"
REQUEST = {"query": "query " + SECRET, "variables": {"token": SECRET}}


def reply(body: dict, status=200):
    return mock.Mock(
        status_code=status,
        content=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Set-Cookie": SECRET},
        request=mock.Mock(headers={"Cookie": SECRET, "Authorization": SECRET}),
    )


def scraper(cls, response):
    s = cls.__new__(cls)
    s.post = mock.Mock(return_value=response)
    s.warning = mock.Mock()
    s.info = mock.Mock()
    return s


ERRORS = [
    {"message": "first problem", "extensions": {"code": "FORBIDDEN"}},
    {"message": "x" * 400},
    {"message": "third"},
    {"message": "fourth must not show"},
]


class TestNoData(unittest.TestCase):
    def raises(self, cls, body, call):
        s = scraper(cls, reply(body, 200))
        # OPEN-523: ALISON's gql() now tries a no-data reply 3 times (one line each) before raising
        with mock.patch.object(bills.time, "sleep"):
            with self.assertRaises(RuntimeError) as caught:
                call(s)
        self.assertEqual(s.warning.call_count, 3)
        return s, caught.exception, s.warning.call_args[0][0]

    def gql(self, s):
        return s.gql(REQUEST, "the bill list")

    def test_errors_only_reply(self):
        s, err, line = self.raises(ALBillScraper, {"errors": ERRORS}, self.gql)
        for part in ("HTTP 200", "'errors'", "first problem", "FORBIDDEN", "third"):
            self.assertIn(part, line)
        self.assertIn("x" * 300, line)
        self.assertNotIn("x" * 301, line)
        self.assertNotIn("fourth", line)
        self.assertIn("the bill list", str(err))
        self.assertNotIn(SECRET, line + str(err))
        self.assertEqual(s.post.call_count, 3)

    def test_reply_with_neither_key(self):
        s, err, line = self.raises(ALBillScraper, {"message": "nope"}, self.gql)
        self.assertIn("'message'", line)
        self.assertIn("HTTP 200", line)
        self.assertNotIn(SECRET, line + str(err))

    def test_null_data_is_no_data(self):
        self.raises(ALBillScraper, {"data": None, "errors": ERRORS}, self.gql)

    def test_events_reply_without_data(self):
        s = scraper(ALEventScraper, reply({"errors": ERRORS}))
        with self.assertRaises(RuntimeError) as caught:
            list(s.scrape(start="2026-12-01"))
        self.assertIn("the meetings list", str(caught.exception))
        self.assertIn("first problem", s.warning.call_args[0][0])

    def test_a_failing_warning_does_not_mask_the_error(self):
        s = scraper(ALBillScraper, reply({"errors": ERRORS}))
        s.warning.side_effect = OSError("log broke")
        with mock.patch.object(bills.time, "sleep"):
            with self.assertRaises(RuntimeError) as caught:
                s.gql(REQUEST, "the bill list")
        self.assertIn("the bill list", str(caught.exception))

    def test_normal_reply_unchanged(self):
        body = {"data": {"instruments": {"count": 1}}}
        s = scraper(ALBillScraper, reply(body))
        self.assertEqual(s.gql(REQUEST, "x"), body)
        s.warning.assert_not_called()

    def test_data_with_partial_errors_unchanged(self):
        body = {"data": {"instruments": {"count": 1}}, "errors": ERRORS}
        s = scraper(ALBillScraper, reply(body))
        self.assertEqual(s.gql(REQUEST, "x"), body)
        s.warning.assert_not_called()


if __name__ == "__main__":
    unittest.main()
