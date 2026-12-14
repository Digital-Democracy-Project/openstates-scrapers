from utils import scrapable_from

from .bills import SCBillScraper
from .events import SCEventScraper
from openstates.scrape import State
import requests
import lxml.html

settings = {"SCRAPELIB_RPM": 30}

# OPEN-1009: the legislature's session list (billsearch.php) has offered "127 - (2027-2028)" since
# before 2026-11-29. As with Arizona's and New Mexico's 2027 sessions, 127 becomes the active
# session on its start date and 126 stops being active then (OPEN-1691: 127 is active before that,
# see below). Read once per run.
# UNCONFIRMED: no legislature page we hold gives 127's dates. The start is the second Tuesday of
# January (the rule behind 2025-01-14, 2023-01-10, 2021-01-12), and the end is the second Thursday
# of May (the rule behind 2025-05-08); a single read of the 2027 session calendar on
# scstatehouse.gov would confirm both.
# OPEN-1691: the 127th's row is active now, not from its start date: scstatehouse.gov/sessphp/prefil27.php already
# lists about 677 pre-filed bills (House batch dated 2026-12-11, H.3002 to H.3678; OPEN-1095 comment 33429) and a run
# reads only active sessions. Same as Texas (OPEN-1464): start_date and end_date stay the scheduled ones; 126 stays
# active until the start date (SESSION_127_STARTED below), then goes off.
SESSION_127_START = "2027-01-12"
SESSION_127_STARTED = scrapable_from(SESSION_127_START)


class SouthCarolina(State):
    scrapers = {
        "bills": SCBillScraper,
        "events": SCEventScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "119 - (2011-2012)",
            "classification": "primary",
            "identifier": "119",
            "name": "2011-2012 Regular Session",
            "start_date": "2011-01-11",
            "end_date": "2012-06-02",
        },
        {
            "_scraped_name": "120 - (2013-2014)",
            "classification": "primary",
            "identifier": "2013-2014",
            "name": "2013-2014 Regular Session",
            "start_date": "2013-01-08",
            "end_date": "2014-06-06",
        },
        {
            "_scraped_name": "121 - (2015-2016)",
            "classification": "primary",
            "identifier": "2015-2016",
            "name": "2015-2016 Regular Session",
            "start_date": "2015-01-13",
            "end_date": "2016-06-02",
        },
        {
            "_scraped_name": "122 - (2017-2018)",
            "classification": "primary",
            "identifier": "2017-2018",
            "name": "2017-2018 Regular Session",
            "start_date": "2017-01-10",
            "end_date": "2018-05-10",
        },
        {
            "_scraped_name": "123 - (2019-2020)",
            "classification": "primary",
            "identifier": "2019-2020",
            "name": "2019-2020 Regular Session",
            "start_date": "2019-01-08",
            "end_date": "2020-06-25",
        },
        {
            "_scraped_name": "124 - (2021-2022)",
            "classification": "primary",
            "identifier": "2021-2022",
            "name": "2021-2022 Regular Session",
            "start_date": "2021-01-12",
            "end_date": "2022-05-12",
            "active": False,
        },
        {
            "_scraped_name": "125 - (2023-2024)",
            "classification": "primary",
            "identifier": "2023-2024",
            "name": "2023-2024 Regular Session",
            "start_date": "2023-01-10",
            "end_date": "2024-05-09",
            "active": False,
        },
        {
            "_scraped_name": "126 - (2025-2026)",
            "classification": "primary",
            "identifier": "2025-2026",
            "name": "2025-2026 Regular Session",
            "start_date": "2025-01-14",
            "end_date": "2025-05-08",
            "active": not SESSION_127_STARTED,
        },
        {
            "_scraped_name": "127 - (2027-2028)",
            "classification": "primary",
            "identifier": "2027-2028",
            "name": "2027-2028 Regular Session",
            # UNCONFIRMED start and end (see SESSION_127_START above)
            "start_date": SESSION_127_START,
            "end_date": "2027-05-13",
            "active": True,  # OPEN-1691: pre-filed bills are listed; scrape them before 2027-01-12
        },
    ]
    ignored_scraped_sessions = [
        "118 - (2009-2010)",
        "117 - (2007-2008)",
        "116 - (2005-2006)",
        "115 - (2003-2004)",
        "114 - (2001-2002)",
        "113 - (1999-2000)",
        "112 - (1997-1998)",
        "111 - (1995-1996)",
        "110 - (1993-1994)",
        "109 - (1991-1992)",
        "108 - (1989-1990)",
        "107 - (1987-1988)",
        "106 - (1985-1986)",
        "105 - (1983-1984)",
        "104 - (1981-1982)",
        "103 - (1979-1980)",
        "102 - (1977-1978)",
        "101 - (1975-1976)",
    ]

    def get_session_list(self):
        """Get session list from billsearch page using xpath"""
        url = "https://www.scstatehouse.gov/billsearch.php"
        path = "//select[@id='session']/option/text()"
        doc = lxml.html.fromstring(requests.get(url).text)
        return doc.xpath(path)
