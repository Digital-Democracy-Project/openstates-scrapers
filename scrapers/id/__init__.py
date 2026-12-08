from .bills import IDBillScraper
from .events import IDEventScraper
from utils import scrapable_from, url_xpath
from openstates.scrape import State


# OPEN-1266: the 2027 session (69th Legislature, 1st Regular Session). Start: legislature.idaho.gov/sessioninfo lists it from
# 2027-01-11 (Idaho Code 67-404: the Monday closest to January 9). END IS AN ESTIMATE: no official 2027 end date exists (the same
# page shows a placeholder), the leaders' target is 2027-03-26 (Idaho Capital Sun, news), and 2027-04-02 is the 2026 session's end
# carried forward (it is also upstream openstates' unsourced value). Read 2026-12-03; replace it when the legislature sets one
# (real sine die from the journal, OPEN-1264).
# OPEN-1431, as West Virginia's OPEN-1428 and Arizona's OPEN-632: 2027 becomes the active session on its start date and 2026
# switches off then, never earlier (the bill scraper reads legislature.idaho.gov/sessioninfo/2027/legislation/minidata/, which
# has no pages before the session). Read once per run.
SESSION_2027_START = "2027-01-11"
SESSION_2027_STARTED = scrapable_from(SESSION_2027_START)


class Idaho(State):
    scrapers = {
        "bills": IDBillScraper,
        "events": IDEventScraper,
    }
    # Dates are the legislature's own "Convened" and "Adjourned" days on
    # legislature.idaho.gov/sessioninfo/sessiondates/?yr=<year> (read 2026-11-22, OPEN-753).
    # Each extraordinary session is a session of its own, with its own dates.
    legislative_sessions = [
        {
            "_scraped_name": "2011 Session",
            "classification": "primary",
            "identifier": "2011",
            "name": "61st Legislature, 1st Regular Session (2011)",
            "start_date": "2011-01-10",
            "end_date": "2011-04-07",
        },
        {
            "_scraped_name": "2012 Session",
            "classification": "primary",
            "identifier": "2012",
            "name": "61st Legislature, 2nd Regular Session (2012)",
            "start_date": "2012-01-09",
            "end_date": "2012-03-29",
        },
        {
            "_scraped_name": "2013 Session",
            "classification": "primary",
            "identifier": "2013",
            "name": "62nd Legislature, 1st Regular Session (2013)",
            "start_date": "2013-01-07",
            "end_date": "2013-04-04",
        },
        {
            "_scraped_name": "2014 Session",
            "classification": "primary",
            "identifier": "2014",
            "name": "63nd Legislature, 1st Regular Session (2014)",
            "start_date": "2014-01-06",
            "end_date": "2014-03-20",
        },
        {
            "_scraped_name": "2015 Session",
            "classification": "primary",
            "identifier": "2015",
            "name": "64th Legislature, 1st Regular Session (2015)",
            "start_date": "2015-01-12",
            "end_date": "2015-04-11",
        },
        {
            "_scraped_name": "2015  First Extraordinary Session",
            "classification": "special",
            "identifier": "2015spcl",
            "name": "65th Legislature, 1st Extraordinary Session (2015)",
            "start_date": "2015-05-18",
            "end_date": "2015-05-18",
        },
        {
            "_scraped_name": "2016 Session",
            "classification": "primary",
            "identifier": "2016",
            "name": "63rd Legislature, 2nd Regular Session (2016)",
            "start_date": "2016-01-11",
            "end_date": "2016-03-25",
        },
        {
            "_scraped_name": "2017 Session",
            "classification": "primary",
            "identifier": "2017",
            "name": "64th Legislature, 1st Regular Session (2017)",
            "start_date": "2017-01-09",
            "end_date": "2017-03-29",
        },
        {
            "_scraped_name": "2018 Session",
            "classification": "primary",
            "identifier": "2018",
            "name": "64th Legislature, 2nd Regular Session (2018)",
            "start_date": "2018-01-08",
            "end_date": "2018-03-28",
        },
        {
            "_scraped_name": "2019 Session",
            "classification": "primary",
            "identifier": "2019",
            "name": "65th Legislature, 1st Regular Session (2019)",
            "start_date": "2019-01-07",
            "end_date": "2019-04-11",
        },
        {
            "_scraped_name": "2020 Session",
            "classification": "primary",
            "identifier": "2020",
            "name": "65th Legislature, 2nd Regular Session (2020)",
            "start_date": "2020-01-06",
            "end_date": "2020-03-20",
        },
        {
            "_scraped_name": "2020  First Extraordinary Session",
            "classification": "special",
            "identifier": "2020spcl",
            "name": "65th Legislature, First Extraordinary Session (2020)",
            "start_date": "2020-08-24",
            "end_date": "2020-08-26",
        },
        {
            "_scraped_name": "2021 Session",
            "classification": "primary",
            "identifier": "2021",
            "name": "66th Legislature, 1st Regular Session (2021)",
            "start_date": "2021-01-11",
            "end_date": "2021-11-17",
            "active": False,
        },
        {
            "_scraped_name": "2022 Session",
            "classification": "primary",
            "identifier": "2022",
            "name": "66th Legislature, 2nd Regular Session (2022)",
            "start_date": "2022-01-10",
            "end_date": "2022-03-31",
            "active": False,
        },
        {
            "_scraped_name": "2022  First Extraordinary Session",
            "classification": "special",
            "identifier": "2022spcl",
            "name": "66th Legislature, First Extraordinary Session (2022)",
            "start_date": "2022-09-01",
            "end_date": "2022-09-01",
            "active": False,
        },
        {
            "_scraped_name": "2023 Session",
            "classification": "primary",
            "identifier": "2023",
            "name": "67th Legislature, 1st Regular Session (2023)",
            "start_date": "2023-01-09",
            "end_date": "2023-04-06",
            "active": False,
        },
        {
            "_scraped_name": "2024 Session",
            "classification": "primary",
            "identifier": "2024",
            "name": "67th Legislature, 2nd Regular Session (2024)",
            "start_date": "2024-01-08",
            "end_date": "2024-04-10",
            "active": False,
        },
        {
            "_scraped_name": "2025 Session",
            "classification": "primary",
            "identifier": "2025",
            "name": "68th Legislature, 1st Regular Session (2025)",
            "start_date": "2025-01-06",
            "end_date": "2025-04-04",
            "active": False,
        },
        {
            "_scraped_name": "2026 Session",
            "classification": "primary",
            "identifier": "2026",
            "name": "68th Legislature, 2nd Regular Session (2026)",
            "start_date": "2026-01-12",
            "end_date": "2026-04-02",
            "active": not SESSION_2027_STARTED,
        },
        {
            "_scraped_name": "2027 Session",
            "classification": "primary",
            "identifier": "2027",
            "name": "69th Legislature, 1st Regular Session (2027)",
            "start_date": "2027-01-11",
            "end_date": "2027-04-02",  # ESTIMATE: the 2026 end carried forward; leaders target 2027-03-26
            "active": SESSION_2027_STARTED,
        },
    ]
    ignored_scraped_sessions = [
        "2010 Session",
        "2009 Session",
        "2008 Session",
        "2007 Session",
        "2006 Extraordinary Session",
        "2006  First Extraordinary Session",
        "2006 Session",
        "2005 Session",
        "2004 Session",
        "2003 Session",
        "2002 Session",
        "2001 Session",
        "2000  First Extraordinary Session",
        "2000 Session",
        "1999 Session",
        "1998 Session",
    ]

    def get_session_list(self):
        return session_names(
            url_xpath(
                "https://legislature.idaho.gov/sessioninfo/",
                '//article[contains(@class, "session-card")]',
            )
        )


# OPEN-798: the redesigned sessioninfo page (2026-11-23) lists each session as a "session-card" (the year in
# its header, "2nd Regular Session" or "1st Extraordinary Session" in its details) instead of the old
# <select id="ddlsessions">. The names are rebuilt the way the old menu printed them ("2026 Session",
# "2022  First Extraordinary Session", two spaces), so _scraped_name and ignored_scraped_sessions still match.
_ORDINALS = {"1st": "First", "2nd": "Second", "3rd": "Third"}


def session_names(cards):
    names = []
    for card in cards:
        year = card.xpath('string(.//div[contains(@class, "session-header")]/h2)')
        details = card.xpath('.//div[contains(@class, "session-details")]/p/text()')
        kind = details[-1].strip() if details else ""
        if kind.endswith("Regular Session"):
            names.append(f"{year.strip()} Session")
        elif kind.endswith("Extraordinary Session"):
            ordinal = kind.split()[0]
            names.append(
                f"{year.strip()}  {_ORDINALS.get(ordinal, ordinal)} Extraordinary Session"
            )
        else:
            # a kind of session the old menu never had: left as printed, so the session check names it
            names.append(f"{year.strip()} {kind}".strip())
    return names
