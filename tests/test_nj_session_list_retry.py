"""OPEN-1799: New Jersey reads its session list (the run's first request) through a retry.

On 2026-12-21 (13:01 UTC) the site answered with an empty body and the run died in 19 s on a
JSONDecodeError; at 14:10 UTC the same address answered valid JSON. Nothing here reaches the network:
`checked_requests.get` is replaced by a script of saved answers and the waits are recorded, not slept.
"""
import logging
import os
import subprocess
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import nj  # noqa: E402
from openstates.utils.cookie_provider import WafBlockDetected  # noqa: E402

GOOD = '[{"display": "2026-2027 Session", "id": 222}, {"display": "2024-2025 Session"}]'
EXPECTED = ["2026-2027 Session", "2024-2025 Session"]
HTML = "<html><head><title>Down for maintenance</title></head><body>back soon</body></html>"
# the F5 block page the Utah and Florida scrapers also see (HTTP 200)
BLOCK_PAGE = "<html><head><title>Request Rejected</title></head><body>The requested URL was rejected.</body></html>"


def answer(body, status=200):
    r = requests.Response()
    r.status_code = status
    r._content = body.encode()
    return r


@pytest.fixture
def site(monkeypatch):
    """script(*answers) queues responses or exceptions; returns (calls, waits)."""
    calls, waits = [], []
    monkeypatch.setattr(nj.time, "sleep", waits.append)

    def script(*answers):
        queue = list(answers)

        def fake_get(url, **kwargs):
            calls.append((url, kwargs))
            item = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(nj.checked_requests, "get", fake_get)
        return calls, waits

    return script


def test_valid_first_try_is_one_request_and_no_wait(site):
    calls, waits = site(answer(GOOD))
    assert nj.NewJersey().get_session_list() == EXPECTED
    assert len(calls) == 1 and waits == []
    assert calls[0][0] == "https://www.njleg.state.nj.us/api/downloads/sessions"


def test_empty_body_then_valid(site):
    calls, waits = site(answer(""), answer(GOOD))
    assert nj.read_session_list() == EXPECTED
    assert len(calls) == 2 and waits == [5]


def test_html_body_then_valid(site):
    calls, waits = site(answer(HTML), answer(GOOD))
    assert nj.read_session_list() == EXPECTED
    assert len(calls) == 2


def test_connect_error_then_valid(site):
    calls, waits = site(requests.exceptions.ConnectTimeout("timed out"), answer(GOOD))
    assert nj.read_session_list() == EXPECTED
    assert len(calls) == 2


def test_status_503_then_valid(site):
    calls, waits = site(answer(GOOD, status=503), answer(GOOD))
    assert nj.read_session_list() == EXPECTED
    assert len(calls) == 2


@pytest.mark.parametrize(
    "bad",
    [
        '{"error": "maintenance"}',
        "[]x",
        "[]",
        '["2026-2027 Session"]',
        '[{"id": 1}]',
        '[{"display": null}]',
        '[{"display": ""}]',
        '[{"display": "2026-2027 Session"}, {"id": 1}]',
        "null",
    ],
)
def test_json_that_is_not_a_list_of_display_objects_is_retried(site, bad):
    calls, waits = site(answer(bad), answer(GOOD))
    assert nj.read_session_list() == EXPECTED
    assert len(calls) == 2


def test_every_try_failing_raises_after_exactly_the_attempt_count(site):
    calls, waits = site(answer(""))
    with pytest.raises(RuntimeError, match=r"5 tries failed.*not JSON"):
        nj.read_session_list()
    assert len(calls) == nj.SESSION_LIST_ATTEMPTS == 5
    assert waits == [5, 10, 20, 40]  # no wait after the last try


def test_final_error_names_the_last_cause(site):
    site(answer(GOOD, status=503), requests.exceptions.ConnectionError("reset"))
    with pytest.raises(RuntimeError, match="ConnectionError: reset"):
        nj.read_session_list()


def test_waits_double_and_never_pass_the_cap(site, monkeypatch):
    monkeypatch.setattr(nj, "SESSION_LIST_ATTEMPTS", 9)
    calls, waits = site(answer(""))
    with pytest.raises(RuntimeError):
        nj.read_session_list()
    assert len(calls) == 9
    assert waits == [5, 10, 20, 40, 60, 60, 60, 60]


def test_each_failure_is_logged_with_status_and_first_80_characters(site, caplog):
    long_body = HTML * 3
    site(answer(long_body, status=503), answer(GOOD))
    with caplog.at_level(logging.WARNING, logger="openstates"):
        nj.read_session_list()
    (line,) = [r.getMessage() for r in caplog.records]
    assert "try 1/5" in line and "HTTP 503" in line and "status 503" in line
    assert repr(long_body[:80]) in line and long_body[:81] not in line


def test_the_request_carries_a_timeout(site):
    calls, _ = site(answer(GOOD))
    nj.read_session_list()
    assert calls[0][1]["timeout"] == nj.SESSION_LIST_TIMEOUT


@pytest.mark.parametrize(
    "block, status_text",
    [
        (answer("", status=403), "HTTP 403"),
        (answer(HTML, status=403), "HTTP 403"),
        (answer("", status=429), "HTTP 429"),
        (answer(BLOCK_PAGE, status=200), "HTTP 200"),
        (answer(BLOCK_PAGE, status=403), "HTTP 403"),
    ],
)
def test_a_block_is_one_request_no_wait_and_the_text_carries_the_status(
    site, block, status_text
):
    calls, waits = site(block, answer(GOOD))
    with pytest.raises(WafBlockDetected) as err:
        nj.read_session_list()
    assert len(calls) == 1 and waits == []
    assert status_text in str(err.value)


def test_a_block_after_a_failed_try_stops_there(site):
    calls, waits = site(answer(""), answer(BLOCK_PAGE), answer(GOOD))
    with pytest.raises(WafBlockDetected):
        nj.read_session_list()
    assert len(calls) == 2 and waits == [5]


def test_the_collectors_exit_90_check_matches_the_block_error(site, tmp_path):
    """cloud_collector.py ends a run with EXIT_DO_NOT_RETRY when import-summary.sh's
    scrape_output_shows_unreachable_site() matches the scraper output; ddp-sync's classify_failure_reason
    matches the same phrase. Run the same pattern here (import-summary.sh is in ddp-open-states, not this repo)."""
    site(answer("", status=403))
    with pytest.raises(WafBlockDetected) as err:
        nj.read_session_list()
    out = tmp_path / "scrape.log"
    out.write_text(f"WafBlockDetected: {err.value}\n")
    markers = "waf block detected|consecutive waf blocks"  # import-summary.sh's _SCRAPE_UNREACHABLE_MARKERS
    assert subprocess.run(["grep", "-qiE", markers, str(out)]).returncode == 0
