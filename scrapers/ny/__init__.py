import os
import requests

from datetime import datetime
from utils import scrapable_from
from openstates.scrape import State
from .apiclient import install_log_redaction
from .bills import NYBillScraper
from .events import NYEventScraper


settings = dict(SCRAPELIB_TIMEOUT=120)

# OPEN-1386: get_session_list() asks the NY Senate API for every odd year up to the current year (or
# the next one, in an even year), so it lists "2027" as soon as the API holds one pre-filed 2027
# bill, and a listed name missing from legislative_sessions makes the run fail (Indiana OPEN-1141,
# South Carolina OPEN-1009). As Arizona, New Mexico and South Carolina do, 2027-2028 becomes the
# active session on its start date and 2025-2026 stops being active then; before it, 2025-2026 is
# the only active session, so pre-filed 2027 bills are not scraped until the session starts.
# The start is the legislature's own rule: New York Constitution Article XIII section 4 (nysenate.gov
# /legislation/laws/CNS/A13S4), "the legislature shall, every year, assemble on the first Wednesday
# after the first Monday in January" = Wednesday 2027-01-06. The end is the end of the two-year
# term the 2025-2026 entry uses (December 31).
SESSION_2027_START = "2027-01-06"
SESSION_2027_STARTED = scrapable_from(SESSION_2027_START)


class NewYork(State):
    scrapers = {
        "bills": NYBillScraper,
        "events": NYEventScraper,
    }
    legislative_sessions = [
        {
            "_scraped_name": "2009",
            "classification": "primary",
            "identifier": "2009-2010",
            "name": "2009 Regular Session",
            "start_date": "2009-01-07",
            "end_date": "2010-12-31",
        },
        {
            "_scraped_name": "2011",
            "classification": "primary",
            "identifier": "2011-2012",
            "name": "2011 Regular Session",
            "start_date": "2011-01-05",
            "end_date": "2012-12-31",
        },
        {
            "_scraped_name": "2013",
            "classification": "primary",
            "identifier": "2013-2014",
            "name": "2013 Regular Session",
            "start_date": "2013-01-09",
            "end_date": "2014-12-31",
        },
        {
            "_scraped_name": "2015",
            "classification": "primary",
            "identifier": "2015-2016",
            "name": "2015 Regular Session",
            "start_date": "2015-01-07",
            "end_date": "2016-12-31",
        },
        {
            "_scraped_name": "2017",
            "classification": "primary",
            "identifier": "2017-2018",
            "name": "2017 Regular Session",
            "start_date": "2017-01-04",
            "end_date": "2018-12-31",
        },
        {
            "_scraped_name": "2019",
            "classification": "primary",
            "identifier": "2019-2020",
            "name": "2019 Regular Session",
            "start_date": "2019-01-09",
            "end_date": "2020-01-08",
        },
        {
            "_scraped_name": "2021",
            "classification": "primary",
            "identifier": "2021-2022",
            "name": "2021 Regular Session",
            "start_date": "2021-01-06",
            "end_date": "2022-06-10",
            "active": False,
        },
        {
            "_scraped_name": "2023",
            "classification": "primary",
            "identifier": "2023-2024",
            "name": "2023 Regular Session",
            "start_date": "2023-01-04",
            "end_date": "2024-06-06",
            "active": False,
        },
        {
            "_scraped_name": "2025",
            "classification": "primary",
            "identifier": "2025-2026",
            "name": "2025 Regular Session",
            "start_date": "2025-01-08",
            "end_date": "2026-12-31",
            "active": not SESSION_2027_STARTED,
        },
        {
            "_scraped_name": "2027",
            "classification": "primary",
            "identifier": "2027-2028",
            "name": "2027 Regular Session",
            "start_date": SESSION_2027_START,
            "end_date": "2028-12-31",
            "active": SESSION_2027_STARTED,
        },
    ]
    ignored_scraped_sessions = []

    # OPEN-1416: every answer that is not a 200 used to be dropped, so a refused key (401/403),
    # throttling (429) or a 5xx read as "no sessions" and the run then died in bills.py on a None
    # session. The status of each year is kept (never the URL: it carries the key) and, when no
    # year answers 200, the error names the statuses seen. A year that answers 404, or 200 with an
    # empty list, is still skipped.
    def get_session_list(self):
        current_year = datetime.now().year
        # Make sure we end on an odd year
        end_year = current_year if current_year % 2 == 1 else current_year + 1

        listed_sessions = []
        statuses = {}
        api_key = os.environ["NEW_YORK_API_KEY"]
        install_log_redaction()  # OPEN-1458: this runs before any API client exists
        for start_year in range(2007, end_year + 1, 2):
            try:
                response = requests.get(
                    f"https://legislation.nysenate.gov/api/3/bills/{start_year}?limit=1&offset=1&sort=&key={api_key}"
                )
            except requests.RequestException as e:
                # the exception text carries the request URL, and so the key: name the class only
                statuses[start_year] = type(e).__name__
                continue
            statuses[start_year] = response.status_code
            if response.status_code == 200:
                try:
                    data = response.json()["result"]["items"]
                    if not isinstance(data, list):
                        raise TypeError("items is not a list")
                except (ValueError, KeyError, TypeError):
                    raise RuntimeError(
                        f"NY Senate API answered 200 for {start_year} with a body that is not "
                        "the expected JSON (result.items): the API changed or an error page came back"
                    ) from None
                if len(data) >= 1:
                    listed_sessions.append(f"{start_year}")
        if 200 not in statuses.values():
            seen = ", ".join(sorted({str(v) for v in statuses.values()}))
            raise RuntimeError(
                f"NY Senate API did not answer 200 for any of {len(statuses)} years "
                f"(answers seen: {seen}): a 401 or 403 means the key was refused"
            )
        return listed_sessions
