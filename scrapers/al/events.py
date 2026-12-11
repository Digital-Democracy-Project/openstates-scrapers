import datetime
import dateutil.parser
import json
import scrapelib

from utils import LXMLMixin
from utils.events import match_coordinates
from utils.media import get_media_type
from openstates.exceptions import EmptyScrape
from openstates.scrape import Scraper, Event
from .common import log_refusal, require_gql_data


class ALEventScraper(Scraper, LXMLMixin):
    def scrape(self, start=None):
        gql_url = "https://alaleg.gov/graphql"

        headers = {
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            # "Authorization": "Bearer undefined",  # as of 12/4/25, this header causes "invalid token" error
            "Content-Type": "application/json",
            "Origin": "https://alaleg.gov",
            "Referer": "https://alaleg.gov/",
            # OPEN-1541: the site refuses the POST with an empty 403 without this; its own front end sends it
            "X-Requested-With": "XMLHttpRequest",
        }

        if start is None:
            # start from the first of the current month
            start = datetime.datetime.today().replace(day=1).strftime("%Y-%m-%d")

        query = (
            'query meetings($body: OrganizationBody, $managedInLinx: Boolean, $autoScroll: Boolean!) {\n  meetings(\n    where: {body: {eq: $body}, startDate: {gte: "'
            + start
            + '"}, managedInLinx: {eq: $managedInLinx}}\n  ) {\n    data {\n      id\n      startDate\n      startTime\n      location\n      title\n      description\n      body\n      hasPublicHearing\n      hasLiveStream\n      committeeName\n      agendaUrl\n      agendaItems @skip(if: $autoScroll) {\n        id\n        instrumentNbr\n        shortTitle\n        matter\n        recommendation\n        hasPublicHearing\n        sponsor\n        __typename\n      }\n      __typename\n    }\n    count\n    __typename\n  }\n}'
        )

        json_data = {
            "query": query,
            "operationName": "meetings",
            "variables": {
                "autoScroll": False,
            },
        }

        try:
            page = self.post(gql_url, headers=headers, json=json_data)
        except scrapelib.HTTPError as error:
            log_refusal(self, error, headers, "the meetings list")  # OPEN-1538
            raise
        page = require_gql_data(  # OPEN-1545
            self, page, json.loads(page.content), "the meetings list"
        )

        if len(page["data"]["meetings"]["data"]) == 0:
            raise EmptyScrape

        event_keys = set()

        for row in page["data"]["meetings"]["data"]:
            event_date = dateutil.parser.parse(row["startDate"])
            event_title = row["title"]
            event_location = row["location"]

            if event_location.startswith("Room"):
                event_location = (
                    f"11 South Union St, Montgomery, AL 36130. {event_location}"
                )
            event_desc = row["description"] or ""

            event_key = f"{event_title}#{event_location}#{event_date}"

            if event_key in event_keys:
                continue

            event_keys.add(event_key)

            status = "tentative"

            if "cancelled" in event_title.lower():
                status = "cancelled"

            event = Event(
                start_date=event_date,
                name=event_title,
                location_name=event_location,
                description=event_desc,
                status=status,
            )
            event.dedupe_key = event_key

            match_coordinates(
                event, {"11 south union": (32.37707594063977, -86.29919861850152)}
            )

            for agenda in row["agendaItems"]:
                event.add_bill(agenda["instrumentNbr"])

            if row["agendaUrl"]:
                mime = get_media_type(row["agendaUrl"], default="text/html")
                event.add_document(
                    "Agenda", row["agendaUrl"], media_type=mime, on_duplicate="ignore"
                )

            com = row["committeeName"]
            if com:
                com = f"{row['body']} {com}"
                com = (
                    com.replace("- House", "")
                    .replace("- Senate", "")
                    .replace("(House)", "")
                    .replace("(Senate)", "")
                )
                event.add_committee(com)

            # TODO: these break after the event passes. Is there any permalink?
            if row["hasLiveStream"]:
                # https://alison.legislature.state.al.us/live-stream?location=Room+200&meeting=%2223735%22
                event_url = f"https://alison.legislature.state.al.us/live-stream?location={row['location']}&meeting=%22{row['id']}%22"
                event.add_source(event_url)

            event.add_source("https://alison.legislature.state.al.us/todays-schedule")
            yield event
