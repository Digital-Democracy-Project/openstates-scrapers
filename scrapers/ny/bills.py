import re
import datetime
import lxml.html
import pytz
from collections import defaultdict

from openstates.exceptions import EmptyScrape
from openstates.scrape import Scraper, Bill, VoteEvent

from classify_motion import classify_motion
from utils import presiding_officers

from .apiclient import OpenLegislationAPIClient
from .actions import Categorizer

eastern = pytz.timezone("US/Eastern")

# OPEN-1530: Assembly floor roll calls list the presiding Speaker as "Mr. Speaker"; who that is
# comes from the manifest's votes.house_speaker_by_session (utils/presiding_officers.py, as
# Oklahoma OPEN-790 and Louisiana OPEN-764). The Senate roll calls name every voter.
PRESIDING_OFFICERS = {"Mr. Speaker": ("lower", "house_speaker_by_session")}

# OPEN-1610 (the owner, 2026-12-11): passage is only ever a bill's roll call (a Senate S bill or an Assembly A bill; a
# constitutional amendment is stored as one of these, so the prefix covers it). Every resolution (J, K, R, E, B, C) is
# not counted, whatever its motion says: "Floor Vote" and "Assembly Vote" are worded the same on a bill and a resolution.
COUNTED_BILL_PREFIXES = ("S", "A")


def counts_for_passage(bill):
    """True when the bill's identifier starts with a counted prefix ("S 1234", "A1234B"); a missing one is not."""
    return (bill.identifier or "").strip().upper().startswith(COUNTED_BILL_PREFIXES)


def classify_ny_vote(motion, bill):
    classification = classify_motion("ny", motion)
    if "passage" in classification and not counts_for_passage(bill):
        classification = [c for c in classification if c != "passage"]
    return classification


# OPEN-1185: how much further back than start= an incremental window reaches
START_MARGIN = datetime.timedelta(hours=6)


class NYBillScraper(Scraper):
    categorizer = Categorizer()

    def _parse_bill_number(self, bill_id):
        bill_id_regex = r"(^[ABCEJKLRS])(\d{,6})"
        bill_id_match = re.search(bill_id_regex, bill_id)
        bill_prefix, bill_number = bill_id_match.groups()

        return (bill_prefix, bill_number)

    def _parse_bill_prefix(self, bill_prefix):
        bill_chamber, bill_type = {
            "S": ("upper", "bill"),
            "R": ("upper", "resolution"),
            "J": ("upper", "resolution"),
            "B": ("upper", "concurrent resolution"),
            "C": ("lower", "concurrent resolution"),
            "A": ("lower", "bill"),
            "E": ("lower", "resolution"),
            "K": ("lower", "resolution"),
            "L": ("lower", "joint resolution"),
        }[bill_prefix]

        return (bill_chamber, bill_type)

    def _parse_bill_details(self, bill):
        bill_id = bill["basePrintNo"]
        assert bill_id

        # Parse the bill ID into its prefix and number.
        prefix, number = self._parse_bill_number(bill_id)

        bill_type = self._parse_bill_prefix(prefix)[1]

        active_version = bill["activeVersion"]

        title = bill["title"].strip()

        if not title:
            self.logger.warning("Bill missing title.")
            return

        # Determine the chamber the bill originated from.
        if bill["billType"]["chamber"] == "SENATE":
            bill_chamber = "upper"
        elif bill["billType"]["chamber"] == "ASSEMBLY":
            bill_chamber = "lower"
        else:
            warning = "Could not identify chamber for {}."
            self.logger.warning(warning).format(bill_id)

        senate_url = (
            "http://www.nysenate.gov/legislation/bills/{bill_session}/" "{bill_id}"
        ).format(bill_session=bill["session"], bill_id=bill_id)

        # assembly_url = (
        #     "http://assembly.state.ny.us/leg/?default_fld=&bn={bill_id}"
        #     "&Summary=Y&Actions=Y&Text=Y"
        # ).format(bill_id=bill_id)
        assembly_bill_id = bill_id
        if (bill_id[-1] == "A") or (bill_id[-1] == "B"):
            assembly_bill_id = bill_id[:-1]
        if len(assembly_bill_id) == 3:
            assembly_bill_id = assembly_bill_id[0] + "000" + assembly_bill_id[-2:]
        elif len(assembly_bill_id) == 4:
            assembly_bill_id = assembly_bill_id[0] + "00" + assembly_bill_id[-3:]
        elif len(assembly_bill_id) == 5:
            assembly_bill_id = assembly_bill_id[0] + "0" + assembly_bill_id[-4:]
        else:
            assembly_bill_id = bill_id
        assembly_url = ("https://nyassembly.gov/leg/?bn={bill_id}&term={term}").format(
            bill_id=assembly_bill_id, term=bill["session"]
        )

        return (
            senate_url,
            assembly_url,
            bill_chamber,
            bill_type,
            bill_id,
            title,
            (prefix, number, active_version),
        )

    def _parse_senate_votes(self, vote_data, bill, url):
        vote_datetime = datetime.datetime.strptime(vote_data["voteDate"], "%Y-%m-%d")
        if vote_data["voteType"] == "FLOOR":
            motion = "Floor Vote"
        elif vote_data["voteType"] == "COMMITTEE":
            motion = "{} Vote".format(vote_data["committee"]["name"])
        else:
            raise ValueError("Unknown vote type encountered.")

        if vote_data["version"]:
            motion += " - Version: " + vote_data["version"]

        vote = VoteEvent(
            chamber="upper",
            start_date=vote_datetime.strftime("%Y-%m-%d"),
            motion_text=motion,
            classification=classify_ny_vote(motion, bill),
            result="fail",
            bill=bill,
        )

        vote.add_source(url)

        vote_rolls = vote_data["memberVotes"]["items"]

        yes_count, no_count, exc_count, abs_count, other_count = [0] * 5

        # Count all yea votes.
        if "items" in vote_rolls.get("AYE", {}):
            for legislator in vote_rolls["AYE"]["items"]:
                vote.yes(legislator.get("fullName") or legislator.get("shortName"))
                yes_count += 1

        if "items" in vote_rolls.get("AYEWR", {}):
            for legislator in vote_rolls["AYEWR"]["items"]:
                vote.yes(legislator.get("fullName") or legislator.get("shortName"))
                yes_count += 1

        # Count all nay votes.
        if "items" in vote_rolls.get("NAY", {}):
            for legislator in vote_rolls["NAY"]["items"]:
                vote.no(legislator.get("fullName") or legislator.get("shortName"))
                no_count += 1

        # Count all exc votes.
        if "items" in vote_rolls.get("EXC", {}):
            for legislator in vote_rolls["EXC"]["items"]:
                vote.vote(
                    "excused", legislator.get("fullName") or legislator.get("shortName")
                )
                exc_count += 1

        # Count all abs votes.
        if "items" in vote_rolls.get("ABS", {}):
            for legislator in vote_rolls["ABS"]["items"]:
                vote.vote(
                    "absent", legislator.get("fullName") or legislator.get("shortName")
                )
                abs_count += 1

        # Count all other types of votes.
        for vote_type in vote_rolls.keys():
            if vote_type in ["AYE", "AYEWR", "NAY", "EXC", "ABS"]:
                continue
            for legislator in vote_rolls[vote_type]["items"]:
                vote.vote(
                    "other",
                    legislator.get("fullName") or legislator.get("shortName"),
                )
                other_count += 1

        vote.result = "pass" if yes_count > no_count else "fail"
        vote.set_count("yes", yes_count)
        vote.set_count("no", no_count)
        vote.set_count("excused", exc_count)
        vote.set_count("absent", abs_count)
        vote.set_count("other", other_count)

        return vote

    def _generate_bills(self, session, window=None, bill_no=None):
        self.logger.info("Generating bills.")
        bills = defaultdict(list)

        delimiter = "-"
        (start_year, delimiter, end_year) = session.partition(delimiter)
        page = 0
        # 1000 is the current maximum returned record limit for all Open
        # Legislature API calls that use the parameter.
        limit = 1000
        while True:
            # Updating the offset before the page matters here.
            offset = limit * page + 1
            page += 1

            # Response should be a dict of the JSON data returned from
            # the Open Legislation API.
            if window:
                to_datetime = datetime.datetime.now()
                from_datetime = datetime.datetime.now() - self.parse_relative_time(
                    window
                )

                # note for debugging:
                # set detail=True to see what changed on the bill
                response = self.api_client.get(
                    "updated_bills",
                    from_datetime=from_datetime.replace(microsecond=0).isoformat(),
                    to_datetime=to_datetime.replace(microsecond=0).isoformat(),
                    detail=False,
                    summary=True,
                    limit=limit,
                    offset=offset,
                    type="updated",
                )

                self.info(
                    "{} bills updated since {}".format(
                        response["total"],
                        from_datetime.replace(microsecond=0).isoformat(),
                    )
                )
            else:
                response = self.api_client.get(
                    "bills",
                    session_year=start_year,
                    limit=limit,
                    offset=offset,
                )

            if (
                response["responseType"] == "empty list"
                or response["offsetStart"] > response["offsetEnd"]
            ):
                break
            else:
                bills = response["result"]["items"]

            for bill in bills:
                # https://legislation.nysenate.gov/api/3/bills/2017/S8570
                # Neither the updated-bills feed nor, since 2026-12-01 (OPEN-1458), the bill listing
                # (it answers 400 to full=true) gives the full bill, so get each one singly.
                ref = bill["item"] if window else bill
                if bill_no and not window:
                    if ref.get("basePrintNo", ref.get("printNo")) != bill_no.upper():
                        continue
                resp = self.api_client.get(
                    "bill",
                    session_year=ref["session"],
                    bill_id=ref["printNo"],
                    summary=False,
                    detail=True,
                )
                yield resp["result"]

    def _scrape_bill(self, session, bill_data):
        details = self._parse_bill_details(bill_data)

        if details is None:
            return

        (
            senate_url,
            assembly_url,
            bill_chamber,
            bill_type,
            bill_id,
            title,
            (prefix, number, active_version),
        ) = details

        if str(bill_data["session"]) != self.term_start_year:
            self.warning(self.term_start_year)
            self.warning(
                f"Bill {bill_id} appears to be from previous session: {bill_data['session']}. Skipping"
            )
            return

        second_year = str(bill_data["session"] + 1)
        first_year = str(bill_data["session"])
        session = f"{first_year}-{second_year}"

        bill = Bill(
            bill_id,
            legislative_session=session,
            chamber=bill_chamber,
            title=title or bill_data["summary"],
            classification=bill_type,
        )

        if bill_data["summary"]:
            bill.add_abstract(bill_data["summary"], note="")

        bill_active_version = None

        if active_version != "":
            bill_active_version = bill_data["amendments"]["items"][active_version]
        elif "" in bill_data["amendments"]["items"]:
            # by default ny puts a blank key in the items object with our data
            self.warning(f"No active version for {bill_id}, assuming first")
            bill_active_version = bill_data["amendments"]["items"][""]
        else:
            self.warning(f"No active version for {bill_id}")

        # Parse sponsors.
        if bill_data["sponsor"] is not None:
            if bill_data["sponsor"]["rules"] is True:
                bill.add_sponsorship(
                    "Rules Committee",
                    entity_type="organization",
                    classification="primary",
                    primary=True,
                )
            elif bill_data["sponsor"]["budget"] is True:
                bill.add_sponsorship(
                    "Budget Committee",
                    entity_type="organization",
                    classification="primary",
                    primary=True,
                )
            elif bill_data["sponsor"]["redistricting"] is True:
                bill.add_sponsorship(
                    "Redistricting Committee",
                    entity_type="organization",
                    classification="primary",
                    primary=True,
                )
            else:
                primary_sponsor = bill_data["sponsor"]["member"]
                if primary_sponsor is not None:
                    bill.add_sponsorship(
                        primary_sponsor["fullName"],
                        entity_type="person",
                        classification="primary",
                        primary=True,
                    )

        if bill_active_version:
            # There *shouldn't* be cosponsors if there is no sponsor.
            cosponsors = bill_active_version["coSponsors"]["items"]
            for cosponsor in cosponsors:
                bill.add_sponsorship(
                    cosponsor["fullName"],
                    entity_type="person",
                    classification="cosponsor",
                    primary=False,
                )

        if bill_active_version:
            # List companion bill.
            same_as = bill_active_version.get("sameAs", {})
            # Check whether "sameAs" property is populated with at least one bill.
            if same_as["items"]:
                # Get companion bill ID.
                companion_bill_id = same_as["items"][0]["basePrintNo"]

                # Build companion bill session.
                start_year = same_as["items"][0]["session"]
                end_year = start_year + 1
                companion_bill_session = "-".join([str(start_year), str(end_year)])

                # Attach companion bill data.
                bill.add_related_bill(
                    companion_bill_id, companion_bill_session, relation_type="companion"
                )

        # Parse actions.
        chamber_map = {"senate": "upper", "assembly": "lower"}

        for action in bill_data["actions"]["items"]:
            chamber = chamber_map[action["chamber"].lower()]
            action_datetime = datetime.datetime.strptime(action["date"], "%Y-%m-%d")
            action_date = action_datetime.date()
            action_description = action["text"]
            types, _ = NYBillScraper.categorizer.categorize(action_description)

            action_instance = bill.add_action(
                action_description,
                action_date.strftime("%Y-%m-%d"),
                chamber=chamber,
                classification=types,
            )

            if "referral-committee" in types:
                match = re.search(
                    r"REFERRED TO (.+)", action_description, flags=re.IGNORECASE
                )
                if match:
                    committee = match.group(1).strip()
                    action_instance.add_related_entity(
                        committee, entity_type="organization"
                    )

        # Handling of sources follows. Sources serving either chamber
        # maintain duplicate data, so we can see certain bill data
        # through either chamber's resources. However, we have to refer
        # to a specific chamber's resources if we want to grab certain
        # specific information such as vote data.
        #
        # As such, I'm placing all potential sources in the interest of
        # thoroughness. - Andy Lo

        # List Open Legislation API endpoint as a source.
        api_url = self.api_client.root + self.api_client.resources["bill"].format(
            session_year=session, bill_id=bill_id, summary="", detail=""
        )
        bill.add_source(api_url)
        bill.add_source(senate_url)
        bill.add_source(assembly_url)

        # Chamber-specific processing.
        for vote_data in bill_data["votes"]["items"]:
            yield self._parse_senate_votes(vote_data, bill, api_url)

        yield from self.scrape_assembly_votes(session, bill, assembly_url, bill_id)

        # A little strange the way it works out, but the Assembly
        # provides the HTML version documents and the Senate provides
        # the PDF version documents.
        amendments = bill_data["amendments"]["items"]
        for key, amendment in amendments.items():
            version = amendment["printNo"]

            html_url = (
                "http://assembly.state.ny.us/leg/?sh=printbill&bn="
                "{}&term={}&Text=Y".format(bill_id, self.term_start_year)
            )
            bill.add_version_link(
                version, html_url, on_duplicate="ignore", media_type="text/html"
            )

            pdf_url = "http://legislation.nysenate.gov/pdf/bills/{}/{}".format(
                self.term_start_year, version
            )
            bill.add_version_link(
                version, pdf_url, on_duplicate="ignore", media_type="application/pdf"
            )

            for key, container in amendment["relatedLaws"]["items"].items():
                for cite in container["items"]:
                    law = cite[0:3]
                    rest = cite[3:]

                    if "generally" in cite.lower():
                        formatted_cite = f"{law}"
                    else:
                        formatted_cite = f"{law} § {rest}"
                        rest = ""

                    bill.add_citation(
                        "New York Laws",
                        formatted_cite,
                        citation_type="proposed",
                        url=f"https://www.nysenate.gov/legislation/laws/{law}/{rest}",
                    )

            for item in amendment["sameAs"]["items"]:
                companion_bill_id = item["basePrintNo"]
                # Build companion bill session.
                start_year = item["session"]
                end_year = start_year + 1
                companion_bill_session = "-".join([str(start_year), str(end_year)])
                bill.add_related_bill(
                    companion_bill_id, companion_bill_session, relation_type="companion"
                )

        for item in bill_data["previousVersions"]["items"]:
            companion_bill_id = item["basePrintNo"]
            # Build companion bill session.
            start_year = item["session"]
            end_year = start_year + 1
            companion_bill_session = "-".join([str(start_year), str(end_year)])
            bill.add_related_bill(
                companion_bill_id, companion_bill_session, relation_type="prior-session"
            )

        yield bill

    def scrape_assembly_votes(self, session, bill, assembly_url, bill_id):
        # parse the bill data page, finding the latest html text
        # default_fld=/leg_video= removes bill summary table from content
        url = assembly_url + "&Floor%26nbspVotes=Y&default_fld=&leg_video="

        data = self.get(url).text
        doc = lxml.html.fromstring(data)
        doc.make_links_absolute(url)

        if (
            "Votes:" in doc.text_content()
            and "There are no votes for this bill" not in doc.text_content()
        ):
            vote_motions = []
            additional_votes_on_motion = 2
            warned_officers = self.__dict__.setdefault("_warned_officers", set())
            for table in doc.xpath("//table"):

                date = table.xpath('caption/span[contains(., "DATE:")]')
                if not date or len(date) == 0:
                    continue
                date = next(date[0].itersiblings()).text
                date = datetime.datetime.strptime(date, "%m/%d/%Y")
                date = eastern.localize(date)
                date = date.isoformat()

                spanText = table.xpath("caption/span/text()")
                motion = spanText[2].strip() + spanText[3].strip()
                if motion in vote_motions:
                    motion = motion + f" - Vote {additional_votes_on_motion}"
                    additional_votes_on_motion += 1
                else:
                    vote_motions.append(motion)

                votes = (
                    table.xpath("caption/span/span")[0].text.split(":")[1].split("/")
                )
                yes_count, no_count = map(int, votes)
                passed = yes_count > no_count
                vote = VoteEvent(
                    chamber="lower",
                    start_date=date,
                    motion_text=motion,
                    bill=bill,
                    result="pass" if passed else "fail",
                    classification=classify_ny_vote(motion, bill),
                )

                # OPEN-1439: keep the heading the Assembly page gave next to the label it earned
                vote.extras["ny_assembly_heading"] = " ".join(
                    " ".join(spanText[2:4]).split()
                )
                vote.extras["ny_assembly_caption"] = [
                    " ".join(t.split()) for t in spanText if t.strip()
                ]

                vote.set_count("yes", yes_count)
                vote.set_count("no", no_count)
                absent_count = 0
                excused_count = 0
                nv_count = 0
                other_count = 0

                # vote-name divs are siblings of the table (not children),
                # all wrapped in a shared floor-vote-container, so walk
                # siblings until the next table to scope votes to this one
                vote_name_divs = []
                for sibling in table.itersiblings():
                    if sibling.tag == "table":
                        break
                    if sibling.get("class") == "vote-name":
                        vote_name_divs.append(sibling)

                votes = [
                    (
                        div.xpath('string(div[@class="vote"])')
                        .replace("‡", "")
                        .strip(),
                        div.xpath('string(div[@class="name"])').strip(),
                    )
                    for div in vote_name_divs
                ]

                vote_dictionary = {
                    "Yes": "yes",
                    "No": "no",
                    "ER": "excused",
                    "AB": "absent",
                    "NV": "not voting",
                    "EL": "other",
                }

                for vote_pair in votes:
                    vote_val, name = vote_pair
                    unnamed = presiding_officers.add_voter(
                        vote,
                        vote_dictionary[vote_val],
                        name,
                        "lower",
                        session,
                        "ny",
                        PRESIDING_OFFICERS,
                    )
                    if unnamed and (unnamed, session) not in warned_officers:
                        warned_officers.add((unnamed, session))
                        self.warning(
                            "OPEN-1530: manifest ny.votes.%s has no %s; %r left as printed",
                            unnamed,
                            session,
                            name,
                        )
                    if vote_val == "AB":
                        absent_count += 1
                    elif vote_val == "ER":
                        excused_count += 1
                    elif vote_val == "NV":
                        nv_count += 1
                    elif vote_val not in ["Yes", "No"]:
                        other_count += 1

                vote.set_count("absent", absent_count)
                vote.set_count("excused", excused_count)
                vote.set_count("not voting", nv_count)
                vote.set_count("other", other_count)
                vote.add_source(url)

                vote.dedupe_key = url + motion + spanText[1]

                yield vote

    def parse_relative_time(self, time_str):
        regex = re.compile(
            r"((?P<days>\d+?)d)?((?P<hours>\d+?)h)?((?P<minutes>\d+?)m)?((?P<seconds>\d+?)s)?"
        )
        parts = regex.match(time_str)
        if not parts:
            return
        parts = parts.groupdict()
        time_params = {}
        for name, param in parts.items():
            if param:
                time_params[name] = int(param)
        return datetime.timedelta(**time_params)

    # This scrape supports both windowed scraping for
    # bills updated since a datetime, and individual bill scraping
    # NEW_YORK_API_KEY=key os-update ny bills --scrape bill_no=S155
    # or
    # NEW_YORK_API_KEY=key os-update ny bills --scrape window=5d1h
    #
    # OPEN-1185: the runners append start=<watermark> (UTC, one hour back) on every run after the
    # first; it becomes the same window, widened by START_MARGIN (the API's own time zone for the
    # naive from/to times is not verified, and re-reading a bill is harmless).
    def scrape(self, session=None, bill_no=None, window=None, start=None):
        # OPEN-1416: a None session used to die here with an AttributeError that hid the cause
        if session is None:
            raise ValueError("NY bills scrape() was given no session (session is None)")
        self.api_client = OpenLegislationAPIClient(self)
        self.term_start_year = session.split("-")[0]

        if start and not window and not bill_no:
            window = self.window_from_start(start)

        found = 0
        for bill in self._generate_bills(session, window, bill_no):
            if bill_no:
                if bill["basePrintNo"] == bill_no.upper():
                    yield from self._scrape_bill(session, bill)
                    return
            else:
                found += 1
                yield from self._scrape_bill(session, bill)
        # no bill updated in the window is a real answer for do_scrape(), not a broken scrape
        if window and not bill_no and not found:
            self.info("NY OPEN-1185: no bill updated in the last %s", window)
            raise EmptyScrape

    def window_from_start(self, start):
        """A window string ("93600s") reaching back to start= plus START_MARGIN; None (a full walk,
        with a warning) when start= is not a date."""
        try:
            began = datetime.datetime.strptime(start[:19], "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            self.warning("NY OPEN-1185: invalid start=%r, doing a full walk", start)
            return None
        seconds = (datetime.datetime.utcnow() - began + START_MARGIN).total_seconds()
        return "%ds" % max(int(seconds), 1)
