"""Vermont version names carry no hidden "Opens in a new window" text (OPEN-1493).

The fixture is the "Bill/Resolution Text" list copied from a real legislature.vermont.gov
bill status page (H.1, 2026): only the link markup, three of its entries.
"""
import os
import sys

import lxml.html

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from vt.bills import version_links, visible_link_text  # noqa: E402

FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "vt_open1493", "bill_path.html"
)


def _doc():
    with open(FIXTURE) as f:
        return lxml.html.fromstring(f.read())


def test_plain_and_official_unofficial_notes_have_no_hidden_text():
    notes = [note for note, _ in version_links(_doc())]
    assert notes == [
        "As Introduced",
        "As Passed By the House (Official)",
        "As Passed By the House (Unofficial)",
        "As Passed by Both House and Senate (Official)",
        "As Passed by Both House and Senate (Unofficial)",
    ]


def test_urls_are_unchanged():
    urls = [url for _, url in version_links(_doc())]
    assert urls[0] == "/Documents/2026/Docs/BILLS/H-0001/H-0001%20As%20Introduced.pdf"
    assert len(urls) == 5


def test_only_the_sr_only_span_is_dropped():
    link = lxml.html.fromstring(
        '<a href="/x">As <b>Enacted</b><span class="sr-only">Opens in a new window</span></a>'
    )
    assert visible_link_text(link) == "As Enacted"


def test_a_class_that_only_contains_sr_only_is_kept():
    link = lxml.html.fromstring(
        '<a href="/x">As Enacted<span class="not-sr-only">Draft</span>'
        '<span class="x sr-only">Opens in a new window</span></a>'
    )
    assert visible_link_text(link) == "As EnactedDraft"
