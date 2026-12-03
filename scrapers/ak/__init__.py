from datetime import date

from openstates.scrape import State
from utils import url_xpath

from .bills import AKBillScraper
from .events import AKEventScraper

settings = dict(SCRAPELIB_TIMEOUT=600)

# OPEN-1218: the 35th Legislature (2027-2028) is added before akleg.gov lists it, so check_session_list() does not fail on it
# (it failed Arizona, South Dakota, Arkansas and Texas the same way). The Legislature convenes on the third Tuesday of January: the
# 32nd, 33rd and 34th opened on 2021-01-19, 2023-01-17 and 2025-01-21, each the third Tuesday, and the third Tuesday of January 2027
# is the 19th. That is a pattern, NOT yet read from the legislature's 2027 calendar (https://akleg.gov/docs/pdf/CALENDS27.pdf, linked
# from its home page; a saved-page read is requested): replace the start if the calendar says otherwise. The 35th becomes the active
# session on its start date and the 34th stops being active then (the date-flip pattern of Texas, Indiana and Maryland); until then
# the 34th stays the only active session, so Alaska's first scrape (2026-12-06) runs on it.
SESSION_35_START = "2027-01-19"
SESSION_35_STARTED = date.today() >= date.fromisoformat(SESSION_35_START)


class Alaska(State):
    scrapers = {"bills": AKBillScraper, "events": AKEventScraper}
    legislative_sessions = [
        {
            "_scraped_name": "28th Legislature (2013-2014)",
            "classification": "primary",
            "identifier": "28",
            "name": "28th Legislature (2013-2014)",
            "start_date": "2013-01-15",
            "end_date": "2014-04-20",
        },
        {
            "_scraped_name": "29th Legislature (2015-2016)",
            "classification": "primary",
            "identifier": "29",
            "name": "29th Legislature (2015-2016)",
            "start_date": "2015-01-19",
            "end_date": "2016-05-18",
        },
        {
            "_scraped_name": "30th Legislature (2017-2018)",
            "classification": "primary",
            "identifier": "30",
            "name": "30th Legislature (2017-2018)",
            "start_date": "2017-01-16",
            "end_date": "2018-05-13",
        },
        {
            "_scraped_name": "31st Legislature (2019-2020)",
            "classification": "primary",
            "identifier": "31",
            "name": "31st Legislature (2019-2020)",
            "start_date": "2019-01-21",
            "end_date": "2020-05-20",
        },
        {
            "_scraped_name": "32nd Legislature (2021-2022)",
            "classification": "primary",
            "identifier": "32",
            "name": "32nd Legislature (2021-2022)",
            "start_date": "2021-01-19",
            # OPEN-1156: the second regular session adjourned 2022-05-18 (its 121st-day limit; the stored 2021-04-19 was the
            # first year's end). Sources: Ballotpedia's 2022 Alaska session page and news reports that it adjourned sine
            # die that Wednesday; the journal itself was not opened, and a special session after it is not ruled out
            # (none was found). Details on OPEN-1156.
            "end_date": "2022-05-18",
            "active": False,
        },
        {
            "_scraped_name": "33rd Legislature (2023-2024)",
            "classification": "primary",
            "identifier": "33",
            "name": "33rd Legislature (2023-2024)",
            "start_date": "2023-01-17",
            "end_date": "2024-05-15",
            "active": False,
        },
        {
            "_scraped_name": "34th Legislature (2025-2026)",
            "classification": "primary",
            "identifier": "34",
            "name": "34th Legislature (2025-2026)",
            "start_date": "2025-01-21",
            # OPEN-1156: the last adjournment of the Legislature, 2026-08-25: the 30th (last) day of the fourth special
            # session of 2026 (Jul 27 - Aug 25; the House Journal's final supplement of 2026-09-30 runs through that day).
            # Before it: the second regular session convened 2026-01-20 and adjourned 2026-05-20, the second special
            # session ran from 2026-05-21 and the third from 2026-06-20. Special sessions stay inside the Legislature's
            # window. The stored 2025-05-21 was the end of the first year only (the first regular session adjourned
            # 2025-05-20). Sources: https://www.akleg.gov/pdf/34/J/H2026-09-30.PDF (final supplement), the 2025-05-20 House
            # Journal https://www.akleg.gov/pdf/34/J/H2025-05-20.PDF, and Alaska Beacon / Anchorage Daily News reports of
            # 2025-05-20, 2026-05-20 and 2026-08-25; the full list is on OPEN-1156.
            "end_date": "2026-08-25",
            "active": not SESSION_35_STARTED,
        },
        {
            "_scraped_name": "35th Legislature (2027-2028)",
            "classification": "primary",
            "identifier": "35",
            "name": "35th Legislature (2027-2028)",
            # UNCONFIRMED start (see SESSION_35_START above).
            "start_date": SESSION_35_START,
            # UNCONFIRMED PLACEHOLDER end: the day before the 36th Legislature would convene (the third Tuesday of January 2029 is
            # the 16th). Not the 121-day limit of the first regular session (2027-05-19): a Legislature's entry runs to the end of
            # its second year, which is the mistake OPEN-1156 corrected for the 34th. Replace with the last adjournment of the
            # 35th when it is known.
            "end_date": "2029-01-15",
            "active": SESSION_35_STARTED,
        },
    ]
    ignored_scraped_sessions = [
        "27th Legislature (2011-2012)",
        "26th Legislature (2009-2010)",
        "25th Legislature (2007-2008)",
        "24th Legislature (2005-2006)",
        "23rd Legislature (2003-2004)",
        "22nd Legislature (2001-2002)",
        "21st Legislature (1999-2000)",
        "20th Legislature (1997-1998)",
        "19th Legislature (1995-1996)",
        "18th Legislature (1993-1994)",
    ]

    def get_session_list(self):
        return url_xpath(
            "https://www.akleg.gov/basis/Home/Archive",
            '//div[@id="fullpage"]//a[contains(@href, "/BillsandLaws/")]//text()',
        )
