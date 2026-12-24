from utils import url_xpath
from openstates.scrape import State
from .bills import WIBillScraper
from .events import WIEventScraper

# OPEN-1035: docs.legis.wisconsin.gov answers HTTP 429 when the scraper walks it at the platform's
# default 60 requests a minute. Both probes (2026-10-31 and 2026-11-30, gate D) ended the same way:
# a fiscal-estimate page ("/2025/related/fe/my6_sb1", reached through a 302 from
# "/document/fiscalestimates/2025/MY6/SB1") returned 429 on every one of scrapelib's retries
# (waits of 10, 20 and 40 seconds, about 70 s in all), so the limit is a penalty window longer than
# the retry ladder, not a single dropped request; the run lasted 332.9 s (2026-11-30).
# The limit itself is NOT known: no log gives the requests per minute the site accepts. Half the
# default, as South Carolina's 30, is an ESTIMATE; one capped Fargate probe at this rate would show
# whether a full walk completes without 429 (it would not reveal the site's real limit; if 429 still
# ends it, lower the rate). WI is not stored yet, so the walk's
# request count and run time are not measured either (the scraper makes one request for each
# bill's history page, one for each of its Amendments / Fiscal Estimates / Record of Committee
# Proceedings pages and one for each distinct vote).
#
# OPEN-1818: one 503 from the site that outlasted scrapelib's retry ladder ended the 2026-12-24 run
# after 28 minutes with nothing loaded. scrapelib retries every response with a status of 400 or
# more (and every exception except an SSL error), waiting retry_wait_seconds * 2**(n-1) before
# retry n, so a 503 IS retried; the platform default (3 retries, 10 s) gives up after 70 s. Five
# retries from 30 s wait 30 + 60 + 120 + 240 + 480 = 930 s (15.5 minutes) before the error is
# raised, which waits out a site blip of about 15 minutes. Cost: a run that meets a longer outage
# now ends about 860 s (14.3 minutes) later than before. A 429 is retried by the same loop, so the
# OPEN-1035 penalty window now gets 15.5 minutes to clear instead of 70 s (more time, not more
# requests per minute: the 30-a-minute rate is unchanged and 5 retries replace 3 on one request).
settings = {
    "SCRAPELIB_RPM": 30,
    "SCRAPELIB_RETRY_ATTEMPTS": 5,
    "SCRAPELIB_RETRY_WAIT_SECONDS": 30,
}


class Wisconsin(State):
    scrapers = {
        "bills": WIBillScraper,
        "events": WIEventScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2009 Regular Session",
            "classification": "primary",
            "identifier": "2009 Regular Session",
            "name": "2009-2010 Regular Session",
            "start_date": "2009-01-13",
            "end_date": "2011-01-03",
        },
        {
            "_scraped_name": "2011 Regular Session",
            "classification": "primary",
            "identifier": "2011 Regular Session",
            "name": "2011-2012 Regular Session",
            "start_date": "2011-01-11",
            "end_date": "2013-01-07",
        },
        {
            "_scraped_name": "2013 Regular Session",
            "classification": "primary",
            "identifier": "2013 Regular Session",
            "name": "2013-2014 Regular Session",
            "start_date": "2013-01-07",
            "end_date": "2014-01-13",
        },
        {
            "_scraped_name": "2015 Regular Session",
            "classification": "primary",
            "identifier": "2015 Regular Session",
            "name": "2015-2016 Regular Session",
            "start_date": "2015-01-05",
            "end_date": "2016-01-11",
        },
        {
            "_scraped_name": "December 2009 Special Session",
            "classification": "special",
            "identifier": "December 2009 Special Session",
            "name": "Dec 2009 Special Session",
            "start_date": "2009-12-16",
            "end_date": "2009-12-16",
        },
        {
            "_scraped_name": "December 2013 Special Session",
            "classification": "special",
            "identifier": "December 2013 Special Session",
            "name": "Dec 2013 Special Session",
            "start_date": "2013-12-04",
            "end_date": "2013-12-20",
        },
        {
            "_scraped_name": "January 2011 Special Session",
            "classification": "special",
            "identifier": "January 2011 Special Session",
            "name": "Jan 2011 Special Session",
            "start_date": "2011-01-18",
            "end_date": "2011-05-11",
        },
        {
            "_scraped_name": "January 2014 Special Session",
            "classification": "special",
            "identifier": "January 2014 Special Session",
            "name": "Jan 2014 Special Session",
            "start_date": "2014-02-11",
            "end_date": "2014-03-24",
        },
        {
            "_scraped_name": "June 2009 Special Session",
            "classification": "special",
            "identifier": "June 2009 Special Session",
            "name": "Jun 2009 Special Session",
            "start_date": "2009-06-27",
            "end_date": "2009-06-27",
        },
        {
            "_scraped_name": "October 2013 Special Session",
            "classification": "special",
            "identifier": "October 2013 Special Session",
            "name": "Oct 2013 Special Session",
            "start_date": "2013-10-15",
            "end_date": "2013-11-12",
        },
        {
            "_scraped_name": "September 2011 Special Session",
            "classification": "special",
            "identifier": "September 2011 Special Session",
            "name": "Sep 2011 Special Session",
            "start_date": "2011-10-25",
            "end_date": "2011-11-03",
        },
        {
            "identifier": "January 2017 Special Session",
            "classification": "special",
            "name": "January 2017 Special Session",
            "_scraped_name": "January 2017 Special Session",
            "start_date": "2017-01-05",
            "end_date": "2017-06-14",
        },
        {
            "identifier": "August 2017 Special Session",
            "classification": "special",
            "name": "August 2017 Special Session",
            "_scraped_name": "August 2017 Special Session",
            "start_date": "2017-08-01",
            "end_date": "2017-09-14",
        },
        {
            "_scraped_name": "2017 Regular Session",
            "classification": "primary",
            "identifier": "2017 Regular Session",
            "name": "2017-2018 Regular Session",
            "start_date": "2017-01-03",
            "end_date": "2018-05-09",
        },
        {
            "identifier": "January 2018 Special Session",
            "classification": "special",
            "name": "January 2018 Special Session",
            "_scraped_name": "January 2018 Special Session",
            "start_date": "2018-01-18",
            "end_date": "2018-02-27",
        },
        {
            "identifier": "March 2018 Special Session",
            "classification": "special",
            "name": "March 2018 Special Session",
            "_scraped_name": "March 2018 Special Session",
            "start_date": "2018-03-15",
            "end_date": "2018-03-29",
        },
        {
            "_scraped_name": "2019 Regular Session",
            "classification": "primary",
            "identifier": "2019",
            "name": "2019-2020 Regular Session",
            "start_date": "2019-01-07",
            "end_date": "2020-05-27",
        },
        {
            "_scraped_name": "2021 Regular Session",
            "classification": "primary",
            "identifier": "2021",
            "name": "2021-2022 Regular Session",
            "start_date": "2021-01-04",
            "end_date": "2022-05-27",
            "active": False,
        },
        {
            "_scraped_name": "January 2021 Special Session",
            "classification": "special",
            "identifier": "2021S1",
            "name": "January 2021 Special Session",
            "start_date": "2021-01-19",
            "end_date": "2021-02-21",
            "active": False,
        },
        {
            "_scraped_name": "2023 Regular Session",
            "classification": "primary",
            "identifier": "2023",
            "name": "2023-2024 Regular Session",
            "start_date": "2023-01-03",
            "end_date": "2024-05-25",
            "active": False,
        },
        {
            "_scraped_name": "September 2023 Special Session",
            "classification": "special",
            "identifier": "2023S1",
            "name": "September 2023 Special Session",
            "start_date": "2023-09-20",
            "end_date": "2023-09-22",
            "active": False,
        },
        {
            "_scraped_name": "2025 Regular Session",
            "classification": "primary",
            "identifier": "2025",
            "name": "2025-2026 Regular Session",
            "start_date": "2025-01-06",
            "end_date": "2026-05-25",
            "active": True,
        },
        {
            # OPEN-1377: the next regular session, switched off until it convenes and the data shows it.
            # BOTH DATES ARE UNCONFIRMED PLACEHOLDERS: no document in our repos gives them and no live read
            # of the legislature's site is allowed from the Mac. start_date follows the pattern of the
            # entries above (first Monday of January, or the next day when that is a holiday: 2019-01-07,
            # 2021-01-04, 2023-01-03 because Monday 2023-01-02 was the New Year holiday, 2025-01-06), so 2027-01-04. end_date is only an outer bound the
            # schema needs (the regular-session entries above end in late May of the second year). Replace
            # both from the legislature's own calendar when it is published.
            "_scraped_name": "2027 Regular Session",
            "classification": "primary",
            "identifier": "2027",
            "name": "2027-2028 Regular Session",
            "start_date": "2027-01-04",
            "end_date": "2028-12-31",
            "active": False,
        },
        {
            "_scraped_name": "May 2026 Special Session",
            "classification": "special",
            "identifier": "2026S1",
            "name": "May 2026 Special Session",
            "start_date": "2026-05-13",
            "end_date": "2026-05-25",
            "active": True,
        },
    ]
    ignored_scraped_sessions = [
        "January 2020 Special Session",
        "February 2015 Extraordinary Session",
        "2007 Regular Session",
        "April 2008 Special Session",
        "March 2008 Special Session",
        "December 2007 Special Session",
        "October 2007 Special Session",
        "January 2007 Special Session",
        "February 2006 Special Session",
        "2005 Regular Session",
        "January 2005 Special Session",
        "2003 Regular Session",
        "January 2003 Special Session",
        "2001 Regular Session",
        "May 2002 Special Session",
        "January 2002 Special Session",
        "May 2001 Special Session",
        "1999 Regular Session",
        "May 2000 Special Session",
        "October 1999 Special Session",
        "1997 Regular Session",
        "April 1998 Special Session",
        "1995 Regular Session",
        "January 1995 Special Session",
        "September 1995 Special Session",
    ]

    def get_session_list(self):
        user_agent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/93.0.4577.82 Safari/537.36"

        sessions = url_xpath(
            "https://docs.legis.wisconsin.gov/search",
            "//select[@name='sessionNumber']/option/text()",
            user_agent=user_agent,
        )
        return [session.strip(" -") for session in sessions]
