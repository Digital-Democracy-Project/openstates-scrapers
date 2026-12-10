"""OPEN-1538: a refused GraphQL POST logs one diagnostic line and re-raises the same error.

Fakes only: no request goes to alaleg.gov. The line holds names and a body kind, never body text
or a header value other than the User-Agent."""
import os
import sys
import unittest
from unittest import mock

import scrapelib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from al import bills  # noqa: E402
from al.bills import ALBillScraper  # noqa: E402
from al.events import ALEventScraper  # noqa: E402

UA = "fake-agent/1.0"
SECRET = "s3cr3t-cookie-value"
BODY_TEXT = "Sorry-this-text-must-not-be-logged"


def refusal(body: bytes, content_type: str, status=403):
    request = mock.Mock(
        headers={
            "User-Agent": UA,
            "Cookie": SECRET,
            "Authorization": SECRET + "-auth",
            "Content-Type": "application/json",
        }
    )
    response = mock.Mock(
        status_code=status,
        reason="Forbidden",
        url="https://alaleg.gov/graphql",
        content=body,
        text=body.decode(),
        headers={
            "Content-Type": content_type,
            "Set-Cookie": SECRET,
            "Server": "edge",
            "X-Token": SECRET + "-tok",
        },
        request=request,
    )
    return scrapelib.HTTPError(response)


def scraper(cls, error):
    s = cls.__new__(cls)
    s.post = mock.Mock(side_effect=error)
    s.warning = mock.Mock()
    s.info = mock.Mock()
    return s


class TestRefusalLog(unittest.TestCase):
    def setUp(self):
        sleep = mock.patch.object(bills.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def run_gql(self, error):
        s = scraper(ALBillScraper, error)
        with self.assertRaises(scrapelib.HTTPError) as caught:
            s.gql({}, "the bill list")
        self.assertIs(caught.exception, error)
        self.assertEqual(s.post.call_count, 1)
        s.warning.assert_called_once()
        return s.warning.call_args[0][0]

    def check_common(self, line, kind):
        for part in (
            "HTTP 403",
            "Content-Type",
            "Set-Cookie",
            "Server",
            "Cookie",
            UA,
            kind,
        ):
            self.assertIn(part, line)
        self.assertNotIn(SECRET, line)
        self.assertNotIn("\n", line)
        self.assertNotIn(BODY_TEXT, line)
        self.assertNotIn("edge", line)

    def test_html_challenge_page(self):
        body = f"<html><title>Just a moment...</title>{BODY_TEXT}</html>".encode()
        line = self.run_gql(refusal(body, "text/html"))
        self.check_common(line, "html+challenge")

    def test_plain_html_page(self):
        line = self.run_gql(refusal(f"<html>{BODY_TEXT}</html>".encode(), "text/html"))
        self.check_common(line, "body html,")

    def test_json_body(self):
        line = self.run_gql(
            refusal(f'{{"error": "{BODY_TEXT}"}}'.encode(), "application/json")
        )
        self.check_common(line, "body json")

    def test_empty_body(self):
        line = self.run_gql(refusal(b"", "text/plain"))
        self.check_common(line, "body empty")

    def test_other_body(self):
        line = self.run_gql(refusal(BODY_TEXT.encode(), "text/plain"))
        self.check_common(line, "body other")

    def test_server_error_range_is_500_to_599(self):
        for status, logged in ((503, True), (599, True), (600, False)):
            s = scraper(ALBillScraper, refusal(b"", "text/plain", status=status))
            with self.assertRaises(scrapelib.HTTPError):
                s.gql({}, "x")
            self.assertEqual(s.warning.called, logged, status)

    def test_a_broken_response_does_not_replace_the_error(self):
        error = refusal(b"", "text/plain")
        error.response.headers = None
        s = scraper(ALBillScraper, error)
        with self.assertRaises(scrapelib.HTTPError) as caught:
            s.gql({}, "x")
        self.assertIs(caught.exception, error)

    def test_not_found_is_not_logged(self):
        s = scraper(ALBillScraper, refusal(b"", "text/plain", status=404))
        with self.assertRaises(scrapelib.HTTPError):
            s.gql({}, "x")
        s.warning.assert_not_called()

    def test_events_post_logs_and_reraises(self):
        error = refusal(b"<html>captcha</html>", "text/html")
        s = scraper(ALEventScraper, error)
        with self.assertRaises(scrapelib.HTTPError) as caught:
            list(s.scrape(start="2026-12-01"))
        self.assertIs(caught.exception, error)
        s.warning.assert_called_once()
        self.check_common(s.warning.call_args[0][0], "html+challenge")
