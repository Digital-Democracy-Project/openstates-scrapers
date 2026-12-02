from datetime import date

from utils import url_xpath
from openstates.scrape import State
from .bills import MDBillScraper
from .events import MDEventScraper
from .votes import MDVoteScraper


# OPEN-1098: the 2027 session is scraped from its start date (the date-flip pattern of Arkansas, South
# Dakota and the other 2027 entries). 2027-01-13 is DERIVED, not read from a calendar page: Md.
# Constitution Art. III, Sec. 14 (the second Wednesday of January, 90 days; pinned by
# tests/test_md_sessions.py), as the 2026 dates were; confirm from the legislature's 2027 calendar.
# The 2026 session and 2026s1 are NOT switched off on that date (Ramon, 2026-11-30: "Keep 2026 on
# until the veto window ends"): a veto override voted in January 2027 on a 2026 bill is recorded
# against 2026 (votes.py scrape_special_session_overrides, OPEN-718). The legislature gives no page
# dating the veto window (prod reads 2354ee9, 5daf4ab, 1be7170), so there is no off-switch date yet:
# set a dated one here only from a legislature source. No pre-filing code exists for Maryland and
# the site lists no 2027 bills before the start.
SESSION_2027_START = "2027-01-13"
SESSION_2027_STARTED = date.today() >= date.fromisoformat(SESSION_2027_START)


class Maryland(State):
    scrapers = {
        "bills": MDBillScraper,
        "events": MDEventScraper,
        "votes": MDVoteScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2007 Regular Session",
            "classification": "primary",
            "identifier": "2007",
            "name": "2007 Regular Session",
            "start_date": "2007-01-10",
            "end_date": "2007-04-10",
        },
        {
            "_scraped_name": "2007 Special Session 1",
            "classification": "special",
            "identifier": "2007s1",
            "name": "2007, 1st Special Session",
            "start_date": "2007-10-29",
            "end_date": "2007-11-19",
        },
        {
            "_scraped_name": "2008 Regular Session",
            "classification": "primary",
            "identifier": "2008",
            "name": "2008 Regular Session",
            "start_date": "2008-01-09",
            "end_date": "2008-04-07",
        },
        {
            "_scraped_name": "2009 Regular Session",
            "classification": "primary",
            "identifier": "2009",
            "name": "2009 Regular Session",
            "start_date": "2009-01-14",
            "end_date": "2009-04-13",
        },
        {
            "_scraped_name": "2010 Regular Session",
            "classification": "primary",
            "identifier": "2010",
            "name": "2010 Regular Session",
            "start_date": "2010-01-13",
            "end_date": "2010-04-12",
        },
        {
            "_scraped_name": "2011 Regular Session",
            "classification": "primary",
            "identifier": "2011",
            "name": "2011 Regular Session",
            "start_date": "2011-01-12",
            "end_date": "2011-04-12",
        },
        {
            "_scraped_name": "2011 Special Session 1",
            "classification": "special",
            "identifier": "2011s1",
            "name": "2011, 1st Special Session",
            "start_date": "2011-10-17",
            "end_date": "2012-10-20",
        },
        {
            "_scraped_name": "2012 Regular Session",
            "classification": "primary",
            "identifier": "2012",
            "name": "2012 Regular Session",
            "start_date": "2012-01-11",
            "end_date": "2012-04-09",
        },
        {
            "_scraped_name": "2012 Special Session 1",
            "classification": "special",
            "identifier": "2012s1",
            "name": "2012, 1st Special Session",
            "start_date": "2012-05-14",
            "end_date": "2012-05-16",
        },
        {
            "_scraped_name": "2012 Special Session 2",
            "classification": "special",
            "identifier": "2012s2",
            "name": "2012, 2nd Special Session",
            "start_date": "2012-08-09",
            "end_date": "2012-08-15",
        },
        {
            "_scraped_name": "2013 Regular Session",
            "classification": "primary",
            "identifier": "2013",
            "name": "2013 Regular Session",
            "start_date": "2013-01-09",
            "end_date": "2013-04-08",
        },
        {
            "_scraped_name": "2014 Regular Session",
            "classification": "primary",
            "identifier": "2014",
            "name": "2014 Regular Session",
            "start_date": "2014-01-08",
            "end_date": "2014-04-07",
        },
        {
            "_scraped_name": "2015 Regular Session",
            "classification": "primary",
            "identifier": "2015",
            "name": "2015 Regular Session",
            "start_date": "2015-01-14",
            "end_date": "2015-04-13",
        },
        {
            "_scraped_name": "2016 Regular Session",
            "classification": "primary",
            "identifier": "2016",
            "name": "2016 Regular Session",
            "start_date": "2016-01-13",
            "end_date": "2016-04-11",
        },
        {
            "_scraped_name": "2017 Regular Session",
            "classification": "primary",
            "identifier": "2017",
            "name": "2017 Regular Session",
            "start_date": "2017-01-11",
            "end_date": "2017-04-10",
        },
        {
            "_scraped_name": "2018 Regular Session",
            "classification": "primary",
            "identifier": "2018",
            "name": "2018 Regular Session",
            "start_date": "2018-01-10",
            "end_date": "2018-04-09",
        },
        {
            "_scraped_name": "2019 Regular Session",
            "classification": "primary",
            "identifier": "2019",
            "name": "2019 Regular Session",
            "start_date": "2019-01-09",
            "end_date": "2019-04-08",
        },
        {
            "_scraped_name": "2020 Regular Session",
            "classification": "primary",
            "identifier": "2020",
            "name": "2020 Regular Session",
            "start_date": "2020-01-08",
            "end_date": "2020-03-18",
        },
        {
            "_scraped_name": "2021 Regular Session",
            "classification": "primary",
            "identifier": "2021",
            "name": "2021 Regular Session",
            "start_date": "2021-01-13",
            "end_date": "2021-04-12",
        },
        {
            "_scraped_name": "2021 Special Session",
            "classification": "special",
            "identifier": "2021s1",
            "name": "2021, 1st Special Session",
            "start_date": "2021-12-06",
            "end_date": "2021-12-09",
        },
        {
            "_scraped_name": "2022 Regular Session",
            "classification": "primary",
            "identifier": "2022",
            "name": "2022 Regular Session",
            "start_date": "2022-01-12",
            "end_date": "2022-04-11",
            "active": False,
        },
        {
            "_scraped_name": "2023 Regular Session",
            "classification": "primary",
            "identifier": "2023",
            "name": "2023 Regular Session",
            "start_date": "2023-01-11",
            "end_date": "2023-04-10",
            "active": False,
        },
        {
            "_scraped_name": "2024 Regular Session",
            "classification": "primary",
            "identifier": "2024",
            "name": "2024 Regular Session",
            "start_date": "2024-01-10",
            "end_date": "2024-04-08",
            "active": False,
        },
        {
            "_scraped_name": "2025 Regular Session",
            "classification": "primary",
            "identifier": "2025",
            "name": "2025 Regular Session",
            "start_date": "2025-01-08",
            "end_date": "2025-04-07",
            "active": False,
        },
        {
            "_scraped_name": "2026 Regular Session",
            "classification": "primary",
            "identifier": "2026",
            "name": "2026 Regular Session",
            "start_date": "2026-01-14",
            "end_date": "2026-04-13",
            "active": True,
        },
        {
            # OPEN-742: mgaleg.maryland.gov's 2026s1 floor actions: both chambers sat on
            # August 3 and 4, 2026 and adjourned sine die on August 4 (House Proceedings 72-A,
            # Senate 68-A); the Governor signed its bills on August 5, after it ended
            "_scraped_name": "2026 Special Session",
            "classification": "special",
            "identifier": "2026s1",
            "name": "2026, 1st Special Session",
            "start_date": "2026-08-03",
            "end_date": "2026-08-04",
            "active": True,
        },
        {
            # OPEN-742: on the site's session menu since November 2026, no bills yet. Dates
            # from Md. Constitution Art. III, Sec. 14: from the second Wednesday of January,
            # for 90 days (the rule gives the dates above from 2012 on, except 2020's, which
            # ended early)
            "_scraped_name": "2027 Regular Session",
            "classification": "primary",
            "identifier": "2027",
            "name": "2027 Regular Session",
            "start_date": SESSION_2027_START,
            "end_date": "2027-04-12",
            "active": SESSION_2027_STARTED,
        },
    ]
    ignored_scraped_sessions = [
        "1996 Regular Session",
        "1997 Regular Session",
        "1998 Regular Session",
        "1999 Regular Session",
        "2000 Regular Session",
        "2001 Regular Session",
        "2002 Regular Session",
        "2003 Regular Session",
        "2004 Regular Session",
        "2004 Special Session 1",
        "2005 Regular Session",
        "2006 Regular Session",
        "2006 Special Session 1",
        # OPEN-742: no bills of its own (both chambers' bill lists are empty). Its roll calls
        # (December 16, 2025) are veto overrides of 2025 bills, which the 2025 run records
        # (votes.py, scrape_special_session_overrides), and calls on no bill: a 2025s1 run
        # would record nothing (OPEN-718 census)
        "2025 Special Session",
    ]

    def get_session_list(self):
        return url_xpath(
            "http://mgaleg.maryland.gov/mgawebsite/Search/Legislation",
            '//select[@id="valueSessions"]/option/text()',
        )
