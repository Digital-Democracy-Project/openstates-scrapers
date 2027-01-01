from utils import checked_requests, scrapable_from
import lxml
from openstates.scrape import State
from .bills import DEBillScraper
from .events import DEEventScraper

# OPEN-1033: legis.delaware.gov (the page get_session_list reads) lists "2026 - 2028 (GA 154)" (the
# probe of 2026-11-30 reported it); the scraper did not know it, so check_session_list() raised
# and the dry scrape found no session. The site's label for a General Assembly runs from the
# election year to its end year (GA 153, 2025-2026, is "2024 - 2026"), so GA 154 sits in 2027-2028.
# As with South Dakota's 2027 (OPEN-1016), GA 154 becomes the active session on its start date and
# GA 153 stops being active then; until then 153 stays the only active one.
# START CONFIRMED: the General Assembly's own 2027 Legislative Calendar
# (https://legis.delaware.gov/docs/default-source/default-document-library/2027_Legislative_Calendar.pdf,
# read 2026-12-03) marks Tue 2027-01-12 as the first Legislative Session day (then Jan 13 and 14), the
# second Tuesday of January, as GA 153 (2025-01-14) and 151 (2021-01-12) opened. Upstream
# openstates-scrapers already lists GA 154 with the same dates (PR #6065, 2026-11-10) but gives no source.
# END IS THE CONSTITUTIONAL LIMIT, NOT A SINE DIE: Delaware Constitution Art. II section 4 ("each session may
# not extend beyond 5:00 p.m. on the last day of June", https://delcode.delaware.gov/constitution/constitution-03.shtml,
# read 2026-12-03, text amended through 2025) gives 2028-06-30; GA 150 to 153 each ended on that day. The 2027
# calendar covers only the first year (it ends with Wed 2027-06-30) and no 2028 calendar is published yet; a
# real sine die (the last floor day) replaces it when one exists (OPEN-1264 end-date rule: sine die if sourced,
# else last floor day, never a convention). OPEN-996, Ramon 2026-12-03: the lower chamber is "House of
# Representatives" (manifest).
GA154_START = "2027-01-12"
GA154_STARTED = scrapable_from(GA154_START)


class Delaware(State):
    scrapers = {
        "bills": DEBillScraper,
        "events": DEEventScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "1998 - 2000 (GA 140)",
            "classification": "primary",
            "identifier": "140",
            "name": "140th General Assembly (1999-2000)",
            "start_date": "1999-01-05",
            "end_date": "2001-01-01",
        },
        {
            "_scraped_name": "2000 - 2002 (GA 141)",
            "classification": "primary",
            "identifier": "141",
            "name": "141st General Assembly (2001-2002)",
            "start_date": "2001-01-02",
            "end_date": "2003-01-01",
        },
        {
            "_scraped_name": "2002 - 2004 (GA 142)",
            "classification": "primary",
            "identifier": "142",
            "name": "142nd General Assembly (2003-2004)",
            "start_date": "2003-01-07",
            "end_date": "2005-01-01",
        },
        {
            "_scraped_name": "2004 - 2006 (GA 143)",
            "classification": "primary",
            "identifier": "143",
            "name": "143rd General Assembly (2005-2006)",
            "start_date": "2005-01-04",
            "end_date": "2007-01-01",
        },
        {
            "_scraped_name": "2006 - 2008 (GA 144)",
            "classification": "primary",
            "identifier": "144",
            "name": "144th General Assembly (2007-2008)",
            "start_date": "2007-01-09",
            "end_date": "2009-01-01",
        },
        {
            "_scraped_name": "2008 - 2010 (GA 145)",
            "classification": "primary",
            "identifier": "145",
            "name": "145th General Assembly (2009-2010)",
            "start_date": "2009-01-06",
            "end_date": "2010-05-05",
        },
        {
            "_scraped_name": "2010 - 2012 (GA 146)",
            "classification": "primary",
            "identifier": "146",
            "name": "146th General Assembly (2011-2012)",
            "start_date": "2011-01-05",
            "end_date": "2012-05-09",
        },
        {
            "_scraped_name": "2012 - 2014 (GA 147)",
            "classification": "primary",
            "identifier": "147",
            "name": "147th General Assembly (2013-2014)",
            "start_date": "2013-01-09",
            "end_date": "2014-05-07",
        },
        {
            "_scraped_name": "2014 - 2016 (GA 148)",
            "classification": "primary",
            "identifier": "148",
            "name": "148th General Assembly (2015-2016)",
            "start_date": "2015-01-07",
            "end_date": "2016-05-04",
        },
        {
            "_scraped_name": "2016 - 2018 (GA 149)",
            "classification": "primary",
            "identifier": "149",
            "name": "149th General Assembly (2017-2018)",
            "start_date": "2017-01-10",
            "end_date": "2018-06-30",
        },
        {
            "_scraped_name": "2018 - 2020 (GA 150)",
            "classification": "primary",
            "identifier": "150",
            "name": "150th General Assembly (2019-2020)",
            "start_date": "2019-01-08",
            "end_date": "2020-06-30",
        },
        {
            "_scraped_name": "2020 - 2022 (GA 151)",
            "classification": "primary",
            "identifier": "151",
            "name": "151st General Assembly (2021-2022)",
            "start_date": "2021-01-12",
            "end_date": "2022-06-30",
            "active": False,
        },
        {
            "_scraped_name": "2022 - 2024 (GA 152)",
            "classification": "primary",
            "identifier": "152",
            "name": "152nd General Assembly (2023-2024)",
            "start_date": "2022-01-10",
            "end_date": "2024-06-30",
            "active": False,
        },
        {
            "_scraped_name": "2024 - 2026 (GA 153)",
            "classification": "primary",
            "identifier": "153",
            "name": "153rd General Assembly (2025-2026)",
            "start_date": "2025-01-14",
            "end_date": "2026-06-30",
            "active": not GA154_STARTED,
        },
        {
            "_scraped_name": "2026 - 2028 (GA 154)",
            "classification": "primary",
            "identifier": "154",
            "name": "154th General Assembly (2027-2028)",
            # start confirmed, end is the constitutional limit (see GA154_START above)
            "start_date": GA154_START,
            "end_date": "2028-06-30",
            # OPEN-659 (Ramon 2027-01-01, at prod): collected NOW so the prefiled bills load; GA 153 stays active
            # until GA154_START (`not GA154_STARTED`).
            "active": True,
        },
    ]
    ignored_scraped_sessions = [
        "1932 - 1934 (GA 104)",
        "1928 - 1930 (GA 102)",
        "1930 - 1932 (GA 103)",
        "1918 - 1920 (GA 97)",
        "1880 - 1882 (GA 78)",
        "1902 - 1904 (GA 89)",
        "1896 - 1898 (GA 86)",
        "1878 - 1880 (GA 77)",
        "1904 - 1906 (GA 90)",
        "1916 - 1918 (GA 96)",
        "1912 - 1914 (GA 94)",
        "1924 - 1926 (GA 100)",
        "1892 - 1894 (GA 84)",
        "1882 - 1884 (GA 79)",
        "1886 - 1888 (GA 81)",
        "1890 - 1892 (GA 83)",
        "1920 - 1922 (GA 98)",
        "1906 - 1908 (GA 91)",
        "1910 - 1912 (GA 93)",
        "1898 - 1900 (GA 87)",
        "1900 - 1902 (GA 88)",
        "1908 - 1910 (GA 92)",
        "1884 - 1886 (GA 80)",
        "1926 - 1928 (GA 101)",
        "1894 - 1896 (GA 85)",
        "1914 - 1916 (GA 95)",
        "1922 - 1924 (GA 99)",
        "1888 - 1890 (GA 82)",
        "1876 - 1878 (GA 76)",
    ]

    def get_session_list(self):
        ua = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        headers = {"User-Agent": ua}

        url = "https://legis.delaware.gov/"

        page = checked_requests.get(url, headers=headers).content
        page = lxml.html.fromstring(page)

        sessions = page.xpath('//select[@id="billSearchGARefiner"]/option/text()')
        sessions = [session.strip() for session in sessions if session.strip()]
        return sessions
