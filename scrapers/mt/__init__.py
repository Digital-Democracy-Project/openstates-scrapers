from openstates.scrape import State
from .bills import MTBillScraper
from .events import MTEventScraper
from .read_json import get_json_with_retry


class Montana(State):
    scrapers = {
        "bills": MTBillScraper,
        "events": MTEventScraper,
    }
    legislative_sessions = [
        # OPEN-750: the document endpoints (bill versions, fiscal notes) answer 404 without the
        # Legislature's ordinal. Each session's legislatureOrdinal is the `ordinal` field
        # api.legmt.gov/archive/v1/sessions gives for its sessionId (20111: 62, 20131: 63,
        # 20151: 64, 20171: 65, 20191: 66, 20211: 67).
        {
            "_scraped_name": "20111",
            "classification": "primary",
            "identifier": "2011",
            "name": "2011 Regular Session",
            "start_date": "2011-01-03",
            "end_date": "2011-04-28",
            "extras": {"legislatureOrdinal": 62, "newAPIIdentifier": None},
        },
        {
            "_scraped_name": "20131",
            "classification": "primary",
            "identifier": "2013",
            "name": "2013 Regular Session",
            "start_date": "2013-01-07",
            "end_date": "2013-04-27",
            "extras": {"legislatureOrdinal": 63, "newAPIIdentifier": None},
        },
        {
            "_scraped_name": "20151",
            "classification": "primary",
            "identifier": "2015",
            "name": "2015 Regular Session",
            "start_date": "2015-01-05",
            "end_date": "2015-04-28",
            "extras": {"legislatureOrdinal": 64, "newAPIIdentifier": None},
        },
        {
            "_scraped_name": "20171",
            "classification": "primary",
            "identifier": "2017",
            "name": "2017 Regular Session",
            "start_date": "2017-01-02",
            "end_date": "2017-04-29",
            "extras": {"legislatureOrdinal": 65, "newAPIIdentifier": None},
        },
        # OPEN-749: the archive API lists 20172 "November Special Session" (sessionTypeDesc
        # "Special", ordinal 65), a session of its own. Its dates are the journals': both
        # chambers convened November 14, 2017 (House and Senate Journal, first legislative day)
        # and adjourned sine die after midnight, on November 16, 2017 (House at 1:07 a.m.,
        # Senate at 12:36 a.m.; leg.mt.gov/bills/Specsess/1117/). The ordinal lets the document
        # endpoints (versions, fiscal notes) find its bills.
        {
            "_scraped_name": "20172",
            "classification": "special",
            "identifier": "2017s1",
            "name": "2017 November Special Session",
            "start_date": "2017-11-14",
            "end_date": "2017-11-16",
            "active": False,
            "extras": {"legislatureOrdinal": 65, "newAPIIdentifier": None},
        },
        {
            "_scraped_name": "20191",
            "classification": "primary",
            "identifier": "2019",
            "name": "2019 Regular Session",
            "start_date": "2019-01-07",
            "end_date": "2019-04-29",
            "extras": {"legislatureOrdinal": 66, "newAPIIdentifier": None},
        },
        {
            "_scraped_name": "20211",
            "classification": "primary",
            "identifier": "2021",
            "name": "2021 Regular Session",
            "start_date": "2021-01-04",
            "end_date": "2021-05-13",
            "active": False,
            "extras": {"legislatureOrdinal": 67, "newAPIIdentifier": None},
        },
        {
            "_scraped_name": "20231",
            "classification": "primary",
            "identifier": "2023",
            "name": "2023 Regular Session",
            # TODO: update dates
            "start_date": "2023-01-04",
            "end_date": "2023-04-25",
            "active": False,
            "extras": {"legislatureOrdinal": 68, "newAPIIdentifier": None},
        },
        {
            "_scraped_name": "20251",
            "classification": "primary",
            "identifier": "2025",
            "name": "2025 Regular Session",
            "start_date": "2025-01-06",
            "end_date": "2025-04-30",  # OPEN-1266: the 69th Legislature ran "January 6, 2025, through April 30, 2025" (2025 Montana Legislative Review, archive.legmt.gov; was 05-03)
            "active": False,
            "extras": {"legislatureOrdinal": 69, "newAPIIdentifier": 2},
        },
        {
            "_scraped_name": "20271",
            "classification": "primary",
            "identifier": "2027",
            "name": "2027 Regular Session",
            "start_date": "2027-01-04",
            "end_date": "2027-05-01",  # OPEN-670: the legislature's leadership-adopted 2027 calendar (headed DRAFT, "Leadership Adopted, updated 11/16/26") makes legislative day 90 = 2027-05-01 (was 05-03). Changes only if the legislature publishes a different adopted calendar
            "active": True,
            "extras": {"legislatureOrdinal": 70, "newAPIIdentifier": 3},
        },
    ]
    ignored_scraped_sessions = [
        "20271",
        "20091",
        "20072",
        "20071",
        "20052",
        "20051",
        "20031",
        "20011",
        "19991",
    ]

    def get_session_list(self):
        # archive of sessions
        url = "https://api.legmt.gov/archive/v1/sessions"
        sessions = []
        page = get_json_with_retry(url)
        for row in page:
            sessions.append(str(row["sessionId"]))

        # incoming session can be found in another endpoint
        legislators_sessions_url = "https://api.legmt.gov/legislators/v1/sessions"
        page = get_json_with_retry(legislators_sessions_url)
        for row in page:
            # skip if this session was already found above
            if row["ordinals"] in sessions:
                continue
            sessions.append(row["ordinals"])

        return sessions
