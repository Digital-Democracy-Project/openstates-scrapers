"""OPEN-1496: each California version's bill_xml goes to the memory store and is listed as a text/xml link.

No network: the S3 client is a fake that records puts (and fails the test on anything else), and no request goes to a
legislature site. The version rows are plain stand-ins for the SQLAlchemy ones (bill_id, bill_version_id, bill_xml).
"""
import datetime
import os
import sys
from types import SimpleNamespace
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from openstates.scrape import Bill  # noqa: E402
from ca import bill_text_store  # noqa: E402

HERE = os.path.dirname(__file__)
VERSION = SimpleNamespace(
    bill_id="202520260AB1",
    bill_version_id="202520260AB1_INT",
    bill_xml="<caml:Bill xmlns:caml='x'><caml:Title>Café act</caml:Title></caml:Bill>",
)
DATE = datetime.date(2025, 12, 5)
ENV = {"MEMORY_BUCKET": "mem", "MEMORY_PREFIX": "prod"}


class FakeS3:
    def __init__(self):
        self.puts = []

    def put_object(self, **kw):
        self.puts.append(kw)


@pytest.fixture(autouse=True)
def _no_network_and_no_aws():
    """Any real S3 client or HTTP request fails the test."""
    boom = AssertionError("no network in tests")
    with mock.patch.object(bill_text_store, "_s3_client", side_effect=boom), mock.patch(
        "requests.sessions.Session.request", side_effect=boom
    ), mock.patch.object(bill_text_store, "_warned_not_configured", False):
        yield


def _bill():
    return Bill("AB 1", "20252026", title="t", chamber="lower")


def _add(bill, s3, env=ENV):
    with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(
        bill_text_store, "_s3_client", return_value=s3
    ):
        bill_text_store.add_version_links(bill, VERSION, "12/05/25 - Introduced", DATE)


def test_the_xml_is_stored_under_the_agreed_key_and_listed_as_text_xml_beside_the_pdf_link():
    bill, s3 = _bill(), FakeS3()
    _add(bill, s3)

    # one object, key layout pinned (openstates-core's test pins the same string)
    assert len(s3.puts) == 1
    put = s3.puts[0]
    assert put["Bucket"] == "mem"
    assert put["Key"] == "prod/ca/_bill_text/202520260AB1_INT.xml"
    assert put["Body"] == VERSION.bill_xml.encode(
        "utf-8"
    )  # the text as the dump has it, UTF-8
    # one version holding both links
    assert len(bill.versions) == 1
    links = {(ln["media_type"], ln["url"]) for ln in bill.versions[0]["links"]}
    assert links == {
        (
            "application/pdf",
            "https://leginfo.legislature.ca.gov/faces/billPdf.xhtml?bill_id=202520260AB1&version=202520260AB1_INT",
        ),
        (
            "text/xml",
            "https://downloads.leginfo.legislature.ca.gov/pubinfo_load.zip?bill_version_id=202520260AB1_INT",
        ),
    }


def test_the_text_link_address_is_the_one_core_resolves():
    # core's ddp_states/ca.py reads the version id from this exact address shape
    assert bill_text_store.stored_text_address("v1") == (
        "https://downloads.leginfo.legislature.ca.gov/pubinfo_load.zip?bill_version_id=v1"
    )


@pytest.mark.parametrize(
    "env", [{}, {"MEMORY_BUCKET": "mem"}, {"MEMORY_PREFIX": "prod"}]
)
def test_without_the_store_settings_nothing_is_stored_and_no_text_link_is_listed(env):
    bill, s3 = _bill(), FakeS3()
    _add(bill, s3, env=env)

    assert s3.puts == []
    assert [ln["media_type"] for ln in bill.versions[0]["links"]] == ["application/pdf"]


def test_a_failed_upload_stops_the_run_instead_of_listing_a_version_without_text():
    class Broken(FakeS3):
        def put_object(self, **kw):
            raise OSError("S3 said no")

    with pytest.raises(OSError):
        _add(_bill(), Broken())


def test_the_scraper_lists_every_version_through_this_helper():
    """bills.py's version loop must go through add_version_links (it needs the whole scraper's database to run)."""
    with open(os.path.join(HERE, "..", "scrapers", "ca", "bills.py")) as fh:
        source = fh.read()
    assert (
        "add_version_links(fsbill, version, version_name, version_date.date())"
        in source
    )
    assert (
        "billPdf.xhtml" not in source
    )  # the one place that writes the address is the helper
