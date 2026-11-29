import json
from datetime import date

import requests

from .bills import SDBillScraper
from .events import SDEventScraper
from openstates.scrape import State

# OPEN-1016: sdlegislature.gov's own Sessions list (https://sdlegislature.gov/api/Sessions/) has
# offered the 2027 session (SessionId 174, "One Hundred-Second", StartDate 2027-01-12, not
# special) since 2026-11-05. As with Arizona's and New Mexico's 2027 sessions, 2027 becomes the
# active session on its start date and 2026 stops being active then; until then 2026 stays the
# only active one. Read once per run.
# UNCONFIRMED end date: the list gives a start but no end. The end is the last Monday of March,
# the rule behind 2013-03-25, 2015-03-30, 2017-03-27, 2021-03-29, 2023-03-27 and 2025-03-31 (the
# odd-year sessions; 2019 ended on Friday 03-29, so the rule is not exact). The 102nd Session's
# legislative calendar on sdlegislature.gov (exact URL not checked) would confirm it; not read,
# no live request was made.
SESSION_2027_START = "2027-01-12"
SESSION_2027_STARTED = date.today() >= date.fromisoformat(SESSION_2027_START)


class SouthDakota(State):
    scrapers = {
        "bills": SDBillScraper,
        "events": SDEventScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2009",
            "classification": "primary",
            "identifier": "2009",
            "name": "2009 Regular Session",
            "start_date": "2009-01-13",
            "end_date": "2009-03-30",
        },
        {
            "_scraped_name": "2010",
            "classification": "primary",
            "identifier": "2010",
            "name": "2010 Regular Session",
            "start_date": "2010-01-12",
            "end_date": "2010-03-29",
        },
        {
            "_scraped_name": "2011",
            "classification": "primary",
            "identifier": "2011",
            "name": "2011 Regular Session",
            "start_date": "2011-01-11",
            "end_date": "2011-03-28",
        },
        {
            "_scraped_name": "2011s",
            "identifier": "2011s",
            "name": "2011 Special Session",
            "start_date": "2011-10-24",
            "end_date": "2011-10-25",
            "classification": "special",
        },
        {
            "_scraped_name": "2012",
            "classification": "primary",
            "identifier": "2012",
            "name": "2012 Regular Session",
            "start_date": "2012-01-10",
            "end_date": "2012-03-19",
        },
        {
            "_scraped_name": "2013",
            "classification": "primary",
            "identifier": "2013",
            "name": "2013 Regular Session",
            "start_date": "2013-01-08",
            "end_date": "2013-03-25",
        },
        {
            "_scraped_name": "2014",
            "classification": "primary",
            "identifier": "2014",
            "name": "2014 Regular Session",
            "start_date": "2014-01-14",
            "end_date": "2014-03-31",
        },
        {
            "_scraped_name": "2015",
            "classification": "primary",
            "identifier": "2015",
            "name": "2015 Regular Session",
            "start_date": "2015-01-13",
            "end_date": "2015-03-30",
        },
        {
            "_scraped_name": "2016",
            "classification": "primary",
            "identifier": "2016",
            "name": "2016 Regular Session",
            "start_date": "2016-01-12",
            "end_date": "2016-03-29",
        },
        {
            "_scraped_name": "2017",
            "classification": "primary",
            "identifier": "2017",
            "name": "2017 Regular Session",
            "start_date": "2017-01-10",
            "end_date": "2017-03-27",
        },
        {
            "_scraped_name": "2017s",
            "identifier": "2017s",
            "name": "2017 Special Session",
            "start_date": "2017-06-12",
            "end_date": "2017-06-12",
            "classification": "special",
        },
        {
            "_scraped_name": "2018",
            "classification": "primary",
            "identifier": "2018",
            "name": "2018 Regular Session",
            "start_date": "2018-01-09",
            "end_date": "2018-03-26",
        },
        {
            "_scraped_name": "2018s",
            "identifier": "2018s",
            "name": "2018 Special Session",
            "start_date": "2018-09-12",
            "end_date": "2018-09-12",
            "classification": "special",
        },
        {
            "_scraped_name": "2019",
            "classification": "primary",
            "identifier": "2019",
            "name": "2019 Regular Session",
            "start_date": "2019-01-08",
            "end_date": "2019-03-29",
        },
        {
            "_scraped_name": "2020",
            "classification": "primary",
            "identifier": "2020",
            "name": "2020 Regular Session",
            "start_date": "2020-01-14",
            "end_date": "2020-03-30",
        },
        {
            "_scraped_name": "2020s",
            "identifier": "2020s",
            "name": "2020 Special Session",
            "start_date": "2020-10-05",
            "end_date": "2020-11-05",
            "classification": "special",
        },
        {
            "_scraped_name": "2021",
            "classification": "primary",
            "identifier": "2021",
            "name": "2021 Regular Session",
            "start_date": "2021-01-12",
            "end_date": "2021-03-29",
        },
        {
            "_scraped_name": "2021r",
            "identifier": "2021r",
            "name": "2021 Special Session",
            "start_date": "2021-11-09",
            "end_date": "2021-11-09",
            "classification": "special",
        },
        {
            "_scraped_name": "2021i",
            "identifier": "2021i",
            "name": "2021 Second Special Session",
            "start_date": "2021-11-08",
            "end_date": "2021-11-11",
            "classification": "special",
        },
        {
            "_scraped_name": "2022",
            "classification": "primary",
            "identifier": "2022",
            "name": "2022 Regular Session",
            "start_date": "2022-01-11",
            "end_date": "2022-03-28",
            "active": False,
        },
        {
            "_scraped_name": "2023",
            "classification": "primary",
            "identifier": "2023",
            "name": "2023 Regular Session",
            "start_date": "2023-01-10",
            "end_date": "2023-03-27",
            "active": False,
        },
        {
            "_scraped_name": "2024",
            "classification": "primary",
            "identifier": "2024",
            "name": "2024 Regular Session",
            "start_date": "2024-01-09",
            "end_date": "2024-03-25",
            "active": False,
        },
        {
            "_scraped_name": "2025",
            "classification": "primary",
            "identifier": "2025",
            "name": "2025 Regular Session",
            "start_date": "2025-01-14",
            "end_date": "2025-03-31",
            "active": False,
        },
        {
            "_scraped_name": "2025s",
            "classification": "special",
            "identifier": "2025s",
            "name": "2025 First Special Session",
            "start_date": "2025-09-03",
            "end_date": "2025-09-10",  # Estimated
            "active": False,
        },
        {
            "_scraped_name": "2026",
            "classification": "primary",
            "identifier": "2026",
            "name": "2026 Regular Session",
            "start_date": "2026-01-14",
            "end_date": "2026-03-31",
            "active": not SESSION_2027_STARTED,
        },
        {
            "_scraped_name": "2027",
            "classification": "primary",
            "identifier": "2027",
            "name": "2027 Regular Session",
            # start from the legislature's Sessions list; UNCONFIRMED end (see above)
            "start_date": SESSION_2027_START,
            "end_date": "2027-03-29",
            "active": SESSION_2027_STARTED,
        },
    ]
    ignored_scraped_sessions = []

    def get_session_list(self):
        api_url = "https://sdlegislature.gov/api/Sessions/"
        data = json.loads(requests.get(api_url).content)

        sessions = []
        for row in data:
            if int(row["Year"][0:4]) > 2008:
                sessions.append(row["Year"].strip())

        return sessions
