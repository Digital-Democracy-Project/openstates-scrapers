from openstates.scrape import State
from .bills import MOBillScraper
from .events import MOEventScraper
from .votes import MOVoteScraper


# OPEN-1266: the 2027 Regular Session. revisor.mo.gov/main/GAInfo.aspx (read 2026-12-03): "Session begins: 6 Jan 2027". END: Missouri
# Constitution Article III, section 20(a) (revisor.mo.gov OneSection, read 2026-12-03): "The general assembly shall adjourn at midnight on
# May thirtieth ... unless it has adjourned prior thereto. All bills in either house remaining on the calendar after 6:00 p.m. on the
# first Friday following the second Monday in May are tabled." So 2027-05-30 is the constitutional ADJOURNMENT (the official close this
# list uses for every regular session: Ramon's rule of 2026-11-22, tests/test_mo_session_dates.py) and 2027-05-14 is the bill-tabling
# (floor) deadline, which upstream openstates lists as the end. May 30 is the latest the session can run; it may adjourn earlier.


class Missouri(State):
    scrapers = {
        "bills": MOBillScraper,
        "votes": MOVoteScraper,
        "events": MOEventScraper,
    }
    # Dates (OPEN-791, read 2026-11-23) are from the Senate journals (senate.mo.gov/journallist)
    # and House journals (documents.house.mo.gov/billtracking/bills{code}/jrnpdf). A session ends
    # on its official close (Ramon, 2026-11-22). Every regular session closes at midnight on
    # May 30 (Mo. Const. art. III, sec. 20): the House's last journal declares it "adjourned
    # [sine die] as of midnight, May 30", whichever day the chambers last sat; the September veto
    # session is not a separate session here and does not move the close. An extraordinary
    # session closes on the later of the two chambers' sine die. Citations: tests/
    # test_mo_session_dates.py.
    legislative_sessions = [
        {
            "_scraped_name": "2019 Regular Session",
            "classification": "primary",
            "identifier": "2019",
            "name": "2019 Regular Session",
            "start_date": "2019-01-09",
            "end_date": "2019-05-30",
        },
        {
            "_scraped_name": "2019 1st Extraordinary Session",
            "classification": "special",
            "identifier": "2019S1",
            "name": "2019 First Extraordinary Session",
            "start_date": "2019-09-09",
            "end_date": "2019-09-24",
        },
        {
            "_scraped_name": "2020 Regular Session",
            "classification": "primary",
            "identifier": "2020",
            "name": "2020 Regular Session",
            "start_date": "2020-01-08",
            "end_date": "2020-05-30",
        },
        {
            "_scraped_name": "2020 1st Extraordinary Session",
            "classification": "special",
            "identifier": "2020S1",
            "name": "2020 First Extraordinary Session",
            "start_date": "2020-07-27",
            "end_date": "2020-09-16",
        },
        {
            "_scraped_name": "2020 2nd Extraordinary Session",
            "classification": "special",
            "identifier": "2020S2",
            "name": "2020 Second Extraordinary Session",
            "start_date": "2020-11-05",
            "end_date": "2020-12-16",
        },
        {
            "_scraped_name": "2021 Regular Session",
            "classification": "primary",
            "identifier": "2021",
            "name": "2021 Regular Session",
            "start_date": "2021-01-06",
            "end_date": "2021-05-30",
        },
        {
            "_scraped_name": "2021 1st Extraordinary Session",
            "classification": "special",
            "identifier": "2021S1",
            "name": "2021 1st Extraordinary Session",
            "start_date": "2021-06-23",
            "end_date": "2021-06-30",
        },
        {
            "_scraped_name": "2022 Regular Session",
            "classification": "primary",
            "identifier": "2022",
            "name": "2022 Regular Session",
            "start_date": "2022-01-05",
            "end_date": "2022-05-30",
            "active": False,
        },
        {
            "_scraped_name": "2022 1st Extraordinary Session",
            "classification": "special",
            "identifier": "2022S1",
            "name": "2022 1st Extraordinary Session",
            "start_date": "2022-09-14",
            # both chambers adjourned sine die October 4, 2022 (OPEN-737): Senate journal,
            # eighth day (senate.mo.gov/22info/Journals/T1Day08100454-58.pdf); House journal,
            # ninth day (documents.house.mo.gov/billtracking/bills223/jrnpdf/jrn009.pdf)
            "end_date": "2022-10-04",
            "active": False,
        },
        {
            "_scraped_name": "2023 Regular Session",
            "classification": "primary",
            "identifier": "2023",
            "name": "2023 Regular Session",
            "start_date": "2023-01-04",
            "end_date": "2023-05-30",
            "active": False,
        },
        {
            "_scraped_name": "2024 Regular Session",
            "classification": "primary",
            "identifier": "2024",
            "name": "2024 Regular Session",
            "start_date": "2024-01-03",
            "end_date": "2024-05-30",
            "active": False,
        },
        {
            "_scraped_name": "2025 Regular Session",
            "classification": "primary",
            "identifier": "2025",
            "name": "2025 Regular Session",
            "start_date": "2025-01-08",
            "end_date": "2025-05-30",
            "active": False,
        },
        {
            "_scraped_name": "2025 1st Extraordinary Session",
            "classification": "special",
            "identifier": "2025S1",
            "name": "2025 1st Extraordinary Session",
            "start_date": "2025-06-02",
            "end_date": "2025-06-11",
            "active": False,
        },
        {
            "_scraped_name": "2025 2nd Extraordinary Session",
            "classification": "special",
            "identifier": "2025S2",
            "name": "2025 2nd Extraordinary Session",
            "start_date": "2025-09-03",
            "end_date": "2025-09-12",
            "active": False,
        },
        {
            "_scraped_name": "2026 Regular Session",
            "classification": "primary",
            "identifier": "2026",
            "name": "2026 Regular Session",
            "start_date": "2026-01-07",
            "end_date": "2026-05-30",
            "active": True,
        },
        {
            "_scraped_name": "2027 Regular Session",
            "classification": "primary",
            "identifier": "2027",
            "name": "2027 Regular Session",
            "start_date": "2027-01-06",
            "end_date": "2027-05-30",  # the constitutional end, as above; upstream has the floor deadline 2027-05-14
            "active": True,  # OPEN-1319: pre-filed bills are listed; scrape them before the 2027-01-06 start
        },
    ]
    ignored_scraped_sessions = [
        "2018 Regular Session",
        "2018 Special Session",
        "2018 1st Extraordinary Session",
        "2007 Regular Session",
        "2010 Extraordinary Session",
        "2002 Regular Session",
        "1999 Regular Session",
        "2013 Extraordinary Session",
        "2007 Extraordinary Session",
        "2003 2nd Extraordinary Session",
        "2014 Regular Session",
        "2017 Extraordinary Session",
        "2005 Regular Session",
        "2011 Extraordinary Session",
        "2006 Regular Session",
        "2004 Regular Session",
        "2015 Regular Session",
        "2003 1st Extraordinary Session",
        "2010 Regular Session",
        "2001 Regular Session",
        "2017 2nd Extraordinary Session",
        "2003 Regular Session",
        "2009 Regular Session",
        "2005 Extraordinary Session",
        "2017 Regular Session",
        "2000 Regular Session",
        "2013 Regular Session",
        "2011 Regular Session",
        "2001 Extraordinary Session",
        "2012 Regular Session",
        "2008 Regular Session",
        "2016 Regular Session",
        "2019 1st Extraordinary Session",
    ]

    full_session_list = [
        "2023 Regular Session",
        "2022 1st Extraordinary Session",
        "2022 Regular Session",
        "2021 1st Extraordinary Session",
        "2021 Regular Session",
        "2020 2nd Extraordinary Session",
        "2020 1st Extraordinary Session",
        "2020 Regular Session",
        "2019 1st Extraordinary Session",
        "2019 Regular Session",
        "2018 1st Extraordinary Session",
        "2018 Special Session",
        "2018 Regular Session",
        "2017 2nd Extraordinary Session",
        "2017 Extraordinary Session",
        "2017 Regular Session",
        "2016 Regular Session",
        "2015 Regular Session",
        "2014 Regular Session",
        "2013 Extraordinary Session",
        "2013 Regular Session",
        "2012 Regular Session",
        "2011 Extraordinary Session",
        "2011 Regular Session",
        "2010 Extraordinary Session",
        "2010 Regular Session",
        "2009 Regular Session",
        "2008 Regular Session",
        "2007 Extraordinary Session",
        "2007 Regular Session",
        "2006 Regular Session",
        "2005 Extraordinary Session",
        "2005 Regular Session",
        "2004 Regular Session",
        "2003 2nd Extraordinary Session",
        "2003 1st Extraordinary Session",
        "2003 Regular Session",
        "2002 Regular Session",
        "2001 Extraordinary Session",
        "2001 Regular Session",
        "2000 Regular Session",
    ]

    def get_session_list(self):
        return self.full_session_list
