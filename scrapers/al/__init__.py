from openstates.scrape import State
from utils import scrapable_from
from .bills import ALBillScraper
from .events import ALEventScraper


# OPEN-1266: the 2027 Regular Session. alaleg.gov (read 2026-12-03): "The 2027 Regular Session will convene on February 2, 2027". The
# site states no last day. The end below is the LATEST possible one, computed: a session is at most 30 legislative days within 105
# calendar days, and 105 calendar days counted from 2027-02-02 end on 2027-05-17. Replace it with the real last day.
# OPEN-1430, as West Virginia's OPEN-1428: 2027 becomes the active session on its start date and 2026 switches off then. Read once
# per run. The real last day (sine die) is OPEN-1264's question; the end date below stays an unofficial placeholder until then.
SESSION_2027_START = "2027-02-02"
SESSION_2027_STARTED = scrapable_from(SESSION_2027_START)


class Alabama(State):
    scrapers = {
        "bills": ALBillScraper,
        "events": ALEventScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2023 First Special Session",
            "classification": "special",
            "identifier": "2023s1",
            "name": "2023 First Special Session",
            "start_date": "2023-03-08",
            "end_date": "2023-03-14",
            "active": False,
        },
        {
            "_scraped_name": "2023 Second Special Session",
            "classification": "special",
            "identifier": "2023s2",
            "name": "2023 Second Special Session",
            "start_date": "2023-03-08",
            "end_date": "2023-03-14",
            "active": False,
        },
        {
            "_scraped_name": "Regular Session 2023",
            "classification": "primary",
            "identifier": "2023rs",
            "name": "2023 Regular Session",
            "start_date": "2023-03-07",
            "end_date": "2023-06-08",
            "active": False,
        },
        {
            "_scraped_name": "Regular Session 2024",
            "classification": "primary",
            "identifier": "2024rs",
            "name": "2024 Regular Session",
            "start_date": "2024-02-06",
            "end_date": "2024-05-24",
            "active": False,
        },
        {
            "_scraped_name": "Regular Session 2025",
            "classification": "primary",
            "identifier": "2025rs",
            "name": "2025 Regular Session",
            "start_date": "2025-02-04",
            "end_date": "2025-05-15",
            "active": False,
        },
        {
            "_scraped_name": "Regular Session 2026",
            "classification": "primary",
            "identifier": "2026rs",
            "name": "2026 Regular Session",
            "start_date": "2026-01-13",
            "end_date": "2026-04-02",
            "active": not SESSION_2027_STARTED,
        },
        {
            "_scraped_name": "Regular Session 2027",
            "classification": "primary",
            "identifier": "2027rs",
            "name": "2027 Regular Session",
            "start_date": SESSION_2027_START,
            "end_date": "2027-05-17",  # computed latest possible day (105 calendar days), not stated
            "active": SESSION_2027_STARTED,  # off until the start date
        },
    ]
    ignored_scraped_sessions = []

    def get_session_list(self):
        return [
            "Regular Session 2023",
            "Regular Session 2024",
            "Regular Session 2025",
            "Regular Session 2026",
            "Regular Session 2027",
        ]

    def get_scraper_ids(self, session):
        ids = {
            # the scraper sends the identifier itself as the GraphQL sessionAbbreviation (bills.py), as for 2023-2026
            "2027rs": {"session_year": "2027", "session_type": "2027 Regular Session"},
            "2026rs": {"session_year": "2026", "session_type": "2026 Regular Session"},
            "2025rs": {"session_year": "2025", "session_type": "2025 Regular Session"},
            "2024rs": {"session_year": "2024", "session_type": "2024 Regular Session"},
            "2023rs": {"session_year": "2023", "session_type": "2023 Regular Session"},
            "2023s1": {
                "session_year": "2023",
                "session_type": "2023 First Special Session",
            },
            "2023s2": {
                "session_year": "2023",
                "session_type": "2023 Second Special Session",
            },
        }
        return ids[session]
