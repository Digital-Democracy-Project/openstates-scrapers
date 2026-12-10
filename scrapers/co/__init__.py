from utils import scrapable_from, url_xpath
from openstates.scrape import State
from .bills import COBillScraper
from .events import COEventScraper

# OPEN-1455: the 2027 Regular Session (first regular session of the 76th General Assembly) is added
# before leg.colorado.gov lists it, so the session check cannot fail a scrape. The first day is
# January 11, 2027 (Monday), set by joint resolution HJR26-1031 "2027 Session Convening Date &
# Deadlines" (adopted 2026-05-13, leg.colorado.gov/bills/HJR26-1031) and shown as "January 11
# (Monday), General Assembly Convenes, 1st Day" in the Legislative Council Staff's Deadline Schedule
# for the 2027 Colorado General Assembly (content.leg.colorado.gov/sites/default/files/
# deadline-schedule2027-accessible.pdf, dated 2026-08-25). The constitutional default (second
# Wednesday of January, 2027-01-13) is NOT the date. The end date is a PLACEHOLDER: the same
# schedule's 120th legislative day, 2027-05-10 (the constitution limits a session to 120 calendar
# days); replace it with the real sine die date after adjournment. Read once per run.
SESSION_2027_START = "2027-01-11"
SESSION_2027_STARTED = scrapable_from(SESSION_2027_START)


class Colorado(State):
    scrapers = {
        "bills": COBillScraper,
        "events": COEventScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2011 Regular Session",
            "classification": "primary",
            "identifier": "2011A",
            "name": "2011 Regular Session",
            "start_date": "2011-01-26",
            "end_date": "2011-05-11",
        },
        {
            "_scraped_name": "2012 Regular Session",
            "classification": "primary",
            "identifier": "2012A",
            "name": "2012 Regular Session",
            "start_date": "2012-01-11",
            "end_date": "2012-05-09",
        },
        {
            "_scraped_name": "2012 First Extraordinary Session",
            "classification": "special",
            "identifier": "2012B",
            "name": "2012 First Extraordinary Session",
            "start_date": "2012-05-14",
            "end_date": "2012-05-16",
        },
        {
            "_scraped_name": "2013 Regular/Special Session",
            "classification": "primary",
            "identifier": "2013A",
            "name": "2013 Regular Session",
            "start_date": "2013-01-09",
            "end_date": "2013-05-09",
        },
        {
            "_scraped_name": "2014 Legislative Session",
            "classification": "primary",
            "identifier": "2014A",
            "name": "2014 Regular Session",
            "start_date": "2014-01-08",
            "end_date": "2014-05-07",
        },
        {
            "_scraped_name": "2015 Legislative Session",
            "classification": "primary",
            "identifier": "2015A",
            "name": "2015 Regular Session",
            "start_date": "2015-01-07",
            "end_date": "2015-05-06",
        },
        {
            "_scraped_name": "2016 Legislative Session",
            "classification": "primary",
            "identifier": "2016A",
            "name": "2016 Regular Session",
            "start_date": "2016-01-13",
            "end_date": "2016-05-11",
        },
        {
            "_scraped_name": "2017 Regular Session",
            "classification": "primary",
            "identifier": "2017A",
            "name": "2017 Regular Session",
            "start_date": "2017-01-11",
            "end_date": "2017-05-10",
        },
        {
            "_scraped_name": "8017 First Extraordinary Session",
            "classification": "special",
            "identifier": "2017B",
            "name": "2017 First Extraordinary Session",
            "start_date": "2017-10-02",
            "end_date": "2017-10-04",
        },
        {
            "_scraped_name": "2018 Regular Session",
            "classification": "primary",
            "identifier": "2018A",
            "name": "2018 Regular Session",
            "start_date": "2018-01-10",
            "end_date": "2018-05-09",
        },
        {
            "_scraped_name": "2019 Regular Session",
            "classification": "primary",
            "identifier": "2019A",
            "name": "2019 Regular Session",
            "start_date": "2019-01-04",
            "end_date": "2019-05-03",
        },
        {
            "_scraped_name": "2020 Regular Session",
            "classification": "primary",
            "identifier": "2020A",
            "name": "2020 Regular Session",
            "start_date": "2020-01-08",
            "end_date": "2020-06-15",
        },
        {
            "_scraped_name": "2020 First Extraordinary Session",
            "classification": "special",
            "identifier": "2020B",
            "name": "2020 First Extraordinary Session",
            "start_date": "2020-11-30",
            "end_date": "2020-12-02",
        },
        {
            "_scraped_name": "2021 Regular Session",
            "classification": "primary",
            "identifier": "2021A",
            "name": "2021 Regular Session",
            "start_date": "2021-01-13",
            # OPEN-1177: the 73rd General Assembly's first regular session ended in June 2021 (the Senate's final
            # status sheet, "FIRST REGULAR SESSION - June, 2021"); the 2022 in the old row was a year typo.
            "end_date": "2021-06-08",
            "active": False,
        },
        {
            "_scraped_name": "2022 Regular Session",
            "classification": "primary",
            "identifier": "2022A",
            "name": "2022 Regular Session",
            "start_date": "2022-01-12",
            "end_date": "2022-05-11",
            "active": False,
        },
        {
            "_scraped_name": "2023 Regular Session",
            "classification": "primary",
            "identifier": "2023A",
            "name": "2023 Regular Session",
            "start_date": "2023-01-09",
            "end_date": "2023-05-06",
            "active": False,
        },
        {
            "_scraped_name": "2023 Extraordinary Session",
            "classification": "special",
            "identifier": "2023B",
            "name": "2023 First Extraordinary Session",
            # OPEN-1177: Senate Journal, 1st Legislative Day Friday 2023-11-17; adjourned sine die Monday 2023-11-20.
            "start_date": "2023-11-17",
            "end_date": "2023-11-20",
            "active": False,
        },
        {
            "_scraped_name": "2024 Regular Session",
            "classification": "primary",
            "identifier": "2024A",
            "name": "2024 Regular Session",
            "start_date": "2024-01-10",
            "end_date": "2024-05-08",
            "active": False,
        },
        {
            "_scraped_name": "2024 Extraordinary Session",
            "classification": "special",
            "identifier": "2024B",
            # OPEN-1177: the Senate Journal calls it the Second Extraordinary Session of the 74th General Assembly (the 2023
            # one was the First); 1st Legislative Day Monday 2024-08-26, adjourned sine die Thursday 2024-08-29.
            "name": "2024 Second Extraordinary Session",
            "start_date": "2024-08-26",
            "end_date": "2024-08-29",
            "active": False,
        },
        {
            "_scraped_name": "2025 Regular Session",
            "classification": "primary",
            "identifier": "2025A",
            "name": "2025 Regular Session",
            "start_date": "2025-01-08",
            "end_date": "2025-05-07",
            "active": False,
        },
        {
            "_scraped_name": "2025 Extraordinary Session",
            "classification": "special",
            "identifier": "2025B",
            "name": "2025 First Extraordinary Session",
            # OPEN-1177: Senate Journal, 1st Legislative Day Thursday 2025-08-21 (six legislative days); adjourned
            # sine die Tuesday 2025-08-26.
            "start_date": "2025-08-21",
            "end_date": "2025-08-26",
            "active": False,
        },
        {
            "_scraped_name": "2026 Regular Session",
            "classification": "primary",
            "identifier": "2026A",
            "name": "2026 Regular Session",
            "start_date": "2026-01-14",
            "end_date": "2026-05-13",
            "active": not SESSION_2027_STARTED,
        },
        {
            "_scraped_name": "2027 Regular Session",
            "classification": "primary",
            "identifier": "2027A",
            "name": "2027 Regular Session",
            "start_date": SESSION_2027_START,
            # placeholder: the 120th legislative day (see the note above)
            "end_date": "2027-05-10",
            "active": SESSION_2027_STARTED,
        },
    ]
    ignored_scraped_sessions = [
        "2020 Extraordinary Session",
        "2017 Extraordinary Session",
        "- All -",
        "2016 Regular Session",
    ]

    def get_session_list(self):
        tags = url_xpath(
            "https://leg.colorado.gov/bills/bill-search",
            "//div[@id='session-filters-list']//span[contains(@class,'search-filter-label')]/text()",
        )
        return [tag for tag in tags if tag != "- Any -"]
