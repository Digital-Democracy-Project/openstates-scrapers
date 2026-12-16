from openstates.scrape import State
from utils import scrapable_from
from .events import USEventScraper
from .bills import USBillScraper

# from .votes import USVoteScraper

# OPEN-1274 (the 120th Congress, 17 days ahead): the 120th convenes on 2027-01-03 and ends on 2029-01-03, as every Congress in
# this list (each runs Jan 3 to Jan 3; the 119th holds 2025-01-03 to 2027-01-03). Dates from that convention, not from a page read.
# Congress has no pre-filing: no bill can be introduced before the new Congress convenes, so there is nothing to collect early and
# the 120th stays gated on its start date, as Georgia's 2027_28 (OPEN-605). Until then the 119th is the only active session; from
# the first run on or after 2027-01-03 the 119th is inactive and the 120th active. Read once per run, when the module is imported.
# An explicit `session=120` run is NOT stopped by this flag (the scheduler names its sessions): the flag only decides what a run
# with no session scrapes and keeps check_session_list's "one active session" rule true on every day.
SESSION_120_START = "2027-01-03"
SESSION_120_STARTED = scrapable_from(SESSION_120_START)

settings = {
    "SCRAPELIB_RETRY_ATTEMPTS": 6,
}


class UnitedStates(State):
    scrapers = {
        "events": USEventScraper,
        "bills": USBillScraper,
        # "votes": USVoteScraper,
    }
    legislative_sessions = [
        {
            "classification": "primary",
            "identifier": "115",
            "name": "115th Congress",
            "start_date": "2017-01-03",
            "end_date": "2019-01-02",
        },
        {
            "classification": "primary",
            "identifier": "114",
            "name": "114th Congress",
            "start_date": "2015-01-03",
            "end_date": "2017-01-03",
        },
        {
            "classification": "primary",
            "identifier": "113",
            "name": "113th Congress",
            "start_date": "2013-01-03",
            "end_date": "2015-01-03",
        },
        {
            "classification": "primary",
            "identifier": "112",
            "name": "112th Congress",
            "start_date": "2011-01-03",
            "end_date": "2013-01-03",
        },
        {
            "classification": "primary",
            "identifier": "116",
            "name": "116th Congress",
            "start_date": "2019-01-03",
            "end_date": "2021-01-03",
        },
        {
            "classification": "primary",
            "identifier": "117",
            "name": "117th Congress",
            "start_date": "2021-01-03",
            "end_date": "2023-01-03",
            "active": False,
        },
        {
            "classification": "primary",
            "identifier": "118",
            "name": "118th Congress",
            "start_date": "2023-01-03",
            "end_date": "2025-01-03",
            "active": False,
        },
        {
            "classification": "primary",
            "identifier": "119",
            "name": "119th Congress",
            "start_date": "2025-01-03",
            "end_date": "2027-01-03",
            "active": not SESSION_120_STARTED,
        },
        {
            "classification": "primary",
            "identifier": "120",
            "name": "120th Congress",
            "start_date": SESSION_120_START,
            "end_date": "2029-01-03",
            "active": SESSION_120_STARTED,
        },
    ]
    ignored_scraped_sessions = []

    def get_session_list(self):
        return ["112", "113", "114", "115", "116", "117", "118", "119", "120"]
