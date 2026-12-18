from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import lxml.html
import logging

from . import checked_requests


# OPEN-1723: five attempts in all (four retries). With urllib3's backoff of
# backoff_factor * 2 ** (retry number - 1), and no wait before the first retry, the
# waits are 0, 30, 60 and 120 s: at most about 3.5 minutes of waiting (plus the time
# each attempt itself takes; there is no request timeout) before the error is raised
# (the old Retry(total=3, backoff_factor=2) gave up after 12 s). Connection-level
# errors (TLS EOF, reset, timeout) are counted by `total`; status codes are not retried,
# as before. No backoff_max here: urllib3 1.x does not accept it, and its default cap
# (120 s) is the longest wait this schedule reaches anyway.
URL_XPATH_ATTEMPTS = 5
URL_XPATH_BACKOFF_FACTOR = 15


def capped_retry(cap, **retry_args):
    """A Retry whose wait is never more than `cap` seconds. Retry(backoff_max=) is urllib3 2.x only
    and the scrapers image installs urllib3 1.26.20 (requirements-openstates.txt, not the lock), so
    the cap is applied by a subclass, which Retry.new() keeps on every retry, on both versions."""

    class CappedRetry(Retry):
        def get_backoff_time(self):
            return min(cap, super().get_backoff_time())

    return CappedRetry(**retry_args)


def url_xpath(
    url,
    path,
    user_agent=None,
    timeout=None,
    attempts=URL_XPATH_ATTEMPTS,
    backoff_factor=URL_XPATH_BACKOFF_FACTOR,
    backoff_max=None,
):
    """`timeout`, `attempts`, `backoff_factor` and `backoff_max` (a cap on one wait) are for a
    state that needs a different schedule (OPEN-666: OK); every other caller keeps the one above."""
    headers = {"user-agent": user_agent} if user_agent else None

    # retry transient connection/TLS errors (scrapelib does not retry an SSLError);
    # certificates checked by core's per-host rule (OPEN-803)
    session = checked_requests.Session()
    retry_args = {"total": attempts - 1, "backoff_factor": backoff_factor}
    if backoff_max is None:
        retry = Retry(**retry_args)
    else:
        retry = capped_retry(backoff_max, **retry_args)
    session.mount("https://", HTTPAdapter(max_retries=retry))
    # the request carries a timeout only when the caller sets one (as before for every other state)
    get_args = {"headers": headers}
    if timeout is not None:
        get_args["timeout"] = timeout
    res = session.get(url, **get_args)
    try:
        res.raise_for_status()
        doc = lxml.html.fromstring(res.text)
    except Exception:
        logging.error(
            f"Failed to retrieve xpath from {url} :: returned:\n"
            f"CONTENT: {res.content} \n"
            f"RETURN CODE: {res.status_code}"
        )
        raise
    return doc.xpath(path)


class LXMLMixin(object):
    """Mixin for adding LXML helper functions to Open States code."""

    def lxmlize(self, url, raise_exceptions=False, headers=None):
        """Parses document into an LXML object and makes links absolute.

        Args:
            url (str): URL of the document to parse.
        Returns:
            Element: Document node representing the page.
        """
        # This class is always mixed into subclasses of `Scraper`, which have a `get`
        # method defined; core checks the certificate (OPEN-800/OPEN-803), and an SSL
        # error is no longer retried unverified.
        response = self.get(url, headers=headers)

        if raise_exceptions:
            response.raise_for_status()

        page = lxml.html.fromstring(response.text)
        page.make_links_absolute(url)

        return page

    def get_node(self, base_node, xpath_query):
        """Searches for node in an element tree.

        Attempts to return only the first node found for an xpath query. Meant
        to cut down on exception handling boilerplate.

        Args:
            base_node (Element): Document node to begin querying from.
            xpath_query (str): XPath query to define nodes to search for.
        Returns:
            Element: First node found that matches the query.
        """
        try:
            node = base_node.xpath(xpath_query)[0]
        except IndexError:
            node = None

        return node

    def get_nodes(self, base_node, xpath_query):
        """Searches for nodes in an element tree.

        Attempts to return all nodes found for an xpath query. Meant to cut
        down on exception handling boilerplate.

        Args:
            base_node (Element): Document node to begin querying from.
            xpath_query (str): Xpath query to define nodes to search for.
        Returns:
            List[Element]: All nodes found that match the query.
        """
        return base_node.xpath(xpath_query)
