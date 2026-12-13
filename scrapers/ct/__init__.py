import logging

import requests
from openstates.scrape import State
from utils import scrapable_from
from .bills import CTBillScraper
from .events import CTEventScraper
from .votes import CTVoteScraper

logger = logging.getLogger(__name__)

settings = {"SCRAPELIB_RPM": 20}

SESSION_LIST_URL = "https://search.cga.state.ct.us/r/basic/Fbuttons.asp"

# OPEN-1435, as West Virginia's OPEN-1428 and Georgia's OPEN-605: the 2027 regular session becomes the
# active session on its start date and 2026 switches off then. Read once per run. Start: the CGA home
# page, https://www.cga.ct.gov/, "The 2027 Regular Session convenes January 6th, 2027 and adjourns June
# 9th, 2027" (read 2026-12-08); also the Wednesday after the first Monday of January (Connecticut
# Constitution, Article III section 2).
SESSION_2027_START = "2027-01-06"
SESSION_2027_STARTED = scrapable_from(SESSION_2027_START)

SKIP_SESSIONS = {"incoming", "pub", "CGAAudio", "rba", "NCSL", "FOI_1", "stainedglass"}


class Connecticut(State):
    scrapers = {
        "bills": CTBillScraper,
        "events": CTEventScraper,
        "votes": CTVoteScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2011",
            "identifier": "2011",
            "classification": "primary",
            "name": "2011 Regular Session",
            "start_date": "2011-01-05",
            "end_date": "2011-06-08",
        },
        {
            "_scraped_name": "2012",
            "identifier": "2012",
            "classification": "primary",
            "name": "2012 Regular Session",
            "start_date": "2012-02-08",
            "end_date": "2012-05-09",
        },
        {
            "_scraped_name": "2013",
            "identifier": "2013",
            "classification": "primary",
            "name": "2013 Regular Session",
            "start_date": "2013-01-09",
            "end_date": "2013-06-05",
        },
        {
            "_scraped_name": "2014",
            "identifier": "2014",
            "classification": "primary",
            "name": "2014 Regular Session",
            "start_date": "2014-02-05",
            "end_date": "2014-05-07",
        },
        {
            "_scraped_name": "2015",
            "identifier": "2015",
            "classification": "primary",
            "name": "2015 Regular Session",
            "start_date": "2015-01-07",
            "end_date": "2015-06-03",
        },
        {
            "_scraped_name": "2016",
            "end_date": "2016-05-04",
            "identifier": "2016",
            "classification": "primary",
            "name": "2016 Regular Session",
            "start_date": "2016-02-03",
        },
        {
            "_scraped_name": "2017",
            "identifier": "2017",
            "classification": "primary",
            "name": "2017 Regular Session",
            "start_date": "2017-01-04",
            "end_date": "2017-06-07",
        },
        {
            "_scraped_name": "2018",
            "identifier": "2018",
            "classification": "primary",
            "name": "2018 Regular Session",
            "start_date": "2018-02-07",
            "end_date": "2018-05-09",
        },
        {
            "_scraped_name": "2019",
            "identifier": "2019",
            "classification": "primary",
            "name": "2019 Regular Session",
            "start_date": "2019-01-09",
            "end_date": "2019-06-05",
        },
        {
            "_scraped_name": "2020",
            "identifier": "2020",
            "classification": "primary",
            "name": "2020 Regular Session",
            "start_date": "2020-02-05",
            "end_date": "2020-05-06",
        },
        {
            "_scraped_name": "2021",
            "identifier": "2021",
            "classification": "primary",
            "name": "2021 Regular Session",
            "start_date": "2021-01-06",
            "end_date": "2021-06-09",
            "active": False,
        },
        {
            "_scraped_name": "2022",
            "identifier": "2022",
            "classification": "primary",
            "name": "2022 Regular Session",
            "start_date": "2022-02-09",
            "end_date": "2022-05-04",
            "active": False,
        },
        {
            "_scraped_name": "2023",
            "identifier": "2023",
            "classification": "primary",
            "name": "2023 Regular Session",
            "start_date": "2023-01-04",
            "end_date": "2023-05-04",
            "active": False,
        },
        {
            "_scraped_name": "2024",
            "identifier": "2024",
            "classification": "primary",
            "name": "2024 Regular Session",
            "start_date": "2024-01-04",
            "end_date": "2024-05-08",
            "active": False,
        },
        {
            "_scraped_name": "2025",
            "identifier": "2025",
            "classification": "primary",
            "name": "2025 Regular Session",
            "start_date": "2025-01-08",
            "end_date": "2025-06-04",
            "active": False,
        },
        {
            "_scraped_name": "2026",
            "identifier": "2026",
            "classification": "primary",
            "name": "2026 Regular Session",
            "start_date": "2026-02-04",
            "end_date": "2026-05-06",
            "active": not SESSION_2027_STARTED,
        },
        {
            "_scraped_name": "2027",
            "identifier": "2027",
            "classification": "primary",
            "name": "2027 Regular Session",
            "start_date": SESSION_2027_START,
            # 2027-06-09 is the constitutional latest adjournment (the first Wednesday after the first
            # Monday in June in odd years, Article III section 2), and the CGA home page gives the same
            # date as "adjourns June 9th, 2027". It is a bound, not an observed last day: replace it
            # with the real close if the legislature adjourns earlier.
            "end_date": "2027-06-09",
            "active": SESSION_2027_STARTED,
        },
    ]
    ignored_scraped_sessions = [
        "1991",
        "1992",
        "1993",
        "1994",
        "1995",
        "1996",
        "1997",
        "1998",
        "1999",
        "2000",
        "2001",
        "2002",
        "2003",
        "2004",
        "2005",
        "2006",
        "2007",
        "2008",
        "2009",
        "2010",
    ]

    def get_session_list(self):
        from utils.lxmlize import url_xpath

        # OPEN-1655, ported from upstream PR #6146 (commit e0403cabb): this legacy host is only used to
        # cross-check our session list (no CT scraper reads data from it). When it is down (HTTP 5xx or
        # cannot connect) use the sessions we already know, with one clear log line. Any other error
        # (404, a bad page, a certificate failure) still fails the run.
        try:
            return set(
                x.strip()
                for x in url_xpath(
                    SESSION_LIST_URL, "//select[@name='which_year']/option/text()"
                )
            )
        except requests.exceptions.HTTPError as e:
            status = getattr(e.response, "status_code", None)
            if status is None or status < 500:
                raise
            self._log_session_fallback(f"HTTP {status}")
        except requests.exceptions.SSLError:
            raise
        except requests.exceptions.ConnectionError as e:  # includes ConnectTimeout
            self._log_session_fallback(f"{type(e).__name__}")
        return self.known_session_names()

    def _log_session_fallback(self, what):
        logger.warning(
            "CT session list %s failed (%s): using the known session names from "
            "legislative_sessions instead",
            SESSION_LIST_URL,
            what,
        )

    def known_session_names(self):
        return {
            session.get("_scraped_name", session["identifier"])
            for session in self.legislative_sessions
        }
