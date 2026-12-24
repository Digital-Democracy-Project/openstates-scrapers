"""OPEN-1804: Montana's five bare `requests.get(url).json()` reads go through one retry.

On 2026-12-23 (13:00 UTC) one `Connection reset by peer` on the run's first read ended the run after 62 s
with nothing loaded. Nothing here reaches the network: `requests.get` is replaced by a script of answers and
the waits are recorded, not slept.

Montana's WAF profile is none (no cookie file, no challenge pages seen); the 403/429/block-page stop is the
same defensive rule New Jersey's read_session_list uses (OPEN-1799), so a block is never hammered.
"""
import ast
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import mt  # noqa: E402
from mt import read_json  # noqa: E402
from openstates.utils.cookie_provider import WafBlockDetected  # noqa: E402

URL = "https://api.legmt.gov/archive/v1/sessions"
BLOCK_PAGE = "<html><head><title>Request Rejected</title></head><body>no</body></html>"
MT_DIR = os.path.join(os.path.dirname(__file__), "..", "scrapers", "mt")


def answer(body, status=200):
    r = requests.Response()
    r.status_code = status
    r._content = body.encode()
    return r


def reset():
    return requests.exceptions.ConnectionError(
        "('Connection aborted.', ConnectionResetError(104, 'Connection reset by peer'))"
    )


@pytest.fixture
def site(monkeypatch):
    """script(*answers) queues responses or exceptions (the last repeats); returns (calls, waits)."""
    calls, waits = [], []
    monkeypatch.setattr(read_json.time, "sleep", waits.append)

    def script(*answers):
        queue = list(answers)

        def fake_get(url, **kwargs):
            calls.append((url, kwargs))
            item = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(read_json.requests, "get", fake_get)
        return calls, waits

    return script


def test_a_reset_then_success(site):
    calls, waits = site(reset(), answer('[{"sessionId": 1}]'))
    assert read_json.get_json_with_retry(URL) == [{"sessionId": 1}]
    assert len(calls) == 2
    assert waits == [5]


def test_five_resets_raise_the_original_error(site, caplog):
    errors = [reset() for _ in range(5)]
    calls, waits = site(*errors)
    with pytest.raises(requests.exceptions.ConnectionError) as caught:
        read_json.get_json_with_retry(URL)
    assert caught.value is errors[-1]
    assert len(calls) == 5
    assert waits == [5, 10, 20, 40]
    tries = [r.getMessage() for r in caplog.records if "failed" in r.getMessage()]
    assert len(tries) == 5 and "try 5/5" in tries[-1]
    assert "Connection reset by peer" in tries[0]


def test_timeout_is_passed_on_every_try(site):
    calls, _ = site(requests.exceptions.ReadTimeout("slow"), answer("[]"))
    read_json.get_json_with_retry(URL)
    assert [c[1]["timeout"] for c in calls] == [(15, 60), (15, 60)]
    assert calls[0][0] == URL


def test_empty_body_is_retried_like_a_reset(site):
    _, waits = site(answer(""), answer("[1]"))
    assert read_json.get_json_with_retry(URL) == [1]
    assert waits == [5]


@pytest.mark.parametrize("status", [403, 429])
def test_a_refusal_status_is_not_retried(site, status):
    calls, waits = site(answer("[]", status=status), answer("[1]"))
    with pytest.raises(WafBlockDetected, match="WAF block detected, not retried"):
        read_json.get_json_with_retry(URL)
    assert len(calls) == 1 and waits == []


def test_a_block_page_is_not_retried(site):
    calls, waits = site(answer(BLOCK_PAGE), answer("[1]"))
    with pytest.raises(WafBlockDetected, match="WAF block detected, not retried"):
        read_json.get_json_with_retry(URL)
    assert len(calls) == 1 and waits == []


def test_get_session_list_uses_the_helper_for_both_reads(monkeypatch):
    urls = []

    def fake(url):
        urls.append(url)
        if "archive" in url:
            return [{"sessionId": 20231}]
        return [{"ordinals": "20251"}]

    monkeypatch.setattr(mt, "get_json_with_retry", fake)
    monkeypatch.setattr(
        read_json.requests,
        "get",
        lambda *a, **k: pytest.fail("a bare requests.get was used"),
    )
    assert mt.Montana().get_session_list() == ["20231", "20251"]
    assert urls == [
        "https://api.legmt.gov/archive/v1/sessions",
        "https://api.legmt.gov/legislators/v1/sessions",
    ]


def calls_of(filename):
    tree = ast.parse(open(os.path.join(MT_DIR, filename)).read())
    helper, bare = 0, []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name) and f.id == "get_json_with_retry":
                helper += 1
            if (
                isinstance(f, ast.Attribute)
                and f.attr == "get"
                and isinstance(f.value, ast.Name)
                and f.value.id == "requests"
            ):
                bare.append(node.lineno)
    return helper, bare


def test_the_five_call_sites_use_the_helper():
    # session list + legislator sessions in __init__; legislators, organizations, standing committees in bills
    assert calls_of("__init__.py") == (2, [])
    assert calls_of("bills.py") == (3, [])
