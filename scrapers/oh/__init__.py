from utils import url_xpath
from openstates.scrape import State
from .bills import OHBillScraper

from .events import OHEventScraper


class Ohio(State):
    scrapers = {
        "events": OHEventScraper,
        "bills": OHBillScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "131st (2015-2016)",
            "classification": "primary",
            "identifier": "131",
            "name": "131st Legislature (2015-2016)",
            "start_date": "2015-01-05",
            "end_date": "2016-12-31",
        },
        {
            "_scraped_name": "132nd (2017-2018)",
            "classification": "primary",
            "identifier": "132",
            "name": "132st Legislature (2017-2018)",
            "start_date": "2017-01-03",
            "end_date": "2018-12-31",
        },
        {
            "_scraped_name": "133rd (2019-2020)",
            "classification": "primary",
            "identifier": "133",
            "name": "133rd Legislature (2019-2020)",
            "start_date": "2019-01-07",
            "end_date": "2020-12-31",
        },
        {
            "_scraped_name": "134th (2021-2022)",
            "classification": "primary",
            "identifier": "134",
            "name": "134th Legislature (2021-2022)",
            "start_date": "2021-01-04",
            "end_date": "2022-12-31",
            "active": False,
        },
        {
            "_scraped_name": "135th - Special Session (2024)",
            "classification": "special",
            "identifier": "135S1",
            "name": "135th Legislature, First Special Session",
            "start_date": "2024-05-28",
            "end_date": "2024-06-12",
            "active": False,
            "extras": {"session_id": "135_special_1", "session_url_slug": "135-s1"},
        },
        {
            "_scraped_name": "135th (2023-2024)",
            "classification": "primary",
            "identifier": "135",
            "name": "135th Legislature (2023-2024)",
            "start_date": "2023-01-03",
            "end_date": "2024-12-30",  # OPEN-1266: both chambers adjourned sine die 2024-12-30 (House Journal 207th day, Senate Journal 209th day, search-prod.lis.state.oh.us journals journal_h_20243012 and journal_s_20243012, read 2026-12-03); was the 12-31 convention
            "active": False,
        },
        {
            "_scraped_name": "136th (2025-2026)",
            "classification": "primary",
            "identifier": "136",
            "name": "136th Legislature (2025-2026)",
            "start_date": "2025-01-06",
            "end_date": "2026-12-31",  # OPEN-1266: UPPER BOUND, not the sine die: the 136th has not adjourned (last scheduled floor day 2026-12-16, secondary source); set the sine die after the Dec 17-31 re-check
            "active": True,
        },
        {
            # OPEN-1708: the 137th convenes Mon 2027-01-04 (Ohio Constitution Art. II Sec. 8:
            # first Monday of January in the odd-numbered year; tests/test_oh_session_dates.py).
            # Switched OFF: core scrapes only active sessions and events.py follows the newest
            # active one, so 136 stays the scraped session until 137 is flipped to active.
            # _scraped_name follows the legislature's selector wording ("136th (2025-2026)");
            # legislature.ohio.gov did not list the 137th yet on 2026-12-14. end_date is an
            # UPPER BOUND by the OPEN-1266 convention, not a sine die.
            "_scraped_name": "137th (2027-2028)",
            "classification": "primary",
            "identifier": "137",
            "name": "137th Legislature (2027-2028)",
            "start_date": "2027-01-04",
            "end_date": "2028-12-31",
            "active": False,
        },
    ]
    ignored_scraped_sessions = [
        "130th (2013-2014)",
        "129th (2011-2012)",
        "128th (2009-2010)",
        "127th (2007-2008)",
        "126th (2005-2006)",
        "125th - Special Session (2004)",
        "125th (2003-2004)",
        "124th (2001-2002)",
        "123rd (1999-2000)",
        "122nd (1997-1998)",
    ]

    def get_session_list(self):
        sessions = url_xpath(
            "https://www.legislature.ohio.gov/legislation/search"
            "?generalAssemblies=135&pageSize=10&start=1&isInitial=true",
            '//div[@id="general-assembly-radio-selector"]//'
            'label[contains(@class, "radio-choice-option")]/span[1]/text()',
            user_agent="openstates 2021",
        )
        return sessions
