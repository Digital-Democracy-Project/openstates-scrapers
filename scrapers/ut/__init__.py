import re
import time
import logging
from utils import url_xpath
from openstates.exceptions import ScrapeError
from openstates.scrape import State
from openstates.scrape.base import get_random_user_agent
from openstates.utils.ddp_manifest import manifest_value
from .events import UTEventScraper
from .bills import UTBillScraper

logger = logging.getLogger("openstates")

# OPEN-106: get_session_list() runs on the Jurisdiction, not a Scraper
# instance, so it has never gone through self.get()/self.headers -- it calls
# url_xpath() directly, which (with no user_agent= passed) falls back to
# requests' bare default "python-requests/X.Y" User-Agent. Confirmed live:
# le.utah.gov's WAF sometimes returns a 200 "Request Rejected" page (no
# sessions found, not an exception) for that default UA, and repeated
# identical requests to this same endpoint are independently
# flaky/rate-limited regardless of UA. A browser-shaped UA (the same
# get_random_user_agent() FL/MI already reuse for the same kind of
# bot-detection) removes one confirmed, avoidable source of rejections;
# retrying with backoff on top absorbs the remaining, genuinely transient
# failures, and turns a persistent failure into a specific, diagnostic error
# instead of falling through to check_session_list()'s generic "no sessions
# from Utah.get_session_list()" message.
#
# upstream/main (openstates#5764, merged here 2026-08-21) took a different
# approach to the same underlying "default python-requests UA gets rejected"
# problem: a fixed, honestly-identifying `user_agent = os.getenv("USER_AGENT",
# "openstates.org <contact@openstates.org>")` -- per an explicit request from
# Utah's legislature to identify scraper traffic, not a WAF-evasion move.
# Kept OPEN-106's retry+browser-UA fix here since it's already deployed and
# handles a transient-failure case upstream's fix doesn't, but the two goals
# (blend in vs. self-identify) are in real tension -- worth a human decision
# on whether DDP should honor Utah's identification request going forward
# rather than silently picking one side during this routine upstream merge.
# OPEN-555: read from the manifest's scrape.session_list_attempts / session_list_backoff_s; the
# numbers are the fallback until both hosts and the image carry the fields.
_SESSION_LIST_MAX_ATTEMPTS = manifest_value("ut", "scrape.session_list_attempts", 3)
_SESSION_LIST_BACKOFF_SECONDS = manifest_value("ut", "scrape.session_list_backoff_s", 2)


class Utah(State):
    scrapers = {
        "events": UTEventScraper,
        "bills": UTBillScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2011 General Session",
            "classification": "primary",
            "identifier": "2011",
            "name": "2011 Regular Session",
            "start_date": "2011-01-24",
            "end_date": "2011-03-10",
        },
        {
            "_scraped_name": "2011 First Special Session",
            "classification": "special",
            "identifier": "2011S1",
            "name": "2011, First Special Session",
            "start_date": "2011-03-25",
            "end_date": "2011-03-25",
        },
        {
            "_scraped_name": "2011 Second Special Session",
            "classification": "special",
            "identifier": "2011S2",
            "name": "2011, Second Special Session",
            "start_date": "2011-07-20",
            "end_date": "2011-07-20",
        },
        {
            "_scraped_name": "2011 Third Special Session",
            "classification": "special",
            "identifier": "2011S3",
            "name": "2011, Third Special Session",
            "start_date": "2011-10-03",
            "end_date": "2011-10-17",
        },
        {
            "_scraped_name": "2012 General Session",
            "classification": "primary",
            "identifier": "2012",
            "name": "2012 General Session",
            "start_date": "2012-01-23",
            "end_date": "2012-03-08",
        },
        {
            "_scraped_name": "2012 Fourth Special Session",
            "classification": "special",
            "identifier": "2012S4",
            "name": "2012, Fourth Special Session",
            "start_date": "2012-06-20",
            "end_date": "2012-06-20",
        },
        {
            "_scraped_name": "2013 General Session",
            "classification": "primary",
            "identifier": "2013",
            "name": "2013 General Session",
            "start_date": "2013-01-28",
            "end_date": "2013-03-14",
        },
        {
            "_scraped_name": "2013 House Session",
            "classification": "special",
            "identifier": "2013h1",
            "name": "2013 House Session",
            "start_date": "2013-07-03",
            "end_date": "2013-07-03",
        },
        {
            "_scraped_name": "2013 First Special Session",
            "classification": "special",
            "identifier": "2013s1",
            "name": "2013 First Special Session",
            "start_date": "2013-07-17",
            "end_date": "2013-07-17",
        },
        {
            "_scraped_name": "2013 Second Special Session",
            "classification": "special",
            "identifier": "2013s2",
            "name": "2013 Second Special Session",
            "start_date": "2013-10-16",
            "end_date": "2013-10-16",
        },
        {
            "_scraped_name": "2014 General Session",
            "classification": "primary",
            "identifier": "2014",
            "name": "2014 General Session",
            "start_date": "2014-01-27",
            "end_date": "2014-03-13",
        },
        {
            "_scraped_name": "2015 General Session",
            "classification": "primary",
            "identifier": "2015",
            "name": "2015 General Session",
            "start_date": "2015-01-26",
            "end_date": "2015-03-12",
        },
        {
            "_scraped_name": "2015 First Special Session",
            "classification": "special",
            "identifier": "2015s1",
            "name": "2015 First Special Session",
            "start_date": "2015-08-19",
            "end_date": "2015-08-19",
        },
        {
            "_scraped_name": "2016 General Session",
            "classification": "primary",
            "identifier": "2016",
            "name": "2016 General Session",
            "start_date": "2016-01-25",
            "end_date": "2016-03-10",
        },
        {
            "_scraped_name": "2016 Second Special Session",
            "classification": "special",
            "identifier": "2016S2",
            "name": "2016 Second Special Session",
            "start_date": "2016-05-18",
            "end_date": "2016-05-18",
        },
        {
            "_scraped_name": "2016 Third Special Session",
            "classification": "special",
            "identifier": "2016S3",
            "name": "2016 Third Special Session",
            "start_date": "2016-07-13",
            "end_date": "2016-07-13",
        },
        {
            "_scraped_name": "2016 Fourth Special Session",
            "classification": "special",
            "identifier": "2016S4",
            "name": "2016 Fourth Special Session",
            "start_date": "2016-11-16",
            "end_date": "2016-11-16",
        },
        {
            "_scraped_name": "2017 General Session",
            "classification": "primary",
            "identifier": "2017",
            "name": "2017 General Session",
            "start_date": "2017-01-23",
            "end_date": "2017-03-09",
        },
        {
            "_scraped_name": "2017 First Special Session",
            "classification": "special",
            "identifier": "2017S1",
            "name": "2017 First Special Session",
            "start_date": "2017-09-20",
            "end_date": "2017-09-20",
        },
        {
            "_scraped_name": "2018 General Session",
            "classification": "primary",
            "identifier": "2018",
            "name": "2018 General Session",
            "start_date": "2018-01-22",
            "end_date": "2018-03-08",
        },
        {
            "_scraped_name": "2018 Second Special Session",
            "classification": "special",
            "identifier": "2018S2",
            "name": "2018 Second Special Session",
            "start_date": "2018-07-18",
            "end_date": "2018-07-18",
        },
        {
            "_scraped_name": "2018 Third Special Session",
            "classification": "special",
            "identifier": "2018S3",
            "name": "2018 Third Special Session",
            "start_date": "2018-12-03",
            "end_date": "2018-12-03",
        },
        {
            "_scraped_name": "2019 General Session",
            "classification": "primary",
            "identifier": "2019",
            "name": "2019 General Session",
            "start_date": "2019-01-28",
            "end_date": "2019-03-14",
        },
        {
            "_scraped_name": "2019 First Special Session",
            "classification": "special",
            "identifier": "2019S1",
            "name": "2019 First Special Session",
            "start_date": "2019-09-16",
            "end_date": "2019-09-16",
        },
        {
            "_scraped_name": "2019 Second Special Session",
            "classification": "special",
            "identifier": "2019S2",
            "name": "2019 Second Special Session",
            "start_date": "2019-12-11",
            "end_date": "2019-12-12",
        },
        {
            "_scraped_name": "2020 General Session",
            "classification": "primary",
            "identifier": "2020",
            "name": "2020 General Session",
            "start_date": "2020-01-27",
            "end_date": "2020-03-12",
        },
        {
            "_scraped_name": "2020 Third Special Session",
            "classification": "special",
            "identifier": "2020S3",
            "name": "2020 Third Special Session",
            "start_date": "2020-04-16",
            "end_date": "2020-04-23",
        },
        {
            "_scraped_name": "2020 Fourth Special Session",
            "classification": "special",
            "identifier": "2020S4",
            "name": "2020 Fourth Special Session",
            "start_date": "2020-04-23",
            "end_date": "2020-04-23",
        },
        {
            "_scraped_name": "2020 Fifth Special Session",
            "classification": "special",
            "identifier": "2020S5",
            "name": "2020 Fifth Special Session",
            "start_date": "2020-06-18",
            "end_date": "2020-06-18",
        },
        {
            "_scraped_name": "2020 Sixth Special Session",
            "classification": "special",
            "identifier": "2020S6",
            "name": "2020 Sixth Special Session",
            "start_date": "2020-08-20",
            "end_date": "2020-08-20",
        },
        {
            "_scraped_name": "2021 General Session",
            "classification": "primary",
            "identifier": "2021",
            "name": "2021 General Session",
            "start_date": "2021-01-19",
            "end_date": "2021-03-05",
        },
        {
            "_scraped_name": "2021 First Special Session",
            "classification": "special",
            "identifier": "2021S1",
            "name": "2021 First Special Session",
            "start_date": "2021-05-19",
            "end_date": "2020-05-19",
        },
        {
            "_scraped_name": "2021 First House Extraordinary Session",
            "classification": "special",
            "identifier": "2021S1H",
            "name": "2021 First House Extraordinary Session",
            "start_date": "2021-05-19",
            "end_date": "2021-05-19",
        },
        {
            "_scraped_name": "2021 First Senate Extraordinary Session",
            "classification": "special",
            "identifier": "2021S1S",
            "name": "2021 First Senate Extraordinary Session",
            "start_date": "2021-05-19",
            "end_date": "2021-05-19",
            "active": False,
        },
        {
            "_scraped_name": "2021 Second Special Session",
            "classification": "special",
            "identifier": "2021S2",
            "name": "2021 Second Special Session",
            "start_date": "2021-11-09",
            "end_date": "2021-11-10",
            "active": False,
        },
        {
            "_scraped_name": "2022 General Session",
            "classification": "primary",
            "identifier": "2022",
            "name": "2022 General Session",
            "start_date": "2022-01-18",
            "end_date": "2022-03-04",
            "active": False,
        },
        {
            "_scraped_name": "2022 Third Special Session",
            "classification": "special",
            "identifier": "2022S3",
            "name": "2022 Third Special Session",
            "start_date": "2022-03-25",
            "end_date": "2022-03-25",
            "active": False,
        },
        {
            "_scraped_name": "2023 General Session",
            "classification": "primary",
            "identifier": "2023",
            "name": "2023 General Session",
            "start_date": "2023-01-17",
            "end_date": "2023-03-03",
            "active": False,
        },
        {
            "_scraped_name": "2023 First Special Session",
            "classification": "special",
            "identifier": "2023S1",
            "name": "2023 First Special Session",
            "start_date": "2023-05-17",
            "end_date": "2023-05-18",
            "active": False,
        },
        {
            "_scraped_name": "2023 Second Special Session",
            "classification": "special",
            "identifier": "2023S2",
            "name": "2023 Second Special Session",
            "start_date": "2023-06-14",
            "end_date": "2023-06-15",
            "active": False,
        },
        {
            "_scraped_name": "2024 General Session",
            "classification": "primary",
            "identifier": "2024",
            "name": "2024 General Session",
            "start_date": "2024-01-16",
            "end_date": "2024-03-01",
            "active": False,
        },
        {
            "_scraped_name": "2024 Third Special Session",
            "classification": "special",
            "identifier": "2024S3",
            "name": "2024 Third Special Session",
            "start_date": "2024-06-19",
            # TODO: update end_date
            "end_date": "2024-06-20",
            "active": False,
        },
        {
            "_scraped_name": "2024 Fourth Special Session",
            "classification": "special",
            "identifier": "2024S4",
            "name": "2024 Fourth Special Session",
            "start_date": "2024-08-21",
            # TODO: update end_date
            "end_date": "2024-08-30",
            "active": False,
        },
        {
            "_scraped_name": "2025 General Session",
            "classification": "primary",
            "identifier": "2025",
            "name": "2025 General Session",
            "start_date": "2025-01-21",
            "end_date": "2025-03-17",
            "active": False,
        },
        {
            "_scraped_name": "2025 First Special Session",
            "classification": "special",
            "identifier": "2025S1",
            "name": "2025 First Special Session",
            "start_date": "2025-10-06",
            "end_date": "2025-10-10",
            "active": False,
        },
        {
            "_scraped_name": "2025 Second Special Session",
            "classification": "special",
            "identifier": "2025S2",
            "name": "2025 Second Special Session",
            "start_date": "2025-12-09",
            # TODO fix end_date
            "end_date": "2025-12-12",
            "active": True,
        },
        {
            "_scraped_name": "2026 General Session",
            "classification": "primary",
            "identifier": "2026",
            "name": "2026 General Session",
            "start_date": "2026-01-20",
            "end_date": "2026-03-06",
            "active": True,
        },
        {
            "_scraped_name": "2027 General Session",
            "classification": "primary",
            "identifier": "2027",
            "name": "2027 General Session",
            # le.utah.gov (2026-11-20): "2027 General Session of the 67th Legislature
            # January 19, 2027 to March 5, 2027"
            "start_date": "2027-01-19",
            "end_date": "2027-03-05",
            "active": True,  # OPEN-1319: le.utah.gov lists 45 pre-filed bills; scrape them now
        },
    ]
    ignored_scraped_sessions = [
        "2023 First House Extraordinary Session",
        "2013 First House Session",
        "2011 Veto Override Session",
        "2010 Second Special Session",
        "2010 General Session",
        "2009 First Special Session",
        "2009 General Session",
        "2008 Second Special Session",
        "2008 General Session",
        "2007 First Special Session",
        "2007 General Session",
        "2006 Fifth Special Session",
        "2006 Fourth Special Session",
        "2006 Third Special Session",
        "2006 General Session",
        "2005 Second Special Session",
        "2005 First Special Session",
        "2005 General Session",
        "2004 Fourth Special Session",
        "2004 Third Special Session",
        "2004 General Session",
        "2003 Second Special Session",
        "2003 First Special Session",
        "2003 General Session",
        "2002 Veto Override Session",
        "2002 Sixth Special Session",
        "2002 Fifth Special Session",
        "2002 Fourth Special Session",
        "2002 Third Special Session",
        "2002 General Session",
        "2001 Second Special Session",
        "2001 First Special Session",
        "2001 General Session",
        "2000 General Session",
        "1999 General Session",
        "1998 General Session",
        "1997 Second Special Session",
        "1997 First Special Session",
        "1997 General Session",
        "1990-1996",
    ]

    def get_session_list(self):
        last_error = None
        for attempt in range(1, _SESSION_LIST_MAX_ATTEMPTS + 1):
            last_error = None
            try:
                sessions = url_xpath(
                    "https://le.utah.gov/bills/billSearch.jsp",
                    "//select[@id='sess']/option/text()",
                    user_agent=get_random_user_agent(),
                )
            except Exception as e:
                last_error = e
                sessions = None

            if sessions:
                return [re.sub(r"\s+", " ", session.strip()) for session in sessions]

            if attempt < _SESSION_LIST_MAX_ATTEMPTS:
                logger.warning(
                    "Utah.get_session_list(): billSearch.jsp returned no sessions "
                    "on attempt %s/%s%s, retrying...",
                    attempt,
                    _SESSION_LIST_MAX_ATTEMPTS,
                    f" ({last_error})" if last_error else "",
                )
                time.sleep(_SESSION_LIST_BACKOFF_SECONDS * attempt)

        raise ScrapeError(
            "Utah.get_session_list(): billSearch.jsp returned no sessions after "
            f"{_SESSION_LIST_MAX_ATTEMPTS} attempts"
            + (f" (last error: {last_error})" if last_error else "")
        )
