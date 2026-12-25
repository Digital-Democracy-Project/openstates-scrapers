"""OPEN-1823: a House-vote hop Florida gives up on after its retries is on record."""
from openstates.utils import scrape_incomplete

from fl.bills import _flhouse_waf_retry_verdict


class _Resp:
    url = "https://www.flhouse.gov/example"


class _BlockedPage:
    def xpath(self, expr):
        return ["Request Rejected"]


class _CleanPage:
    def xpath(self, expr):
        return []


class _Log:
    def warning(self, *a, **k):
        pass


def test_final_attempt_block_is_noted_and_earlier_attempts_are_not():
    scrape_incomplete.reset_skipped_items()
    assert (
        _flhouse_waf_retry_verdict(_Resp(), _BlockedPage(), 1, 3, _Log(), "HB 1")
        is False
    )
    assert scrape_incomplete.take_skipped_items() == []

    assert (
        _flhouse_waf_retry_verdict(_Resp(), _BlockedPage(), 3, 3, _Log(), "HB 1")
        is True
    )
    assert scrape_incomplete.take_skipped_items() == ["flhouse.gov HB 1"]


def test_a_clean_page_is_not_noted():
    scrape_incomplete.reset_skipped_items()
    assert (
        _flhouse_waf_retry_verdict(_Resp(), _CleanPage(), 3, 3, _Log(), "HB 1") is None
    )
    assert scrape_incomplete.take_skipped_items() == []
