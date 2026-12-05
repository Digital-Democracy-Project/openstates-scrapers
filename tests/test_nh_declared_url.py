"""OPEN-1306: New Hampshire's declared site (State.url, which the page probe reads as juris.url)
must be the legislature's current site, https://gc.nh.gov. The core metadata still says
http://gencourt.state.nh.us, which redirects there; the probe allows only the declared host."""
import os
import sys
from urllib.parse import urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from nh import NewHampshire  # noqa: E402


def test_nh_declared_url_is_current_site():
    url = NewHampshire().url
    assert url == "https://gc.nh.gov"
    assert urlparse(url).hostname == "gc.nh.gov"


def test_nh_url_is_in_the_jurisdiction_dict():
    assert NewHampshire().as_dict()["url"] == "https://gc.nh.gov"
