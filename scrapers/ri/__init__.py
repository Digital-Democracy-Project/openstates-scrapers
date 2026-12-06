from utils import url_xpath
from openstates.scrape import State
from .bills import RIBillScraper
from .events import RIEventScraper


class RhodeIsland(State):
    scrapers = {
        "bills": RIBillScraper,
        "events": RIEventScraper,
    }
    # OPEN-754 (read 2026-11-22): each session runs from the first to the last day either
    # chamber sat, as listed (by Session Year) on the House Journals page
    # (rilegislature.gov/journals/housejournals/SiteAssets/HouseJournal.aspx) and the Senate
    # Journals page (rilegislature.gov/journals/senatejournals/SitePages/senateJournals.aspx).
    # Each year is one "January Session"; the later sittings (Aug/Sep 2017, Jul/Dec 2020) are
    # recessed days of that year's session, not special sessions.
    # OPEN-756 (Ramon 2026-11-22: the end is the legislature's official close): 2021 ends on
    # 2022-01-04, the day 2022 opened. Both chambers' last 2021 journals (House 45th, Senate 27th
    # legislative day) are headed "July 1, 2021 and January 4, 2022", and the House's records
    # "ADJOURNMENT OF 2021 SESSION ... the House adjourns the 2021 session". Every other year
    # ended on a joint resolution "declaring and consenting to a recess of the general assembly"
    # (e.g. 2012-S 3053) that allows reconvening only before the next January; no chamber
    # formally closed those sessions, so each ends on its last sitting day.
    legislative_sessions = [
        {
            "_scraped_name": "2012",
            "classification": "primary",
            "identifier": "2012",
            "name": "2012 Regular Session",
            "start_date": "2012-01-03",
            "end_date": "2012-06-12",
        },
        {
            "_scraped_name": "2013",
            "classification": "primary",
            "identifier": "2013",
            "name": "2013 Regular Session",
            "start_date": "2013-01-01",
            "end_date": "2013-07-03",
        },
        {
            "_scraped_name": "2014",
            "classification": "primary",
            "identifier": "2014",
            "name": "2014 Regular Session",
            "start_date": "2014-01-07",
            "end_date": "2014-06-30",
        },
        {
            "_scraped_name": "2015",
            "classification": "primary",
            "identifier": "2015",
            "name": "2015 Regular Session",
            "start_date": "2015-01-06",
            "end_date": "2015-06-25",
        },
        {
            "_scraped_name": "2016",
            "classification": "primary",
            "identifier": "2016",
            "name": "2016 Regular Session",
            "start_date": "2016-01-05",
            "end_date": "2016-06-18",
        },
        {
            "_scraped_name": "2017",
            "classification": "primary",
            "identifier": "2017",
            "name": "2017 Regular Session",
            "start_date": "2017-01-03",
            "end_date": "2017-09-19",
        },
        {
            "_scraped_name": "2018",
            "classification": "primary",
            "identifier": "2018",
            "name": "2018 Regular Session",
            "start_date": "2018-01-02",
            "end_date": "2018-06-23",
        },
        {
            "_scraped_name": "2019",
            "classification": "primary",
            "identifier": "2019",
            "name": "2019 Regular Session",
            "start_date": "2019-01-01",
            "end_date": "2019-06-28",
        },
        {
            "_scraped_name": "2020",
            "classification": "primary",
            "identifier": "2020",
            "name": "2020 Regular Session",
            "start_date": "2020-01-07",
            "end_date": "2020-12-18",
        },
        {
            "_scraped_name": "2021",
            "classification": "primary",
            "identifier": "2021",
            "name": "2021 Regular Session",
            "start_date": "2021-01-05",
            "end_date": "2022-01-04",
            "active": False,
        },
        {
            "_scraped_name": "2022",
            "classification": "primary",
            "identifier": "2022",
            "name": "2022 Regular Session",
            "start_date": "2022-01-04",
            "end_date": "2022-06-23",
            "active": False,
        },
        {
            "_scraped_name": "2023",
            "classification": "primary",
            "identifier": "2023",
            "name": "2023 Regular Session",
            "start_date": "2023-01-03",
            "end_date": "2023-06-15",
            "active": False,
        },
        {
            "_scraped_name": "2024",
            "classification": "primary",
            "identifier": "2024",
            "name": "2024 Regular Session",
            "start_date": "2024-01-02",
            "end_date": "2024-06-13",
            "active": False,
        },
        {
            "_scraped_name": "2025",
            "classification": "primary",
            "identifier": "2025",
            "name": "2025 Regular Session",
            "start_date": "2025-01-07",
            "end_date": "2025-06-20",
            "active": False,
        },
        {
            "_scraped_name": "2026",
            "classification": "primary",
            "identifier": "2026",
            "name": "2026 Regular Session",
            "start_date": "2026-01-06",
            "end_date": "2026-06-11",
            "active": True,
        },
        {
            # OPEN-1320: the start 2027-01-05 is INFERRED from the first-Tuesday pattern (2025: 01-07, 2026: 01-06), not
            # from a 2027 source: medium confidence. The end 2027-06-11 is a PLACEHOLDER (2026's end carried forward; the
            # 2025 and 2026 ends are the rows above, read from the journals in OPEN-754/OPEN-756). Replace both from the
            # House and Senate journals. Not active until switched on in its own PR.
            "_scraped_name": "2027",
            "classification": "primary",
            "identifier": "2027",
            "name": "2027 Regular Session",
            "start_date": "2027-01-05",
            "end_date": "2027-06-11",
            "active": False,
        },
    ]
    ignored_scraped_sessions = [
        "2015",
        "2014",
        "2013",
        "2012",
        "2011",
        "2010",
        "2009",
        "2008",
        "2007",
    ]

    def get_session_list(self):
        return url_xpath(
            "https://status.rilegislature.gov/bill_history.aspx?mode=previous",
            '//select[@name="ctl00$rilinContent$cbYear"]/option/text()',
        )
