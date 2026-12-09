"""OPEN-1458: the NY Senate API key is a "key=" query parameter, and scrapelib / urllib3 / requests
print URLs. These tests run the REAL openstates Scraper (scrapelib underneath) against a LOCAL
HTTP server on 127.0.0.1 with a DUMMY key, and check that the key is in no log record (root,
scrapelib, urllib3 and the scraper's own logger, at DEBUG) and in no error text, repr or traceback.
No request is made to nysenate.gov and the real NEW_YORK_API_KEY is never read.
"""
import http.server
import logging
import os
import sys
import threading
import traceback

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from ny import apiclient  # noqa: E402
from ny.bills import NYBillScraper  # noqa: E402

KEY = "DUMMYKEY123"


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.paths.append(self.path)
        status, headers, body = self.server.script.pop(0)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.paths, srv.script = [], []
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records, self.texts = [], []

    def emit(self, record):
        self.records.append(record)
        self.texts.append(
            self.format(record)
        )  # what a real handler writes, traceback too


def _state(lg):
    return lg.level, lg.disabled, lg.propagate


@pytest.fixture
def logs():
    cap = Capture()
    names = ["", "scrapelib", "urllib3", "openstates"]
    # other tests may have switched logging off or stopped propagation: undo it for these
    saved = [(n,) + _state(logging.getLogger(n)) for n in names]
    saved_disable = logging.root.manager.disable
    logging.disable(logging.NOTSET)
    for n in names:
        lg = logging.getLogger(n)
        lg.setLevel(logging.DEBUG)
        lg.disabled, lg.propagate = False, True
    logging.getLogger().addHandler(cap)
    yield cap
    logging.getLogger().removeHandler(cap)
    logging.disable(saved_disable)
    for n, level, disabled, propagate in saved:
        lg = logging.getLogger(n)
        lg.setLevel(level)
        lg.disabled, lg.propagate = disabled, propagate
    apiclient.remove_log_redaction()


@pytest.fixture
def client(server, monkeypatch, tmp_path):
    monkeypatch.setenv("NEW_YORK_API_KEY", KEY)
    slept = []
    monkeypatch.setattr(apiclient.time, "sleep", slept.append)
    scraper = NYBillScraper(None, str(tmp_path))  # the real openstates Scraper, as run
    scraper.requests_per_minute = 0
    client = apiclient.OpenLegislationAPIClient(scraper)
    client.root = "http://127.0.0.1:%d/api/3/" % server.server_port
    client.slept = slept
    return client


OK = (200, {"Content-Type": "application/json"}, b'{"result": {"items": []}}')


def _call(client):
    return client.get("bills", session_year=2025, limit=1, offset=1)


def _assert_no_key(logs, exc=None):
    assert logs.records, "nothing was logged: the capture is not working"
    for record in logs.records:
        assert KEY not in record.getMessage()
        assert KEY not in repr(record.args) and KEY not in str(record.exc_text)
    assert not [t for t in logs.texts if KEY in t]
    while exc is not None:  # the whole chain
        assert KEY not in str(exc) and KEY not in repr(exc)
        assert KEY not in "".join(traceback.format_exception(exc))
        exc = exc.__cause__ or exc.__context__


def test_200_sends_the_key_and_logs_none(client, server, logs):
    server.script[:] = [OK]
    assert _call(client) == {"result": {"items": []}}
    assert KEY in server.paths[0]  # the API did get its key
    _assert_no_key(logs)


def test_urllib3_and_scrapelib_lines_were_logged_and_scrubbed(client, server, logs):
    server.script[:] = [OK]
    _call(client)
    assert any(r.name.startswith("urllib3") for r in logs.records)
    assert any(r.name == "scrapelib" for r in logs.records)
    assert any("<key>" in t for t in logs.texts)
    _assert_no_key(logs)


def test_400_says_what_was_rejected_without_the_key(client, server, logs):
    server.script[:] = [(400, {}, b"Unsupported parameter: full=true")]
    with pytest.raises(apiclient.BadAPIResponse) as e:
        _call(client)
    assert "400" in str(e.value) and "full=true" in str(e.value)
    assert len(server.paths) == 1  # scrapelib's own retries are off: no hammering
    _assert_no_key(logs, e.value)


def test_429_waits_retry_after_then_succeeds(client, server, logs):
    server.script[:] = [(429, {"Retry-After": "7"}, b"slow down"), OK]
    assert _call(client) == {"result": {"items": []}}
    assert 7 in client.slept and len(server.paths) == 2
    _assert_no_key(logs)


def test_429_retry_after_is_capped(client, server, logs):
    server.script[:] = [(429, {"Retry-After": "99999"}, b""), OK]
    _call(client)
    assert max(client.slept) == apiclient.MAX_RETRY_AFTER


def test_a_429_that_never_ends_gives_up_scrubbed(client, server, logs):
    n = apiclient.MAX_429_RETRIES + 1
    server.script[:] = [(429, {"Retry-After": "1"}, b"no")] * n
    with pytest.raises(apiclient.BadAPIResponse) as e:
        _call(client)
    assert len(server.paths) == n
    _assert_no_key(logs, e.value)


def test_5xx_is_retried_then_succeeds(client, server, logs):
    server.script[:] = [(503, {}, b"down"), (500, {}, b"down"), OK]
    assert _call(client) == {"result": {"items": []}}
    waits = [s for s in client.slept if s >= 1]  # not the 0.11 s pacing
    assert waits == [apiclient.TRANSIENT_WAIT, apiclient.TRANSIENT_WAIT * 2]
    _assert_no_key(logs)


def test_a_5xx_that_never_ends_raises_scrubbed(client, server, logs):
    server.script[:] = [(503, {}, b"down")] * (apiclient.MAX_TRANSIENT_RETRIES + 1)
    with pytest.raises(apiclient.BadAPIResponse) as e:
        _call(client)
    assert "503" in str(e.value)
    _assert_no_key(logs, e.value)


def test_a_dropped_connection_raises_scrubbed(client, server, logs):
    server.shutdown()
    server.server_close()  # nothing listens now: requests' error text names the URL
    with pytest.raises(apiclient.BadAPIResponse) as e:
        _call(client)
    assert e.value.__cause__ is None and e.value.__suppress_context__
    _assert_no_key(logs, e.value)


def test_a_key_in_a_logged_exception_is_scrubbed_too(client, logs):
    try:
        raise ValueError("while retrieving http://x/api?limit=1&key=%s" % KEY)
    except ValueError:
        logging.getLogger("scrapelib").exception("failed %s", "?key=" + KEY)
    _assert_no_key(logs)
    assert any("key=<key>" in t for t in logs.texts)
    # the traceback is still written, scrubbed
    assert any("ValueError: while retrieving" in t for t in logs.texts)


def test_a_malformed_log_call_still_loses_the_key(client, logs):
    logging.getLogger("scrapelib").info("x ?key=" + KEY + " %s %s", "only one")
    assert logs.records and KEY not in logs.records[-1].getMessage()


def test_it_wraps_another_record_factory_and_restores_it(client, logs):
    apiclient.remove_log_redaction()
    previous = logging.getLogRecordFactory()
    marked = []

    def other(*a, **k):
        marked.append(1)
        return previous(*a, **k)

    logging.setLogRecordFactory(other)
    try:
        apiclient.install_log_redaction()
        apiclient.install_log_redaction()
        logging.getLogger("t").info("?key=%s", KEY)
        assert marked and logs.records[-1].getMessage() == "?key=<key>"
        apiclient.remove_log_redaction()
        assert logging.getLogRecordFactory() is other
    finally:
        logging.setLogRecordFactory(previous)


def test_a_nan_retry_after_falls_back_to_the_default(client, server, logs):
    server.script[:] = [(429, {"Retry-After": "nan"}, b""), OK]
    _call(client)
    assert apiclient.DEFAULT_RETRY_AFTER in client.slept


def test_redaction_installs_once_and_comes_off(client, logs):
    apiclient.install_log_redaction()
    apiclient.install_log_redaction()
    logging.getLogger("t").info("a ?key=%s", KEY)
    assert logs.records[-1].getMessage() == "a ?key=<key>"
    apiclient.remove_log_redaction()
    logging.getLogger("t").info("a ?key=%s", KEY)
    assert KEY in logs.records[-1].getMessage()


def test_the_session_listing_turns_redaction_on_before_any_client_exists(
    monkeypatch, logs
):
    import ny

    monkeypatch.setenv("NEW_YORK_API_KEY", KEY)

    def fake_get(url, *a, **k):
        logging.getLogger("urllib3.connectionpool").debug('"GET %s HTTP/1.1" 400', url)
        raise ny.requests.ConnectionError("failed: " + url)

    monkeypatch.setattr(ny.requests, "get", fake_get)
    try:
        ny.NewYork().get_session_list()
    except Exception as exc:  # the listing's own handling is tested elsewhere
        _assert_no_key(logs, exc)
    _assert_no_key(logs)
