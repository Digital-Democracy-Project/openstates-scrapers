import datetime
from openstates.scrape import State
from .bills import NHBillScraper
from .events import NHEventScraper

# OPEN-1101 had the 2027 session become the active (scraped) one on its start date. OPEN-1030, Ramon 2026-12-16:
# "we need to switch on now and start collecting pre-filed bills ... the same for New Hampshire", so 2027 is ON NOW
# and, because one flag drives both rows, 2026 is off from the same run (NH's bulk dump holds only 2027 rows since
# 2026-12-16, so a 2026 scrape returns no bills). The flag only; start_date, end_date and classification below are
# untouched (they keep deciding "current" in api-v3). The dates are as the scraper had them, not re-confirmed against the
# legislature (no live read from the Mac, Ramon 2026-11-30). NH bans scraping 6am to 9pm Eastern
# (NHBillScraper.scrape warns): a run for 2027 must stay inside that window, unchanged here.
SESSION_2027_START = "2027-01-06"
SESSION_2027_STARTED = True


# OPEN-1395: gc.nh.gov answered the first 63 requests at the platform's 60 a minute (1.0 s apart), then dropped
# every later connection without a status (probe v153, OPEN-1030 comment 28971). 30 a minute (2 s apart) is the
# candidate fix, unproven until a probe: it is half the platform default, not a measured limit. The pace comes
# from openstates-core's SCRAPELIB_RPM (60); `os-update` applies this dict for the run (the way Wisconsin,
# South Carolina, Virginia and Vermont set theirs), so it reaches both the bill and the event scraper.
settings = {"SCRAPELIB_RPM": 30}


class NewHampshire(State):
    # OPEN-1306: the legislature's own site is gc.nh.gov; the core metadata still says
    # http://gencourt.state.nh.us, which now 301s there. The page probe only allows this host.
    url = "https://gc.nh.gov"

    scrapers = {
        "bills": NHBillScraper,
        "events": NHEventScraper,
    }
    legislative_sessions = [
        {
            "identifier": "2011",
            "classification": "primary",
            "name": "2011 Regular Session",
            "start_date": "2011-01-06",
            "end_date": "2011-07-01",
        },
        {
            "identifier": "2012",
            "classification": "primary",
            "name": "2012 Regular Session",
            "start_date": "2012-01-04",
            "end_date": "2012-06-27",
        },
        {
            "identifier": "2013",
            "classification": "primary",
            "name": "2013 Regular Session",
            "start_date": "2013-01-02",
            "end_date": "2013-07-01",
        },
        {
            "identifier": "2014",
            "classification": "primary",
            "name": "2014 Regular Session",
            "start_date": "2014-01-08",
            "end_date": "2014-06-13",
        },
        {
            "identifier": "2015",
            "classification": "primary",
            "name": "2015 Regular Session",
            "start_date": "2015-01-07",
            "end_date": "2015-07-01",
        },
        {
            "identifier": "2016",
            "classification": "primary",
            "name": "2016 Regular Session",
            "start_date": "2016-01-06",
            "end_date": "2016-06-01",
        },
        {
            "identifier": "2017",
            "classification": "primary",
            "name": "2017 Regular Session",
            "start_date": "2017-01-04",
            "end_date": "2017-06-22",
        },
        {
            "identifier": "2018",
            "classification": "primary",
            "name": "2018 Regular Session",
            "start_date": "2018-01-03",
            "end_date": "2018-06-30",
        },
        {
            "identifier": "2019",
            "classification": "primary",
            "name": "2019 Regular Session",
            "start_date": "2019-01-02",
            "end_date": "2019-06-30",
        },
        {
            "identifier": "2020",
            "classification": "primary",
            "name": "2020 Regular Session",
            "start_date": "2020-01-08",
            "end_date": "2020-06-30",
        },
        {
            "identifier": "2021",
            "classification": "primary",
            "name": "2021 Regular Session",
            "start_date": "2021-01-06",
            "end_date": "2021-06-24",
            "active": False,
        },
        {
            "identifier": "2022",
            "classification": "primary",
            "name": "2022 Regular Session",
            "start_date": "2022-01-05",
            "end_date": "2022-05-26",
            "active": False,
        },
        {
            "identifier": "2023",
            "classification": "primary",
            "name": "2023 Regular Session",
            "start_date": "2023-01-04",
            "end_date": "2023-06-30",
            "active": False,
        },
        {
            "identifier": "2024",
            "classification": "primary",
            "name": "2024 Regular Session",
            "start_date": "2024-01-03",
            "end_date": "2024-06-28",
            "active": False,
        },
        {
            "identifier": "2025",
            "classification": "primary",
            "name": "2025 Regular Session",
            "start_date": "2025-01-08",
            "end_date": "2025-06-30",
            "active": False,
        },
        {
            "identifier": "2026",
            "classification": "primary",
            "name": "2026 Regular Session",
            "start_date": "2026-01-08",
            "end_date": "2026-06-30",
            # OPEN-1101 (Ramon 2026-12-07: "Flip 2026 off, like the others"): 2026 stops being active on the
            # same day 2027 starts, the AR, AZ, SD pattern. One constant drives both flags, so there is
            # always exactly one active session and never a gap or an overlap.
            "active": not SESSION_2027_STARTED,
        },
        {
            "identifier": "2027",
            "classification": "primary",
            "name": "2027 Regular Session",
            "start_date": SESSION_2027_START,
            "end_date": "2027-06-30",
            "active": SESSION_2027_STARTED,
        },
    ]
    ignored_scraped_sessions = [
        "2013 Session",
        "2017 Session Bill Status Tables Link.txt",
    ]

    def get_session_list(self):
        # no session list on the site, just every year -- hack to force us to add new year.
        # OPEN-1101: checked against openstates-core check_session_list: only a session reported here
        # that is missing from legislative_sessions aborts the run, so the current year (2026 now, 2027
        # from 2027-01-01, both listed) passes; 2028 aborts on purpose until a row is added.
        return [str(datetime.datetime.now(datetime.timezone.utc).year)]
