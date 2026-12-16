from utils import scrapable_from, url_xpath
from openstates.scrape import State
from .bills import MSBillScraper
from .events import MSEventScraper

# OPEN-1456: the 2027 Regular Session becomes the scraped one on its first day, and the 2026 sessions
# stop being scraped the same day (only active sessions are walked, so without this the weekly run
# would keep re-walking the finished 2026 sessions and never read 2027). The start date is the
# legislature's own 2027 timetable (billstatus.ls.state.ms.us/htms/timetable2027.pdf, OPEN-1266):
# the regular session convenes Tuesday 2027-01-05. One constant drives the 2027 entry's start_date
# and all of the flags. Read once per run, when this module is imported.
SESSION_2027_START = "2027-01-05"
SESSION_2027_STARTED = scrapable_from(SESSION_2027_START)


class Mississippi(State):
    scrapers = {
        "bills": MSBillScraper,
        "events": MSEventScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2008 Regular Session",
            "classification": "primary",
            "identifier": "2008",
            "name": "2008 Regular Session",
            "start_date": "2008-01-08",
            "end_date": "2008-04-23",
        },
        {
            "_scraped_name": "2009 Regular Session",
            "classification": "primary",
            "identifier": "2009",
            "name": "2009 Regular Session",
            "start_date": "2009-01-06",
            "end_date": "2009-04-14",
        },
        {
            "_scraped_name": "2009 First Extraordinary Session",
            "classification": "special",
            "identifier": "20091E",
            "name": "2009, 1st Extraordinary Session",
            "start_date": "2009-05-07",
            "end_date": "2009-05-08",
        },
        {
            "_scraped_name": "2009 Second Extraordinary Session",
            "classification": "special",
            "identifier": "20092E",
            "name": "2009, 2nd Extraordinary Session",
            "start_date": "2009-06-28",
            "end_date": "2009-06-30",
        },
        {
            "_scraped_name": "2009 Third Extraordinary Session",
            "classification": "special",
            "identifier": "20093E",
            "name": "2009, 3rd Extraordinary Session",
            "start_date": "2009-07-10",
            # OPEN-759: no sine die on record, so the last day the chambers met (Ramon
            # 2026-11-22): every floor action is dated 07/10/2009 in the bill histories
            # (billstatus.ls.state.ms.us/20093E/pdf/history/) and the House calendar
            # (20093E/pdf/misc/h_cal.htm) calls it "1st LEGISLATIVE DAY JULY 10, 2009"
            "end_date": "2009-07-10",
        },
        {
            "_scraped_name": "2010 Regular Session",
            "classification": "primary",
            "identifier": "2010",
            "name": "2010 Regular Session",
            "start_date": "2010-01-05",
            "end_date": "2010-05-03",
        },
        {
            "_scraped_name": "2010 First Extraordinary Session",
            "classification": "special",
            "identifier": "20101E",
            "name": "2010, 1st Extraordinary Session",
            "start_date": "2010-04-22",
            # Last day anyone met: HB1 and SB2001 sat 04-22 to 04-23 (no sine die resolution
            # exists; 05-04 is only the day the Senate signed the enrolled bill). Source:
            # https://billstatus.ls.state.ms.us/20101E/pdf/history/HB/HB0001.xml
            "end_date": "2010-04-23",
        },
        {
            "_scraped_name": "2010 Second Extraordinary Session",
            "classification": "special",
            "identifier": "20102E",
            "name": "2010, 2nd Extraordinary Session",
            "start_date": "2010-08-27",
            "end_date": "2010-08-31",
        },
        {
            "_scraped_name": "2011 Regular Session",
            "classification": "primary",
            "identifier": "2011",
            "name": "2011 Regular Session",
            "start_date": "2011-01-04",
            "end_date": "2011-04-07",
        },
        {
            "_scraped_name": "2011 First Extraordinary Session",
            "classification": "special",
            "identifier": "20111E",
            "name": "2011, 1st Extraordinary Session",
            "start_date": "2011-09-02",
            "end_date": "2011-09-07",
        },
        {
            "_scraped_name": "2012 Regular Session",
            "classification": "primary",
            "identifier": "2012",
            "name": "2012 Regular Session",
            "start_date": "2012-01-03",
            "end_date": "2012-04-07",
        },
        {
            "_scraped_name": "2013 Regular Session",
            "classification": "primary",
            "identifier": "2013",
            "name": "2013 Regular Session",
            "start_date": "2013-01-08",
            "end_date": "2013-04-07",
        },
        {
            "_scraped_name": "2013 First Extraordinary Session",
            "classification": "special",
            "identifier": "20131E",
            "name": "2013 First Extraordinary Session",
            "start_date": "2013-04-26",
            "end_date": "2013-04-26",
        },
        {
            "_scraped_name": "2013 Second Extraordinary Session",
            "classification": "special",
            "identifier": "20132E",
            "name": "2013 Second Extraordinary Session",
            "start_date": "2013-06-27",
            "end_date": "2013-06-28",
        },
        {
            "_scraped_name": "2014 Regular Session",
            "classification": "primary",
            "identifier": "2014",
            "name": "2014 Regular Session",
            "start_date": "2014-01-07",
            "end_date": "2014-04-02",
        },
        {
            "_scraped_name": "2014 First Extraordinary Session",
            "classification": "special",
            "identifier": "20141E",
            "name": "2014 First Extraordinary Session",
            "start_date": "2014-04-02",
            "end_date": "2014-04-02",
        },
        {
            "_scraped_name": "2014 Second Extraordinary Session",
            "classification": "special",
            "identifier": "20142E",
            "name": "2014 Second Extraordinary Session",
            "start_date": "2014-05-08",
            "end_date": "2014-05-08",
        },
        {
            "_scraped_name": "2015 Regular Session",
            "classification": "primary",
            "identifier": "2015",
            "name": "2015 Regular Session",
            "start_date": "2015-01-06",
            "end_date": "2015-04-02",
        },
        {
            "_scraped_name": "2016 Regular Session",
            "classification": "primary",
            "identifier": "2016",
            "name": "2016 Regular Session",
            "start_date": "2016-01-05",
            "end_date": "2016-04-21",
        },
        {
            "_scraped_name": "2016 First Extraordinary Session",
            "classification": "special",
            "identifier": "20161E",
            "name": "2016 First Extraordinary Session",
            "start_date": "2016-02-04",
            "end_date": "2016-02-04",
        },
        {
            "_scraped_name": "2016 Second Extraordinary Session",
            "classification": "special",
            "identifier": "20162E",
            "name": "2016 Second Extraordinary Session",
            "start_date": "2016-06-28",
            "end_date": "2016-06-29",
        },
        {
            "_scraped_name": "2017 Regular Session",
            "classification": "primary",
            "identifier": "2017",
            "name": "2017 Regular Session",
            "start_date": "2017-01-03",
            "end_date": "2017-03-29",
        },
        {
            "_scraped_name": "2017 First Extraordinary Session",
            "classification": "special",
            "identifier": "20171E",
            "name": "2017 First Extraordinary Session",
            "start_date": "2017-06-05",
            "end_date": "2017-06-05",
        },
        {
            "_scraped_name": "2018 Regular Session",
            "classification": "primary",
            "identifier": "2018",
            "name": "2018 Regular Session",
            "start_date": "2018-01-02",
            "end_date": "2018-03-28",
        },
        {
            "_scraped_name": "2018 First Extraordinary Session",
            "classification": "special",
            "identifier": "20181E",
            "name": "2018 First Extraordinary Session",
            "start_date": "2018-08-23",
            "end_date": "2018-08-29",
        },
        {
            "_scraped_name": "2019 Regular Session",
            "classification": "primary",
            "identifier": "2019",
            "name": "2019 Regular Session",
            "start_date": "2019-01-08",
            "end_date": "2019-03-29",
        },
        {
            "_scraped_name": "2020 Regular Session",
            "classification": "primary",
            "identifier": "2020",
            "name": "2020 Regular Session",
            "start_date": "2020-01-07",
            "end_date": "2020-10-10",
        },
        {
            "_scraped_name": "2021 Regular Session",
            "classification": "primary",
            "identifier": "2021",
            "name": "2021 Regular Session",
            "start_date": "2021-01-05",
            "end_date": "2021-04-01",
            "active": False,
        },
        {
            "_scraped_name": "2022 Regular Session",
            "classification": "primary",
            "identifier": "2022",
            "name": "2022 Regular Session",
            "start_date": "2022-01-04",
            "end_date": "2022-04-05",
            "active": False,
        },
        {
            "_scraped_name": "2022 First Extraordinary Session",
            "classification": "special",
            "identifier": "20221E",
            "name": "2022 First Extraordinary Session",
            "start_date": "2022-11-02",
            "end_date": "2022-11-04",
            "active": False,
        },
        {
            "_scraped_name": "2023 Regular Session",
            "classification": "primary",
            "identifier": "2023",
            "name": "2023 Regular Session",
            "start_date": "2023-01-03",
            "end_date": "2023-04-02",
            "active": False,
        },
        {
            "_scraped_name": "2024 Regular Session",
            "classification": "primary",
            "identifier": "2024",
            "name": "2024 Regular Session",
            "start_date": "2024-01-02",
            "end_date": "2024-05-05",
            "active": False,
        },
        {
            "_scraped_name": "2024 First Extraordinary Session",
            "classification": "special",
            "identifier": "20241E",
            "name": "2024 First Extraordinary Session",
            # Called for Thursday 2024-01-18; the House adjourned sine die that afternoon. Source:
            # https://billstatus.ls.state.ms.us/2024/pdf/house_weekly_summary/Week_of_January_15_2024.pdf
            "start_date": "2024-01-18",
            "end_date": "2024-01-18",
            "active": False,
        },
        {
            "_scraped_name": "2024 Second Extraordinary Session",
            "classification": "special",
            "identifier": "20242E",
            "name": "2024 Second Extraordinary Session",
            # Called for Thursday 2024-01-25; the House adjourned sine die that afternoon. Source:
            # https://billstatus.ls.state.ms.us/2024/pdf/house_weekly_summary/Week_of_January_22_2024.pdf
            "start_date": "2024-01-25",
            "end_date": "2024-01-25",
            "active": False,
        },
        {
            "_scraped_name": "2025 Regular Session",
            "classification": "primary",
            "identifier": "2025",
            "name": "2025 Regular Session",
            "start_date": "2025-01-07",
            "end_date": "2025-04-06",
            "active": False,
        },
        {
            "_scraped_name": "2025 First Extraordinary Session",
            "classification": "special",
            "identifier": "20251E",
            "name": "2025 First Extraordinary Session",
            "start_date": "2025-05-28",
            # TODO: real end date
            "end_date": "2025-06-06",
            "active": False,
        },
        {
            "_scraped_name": "2026 Regular Session",
            "classification": "primary",
            "identifier": "2026",
            "name": "2026 Regular Session",
            "start_date": "2026-01-06",
            "end_date": "2026-04-15",
            "active": not SESSION_2027_STARTED,
        },
        {
            "_scraped_name": "2026 First Extraordinary Session",
            "classification": "special",
            "identifier": "20261E",
            "name": "2026 1st Extraordinary Session",
            # OPEN-792: convened 07-15 under the Governor's call issued 07-14
            "start_date": "2026-07-15",
            "end_date": "2026-07-17",
            "active": not SESSION_2027_STARTED,
        },
        # OPEN-1266: the 2026 Second Extraordinary Session (billstatus.ls.state.ms.us/20262E): its first Daily Action Report is
        # 12/02/2026 (the House calendar of 12/03 is the "2nd CALENDAR DAY", the Senate's of 12/04 the "3rd").
        # OPEN-669: the end is 2026-12-04: no adjournment date stated; last day of chamber activity (the 20093E rule, OPEN-759: the
        # last day the chambers met). Read on the legislature's own pages by Onboard New States, 2026-12-16 04:39-04:40Z
        # (billstatus.lbo.ms.gov/sessions/20262E/daily-actions, and ?date=2026-12-04): actions or attendance on Dec 2, 3 and 4 (a
        # Senate roll of 44 on Dec 4; HB 1 and SB 2001 "Returned For Enrolling", "Enrolled Bill Signed"); Dec 5 "No actions or
        # attendance". Note: ddp-agents notes-for-ramon/session-dates-page-checks-20261216.md, item 5.
        {
            "_scraped_name": "2026 Second Extraordinary Session",
            "classification": "special",
            "identifier": "20262E",
            "name": "2026 Second Extraordinary Session",
            "start_date": "2026-12-02",
            "end_date": "2026-12-04",  # no adjournment date stated; last day of chamber activity
            "active": not SESSION_2027_STARTED,
        },
        # OPEN-1486: the 2026 Third Extraordinary Session (billstatus.ls.state.ms.us/20263E, read once by State
        # Specific Handling): two measures, House JR 1 and Senate JR 201 (reapportionment), first actions 12/09/2026, both
        # adopted-stage actions that day. Start date = that first day. end_date provisional: the last day with a report so far,
        # the 20093E rule (OPEN-759) as for 20262E above; update when the legislature adjourns (OPEN-1486).
        {
            "_scraped_name": "2026 Third Extraordinary Session",
            "classification": "special",
            "identifier": "20263E",
            "name": "2026 Third Extraordinary Session",
            "start_date": "2026-12-09",
            "end_date": "2026-12-09",  # provisional: last day with a report so far (12/09)
            "active": not SESSION_2027_STARTED,
        },
        # OPEN-1266: the legislature's own 2027 timetable (billstatus.ls.state.ms.us/htms/timetable2027.pdf, read 2026-12-03 by
        # Onboard New States): the regular session convenes Tuesday 2027-01-05 and "90th day Sun Apr 4 SINE DIE".
        {
            "_scraped_name": "2027 Regular Session",
            "classification": "primary",
            "identifier": "2027",
            "name": "2027 Regular Session",
            "start_date": SESSION_2027_START,
            "end_date": "2027-04-04",  # sine die (the 90th day)
            "active": SESSION_2027_STARTED,  # off until the start date, then on (the 2026 sessions go off)
        },
    ]
    ignored_scraped_sessions = [
        "2022 Extraordinary Session",
        "2008 First Extraordinary Session",
        "2007 Regular Session",
        "2007 First Extraordinary Session",
        "2006 Regular Session",
        "2006 First Extraordinary Session",
        "2006 Second Extraordinary Session",
        "2005 Regular Session",
        "2005 First Extraordinary Session",
        "2005 Second Extraordinary Session",
        "2005 Third Extraordinary Session",
        "2005 Fourth Extraordinary Session",
        "2005 Fifth Extraordinary Session",
        "2004 Regular Session",
        "2004 First Extraordinary Session",
        "2004 Second Extraordinary Session",
        "2004 Third Extraordinary Session",
        "2003 Regular Session",
        "2002 Regular Session",
        "2002 First Extraordinary Session",
        "2002 Second Extraordinary Session",
        "2002 Third Extraordinary Session",
        "2001 Regular Session",
        "2001 First Extraordinary Session",
        "2001 Second Extraordinary Session",
        "2000 Regular Session",
        "2000 First Extraordinary Session",
        "2000 Second Extraordinary Session",
        "2000 Third Extraordinary Session",
        "1999 Regular Session",
        "1998 Regular Session",
        "1997 Regular Session",
    ]

    def get_session_list(self):
        return url_xpath("http://billstatus.ls.state.ms.us/sessions.htm", "//a/text()")
