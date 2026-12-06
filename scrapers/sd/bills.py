import re
import datetime
from collections import Counter

from openstates.scrape import Scraper, Bill, VoteEvent
from openstates.exceptions import EmptyScrape

from classify_motion import classify_motion, yes_is_against
from utils import LXMLMixin

# via https://sdlegislature.gov/api/Sessions
SESSION_IDS = {
    "2021": "44",
    "2020": "43",
    "2021r": "65",
    "2021i": "66",
    "2022": "64",
    "2023": "68",
    "2024": "69",
    "2025": "70",
    "2025s": "173",
    "2026": "71",
    "2027": "174",
}
_CHAMBER_MAP = {
    "H": "lower",
    "S": "upper",
}


class SDBillScraper(Scraper, LXMLMixin):
    def scrape(self, chamber=None, session=None):
        self.seen_votes = set()
        self.skipped_votes = Counter()

        # removing Light here adds more info, maybe useful
        url = (
            f"https://sdlegislature.gov/api/Bills/Session/Light/{SESSION_IDS[session]}"
        )
        chambers = [chamber] if chamber else ["upper", "lower"]

        for chamber in chambers:
            if chamber == "upper":
                bill_abbr = "S"
            else:
                bill_abbr = "H"

            data = self.get(url).json()

            if len(data) == 0:
                raise EmptyScrape

            for item in data:
                bill_id = f'{item["BillType"]} {item["BillNumberOnly"]}'
                title = item["Title"]
                link = f"https://sdlegislature.gov/Session/Bill/{item['BillId']}"
                api_link = f"https://sdlegislature.gov/api/Bills/{item['BillId']}"

                # skip bills from opposite chamber
                if not bill_id.startswith(bill_abbr):
                    continue

                # TODO: remove this and replace it with something that hits the appropriate
                # API endpoints for item['BillId']
                self.info(f"{bill_id} {link}")
                yield from self.scrape_bill(chamber, session, bill_id, title, api_link)

        if self.skipped_votes:
            self.info(f"SD votes skipped, by reason: {dict(self.skipped_votes)}")

    def scrape_bill(self, chamber, session, bill_id, title, url):
        page = self.get(url).json()
        api_id = page["BillId"]

        if re.match(r"^(S|H)B ", bill_id):
            btype = ["bill"]
        elif re.match(r"(S|H)C ", bill_id):
            btype = ["commemoration"]
        elif re.match(r"(S|H)JR ", bill_id):
            btype = ["joint resolution"]
        elif re.match(r"(S|H)CR ", bill_id):
            btype = ["concurrent resolution"]
        else:
            btype = ["bill"]

        bill = Bill(
            bill_id,
            legislative_session=session,
            chamber=chamber,
            title=title,
            classification=btype,
        )
        bill.add_source(f"https://sdlegislature.gov/Session/Bill/{api_id}")
        bill.add_source(url)

        # sometimes the versions are inline in the doc, sometimes they're on a separate endpoint
        if "Documents" in page:
            version_rows = page["Documents"]
            for version in version_rows:
                self.add_bill_version(bill, version, api_id)
        else:
            self.scrape_version(bill, api_id)

        sponsors = page["BillSponsor"]
        if sponsors:
            for sponsor in sponsors:
                sponsor_type = "person"
                member = sponsor["Member"]
                # first and last name are available, but UniqueName is the old link text
                # could change later?

                bill.add_sponsorship(
                    member["UniqueName"],
                    classification="primary",
                    primary=True,
                    entity_type=sponsor_type,
                    chamber=_CHAMBER_MAP.get(sponsor["MemberType"], None),
                )
        else:
            sponsor_type = "organization"
            committee_sponsor = re.search(r">(.*)</a>", page["BillCommitteeSponsor"])[1]
            csp_chamber = (
                "upper"
                if "Senate" in committee_sponsor
                else ("lower" if "House" in committee_sponsor else None)
            )
            bill.add_sponsorship(
                committee_sponsor,
                classification="primary",
                primary=True,
                entity_type=sponsor_type,
                chamber=csp_chamber or chamber,
            )

        for keyword in page["Keywords"]:
            bill.add_subject(keyword["Keyword"])

        actions_url = f"https://sdlegislature.gov/api/Bills/ActionLog/{api_id}"
        yield from self.scrape_action(bill, actions_url, chamber)

        yield bill

    def scrape_action(self, bill, actions_url, chamber):
        actions = self.get(actions_url).json()
        actor = chamber

        for action in actions:
            if (
                action["StatusText"] is None and action["Description"] is None
            ):  # properties can be null
                action_text = ""
            elif (
                action["StatusText"] is None
            ):  # fallback to Description if available, and no StatusText
                action_text = action["Description"]
            else:
                action_text = action["StatusText"]
            # This value is for synthesize full action text like site, will be added to
            # tried to replicate site logic found in Bill.html on source site
            full_action = [action_text]
            atypes = []
            if action_text.startswith("First read"):
                atypes.append("introduction")
                atypes.append("reading-1")

            # A floor vote that passes the bill is its passage, with or without amendments; the
            # presiding officers' signatures on the enrolled bill are not (as Nebraska and Washington,
            # OPEN-1012). A committee's "Do Pass" is a committee-passage.
            if action_text in ("Do Pass", "Do Pass Amended"):
                if action["ActionCommittee"] is not None and re.match(
                    r"(Senate|House of Representatives)",
                    action["ActionCommittee"]["Name"],
                ):
                    first = ""
                else:
                    first = "committee-"
                if action["Result"] == "P":
                    second = "passage"
                # D is "deferred"
                elif (
                    action["Result"] == "F"
                    or action["Result"] == "D"
                    or action["Result"] == "N"
                ):
                    second = "failure"
                else:
                    self.error("Unknown vote code: {}".format(action["Result"]))
                atypes.append("%s%s" % (first, second))

            if (
                action_text == "Do Pass"
                or action_text == "Tabled"
                or action["ShowCommitteeName"]
            ) and (action["ActionCommittee"] is not None):
                full_action.insert(0, f'{action["ActionCommittee"]["Name"]}')

            if action["ShowPassed"] or action["ShowFailed"]:
                if action["ShowPassed"]:
                    binary = ", Passed,"
                else:
                    binary = ", Failed,"
                full_action.append(binary)

            if "referred to" in action_text.lower():
                atypes.append("referral-committee")
                if (
                    action_text.lower().endswith("referred to")
                    and action["AssignedCommittee"]
                ):
                    full_action.append(action["AssignedCommittee"]["FullName"])

            if "Veto override" in action_text:
                if action["Result"] == "P":
                    second = "passage"
                else:
                    second = "failure"
                atypes.append("%s%s" % ("veto-override-", second))

            if "vetoed by the governor" in action_text.lower():
                atypes.append("executive-veto")

            if "signed by the governor" in action_text.lower():
                atypes.append("executive-signature")

            committee = None
            assigned_committee = action["AssignedCommittee"]
            if assigned_committee and assigned_committee != "null":
                match = re.search(
                    r"(?:\bCommittee|\bSubcommittee)\s+on\s+(.+)",
                    assigned_committee["Name"],
                    flags=re.IGNORECASE,
                )
                if match:
                    committee = match.group(1)

            # A bill's first reading in each house starts that house's actions. The site words it
            # "First read in House and referred to" or "First Reading House" (OPEN-1007).
            match = re.match(
                r"First read(?:ing)?(?: in)? (Senate|House)\b",
                action_text,
                re.IGNORECASE,
            )
            if match:
                if match.group(1).lower() == "senate":
                    actor = "upper"
                else:
                    actor = "lower"

            date_string = action["ActionDate"]
            date_match = re.match(r"\d{4}-\d{2}-\d{2}", date_string)
            if not date_match:
                self.warning("Bad date: %s" % date_string)
                continue
            date = datetime.datetime.strptime(date_match.group(0), "%Y-%m-%d").date()

            if re.match(r"Signed by (?:the\s)*Governor", action_text, re.IGNORECASE):
                atypes.append("executive-signature")
                actor = "executive"
                full_action.append(f"on {date}")

            if "Delivered to the Governor" in action_text:
                atypes.append("executive-receipt")
                full_action.append(f"on {date}")

            if action["Vote"]:
                vote_link = (
                    f"https://sdlegislature.gov/api/Votes/{action['Vote']['VoteId']}"
                )
                # OPEN-1260: one roll call can be on several bills (the vote page lists them in "Bill": the House's
                # 65-0 vote of 2026-01-29 is on HB 1126, SB 56 and SB 84), and each bill's own action log points at
                # it. The page is read once per BILL, not once per run: a run-wide key gave the vote to whichever bill
                # came first and the others kept no floor vote.
                seen_key = (bill.identifier, vote_link)
                if seen_key not in self.seen_votes:
                    yield from self.scrape_vote(
                        bill, date, vote_link, action["Amendment"]
                    )
                    self.seen_votes.add(seen_key)
                if action_text != "Certified uncontested, placed on consent":
                    vote_action = (
                        f"YEAS {action['Vote']['Yeas']}, NAYS {action['Vote']['Nays']}"
                    )
                    full_action.append(vote_action)

            if action["ActionCommittee"] and action["JournalPage"]:
                full_action.append(
                    f"{action['ActionCommittee']['Body']}.J. {action['JournalPage']}"
                )

            if action_text == "Motion to amend" and action["Result"] == "P":
                atypes.append("amendment-introduction")
                atypes.append("amendment-passage")
                if (
                    action["Amendment"]
                    and type(action["Amendment"]) is dict
                    and "DocumentId" in action["Amendment"]
                ):
                    amd = action["Amendment"]["DocumentId"]
                    version_name = action["Amendment"]["Filename"]
                    version_url = (
                        f"https://mylrc.sdlegislature.gov/api/Documents/{amd}.pdf"
                    )
                    bill.add_version_link(
                        version_name,
                        version_url,
                        media_type="application/pdf",
                        on_duplicate="ignore",
                    )
                    full_action.append(f"Amendment {version_name}")

            # The API names the house of an action in ActionCommittee.Body ("S" or "H"; "J" is a joint
            # committee). That is what files "Signed by the President" under the Senate after the House
            # has acted; the first-reading switch above is only the fallback when no Body is given, and
            # the Governor's signature stays the executive's (OPEN-1010).
            body = (action["ActionCommittee"] or {}).get("Body")
            if actor == "executive":
                action_chamber = actor
            else:
                action_chamber = {"S": "upper", "H": "lower"}.get(body, actor)

            description = " ".join(full_action)
            action_instance = bill.add_action(
                description, date, chamber=action_chamber, classification=atypes
            )
            if committee:
                action_instance.add_related_entity(
                    committee, entity_type="organization"
                )

    def add_bill_version(self, bill, version, api_id):
        date = version["DocumentDate"]
        if date:
            match = re.match(r"\d{4}-\d{2}-\d{2}", date)
            date = datetime.datetime.strptime(match.group(0), "%Y-%m-%d").date()

            html_link = f"https://sdlegislature.gov/Session/Bill/{api_id}/{version['DocumentId']}"
            pdf_link = f"https://mylrc.sdlegislature.gov/api/Documents/{version['DocumentId']}.pdf"

            note = version["BillVersion"]
            bill.add_version_link(
                note,
                html_link,
                date=date,
                media_type="text/html",
                on_duplicate="ignore",
            )
            bill.add_version_link(
                note,
                pdf_link,
                date=date,
                media_type="application/pdf",
                on_duplicate="ignore",
            )
        else:
            self.warning("Version listed but no date or documents")

    def scrape_version(self, bill, api_id):
        url = f"https://sdlegislature.gov/api/Bills/Versions/{api_id}"
        versions = self.get(url).json()
        for version in versions:
            self.add_bill_version(bill, version, api_id)

    def skip_vote(self, reason, location, url):
        self.skipped_votes[reason] += 1
        log = self.info if reason == "conference committee" else self.warning
        log(f"Vote skipped ({reason}): location {location!r}, {url}")

    def scrape_vote(self, bill, date, url, amendment=None):
        page = self.get(url).json()

        location = page["actionLog"]["FullName"]
        if location:
            if "House" in location:
                chamber = "lower"
            elif "Senate" in location:
                chamber = "upper"
            elif "Joint" in location:
                chamber = "legislature"
            elif page["actionLog"].get("ConferenceCommitteeId"):
                # OPEN-989: a conference committee's own vote (motion to amend, adopting its
                # report) names the committee ("3 A"), not a chamber. It is a committee vote,
                # not a floor vote, so it is not imported. The id alone is not enough: the
                # API also sets it on real floor votes (2025 SB 8, House 52-18), which name
                # their chamber and are kept above.
                self.skip_vote("conference committee", location, url)
                return
            else:
                self.skip_vote("location names no chamber", location, url)
                return
        else:
            self.skip_vote("location names no chamber", location, url)
            return

        motion = page["actionLog"]["StatusText"]
        if motion:
            # If we can't detect a motion, skip this vote
            yes_count = page["Yeas"]
            no_count = page["Nays"]
            excused_count = page["Excused"]
            absent_count = page["Absent"]

            passed = yes_count > no_count

            # OPEN-1001: "Do Pass" is passage only on the floor of the whole House or Senate;
            # a committee's "Do Pass" is "committee-passage". The rule is the "sd" block of
            # config/motion_classification.yaml. It decides by location, so the location goes
            # in front of the motion as the second field (Virginia's mechanism).
            vtype = classify_motion("sd", motion, bill_action=f"{location}: {motion}")
            if motion == "Concurred in amendments" and location.lower() not in (
                "senate",
                "house of representatives",
            ):
                # OPEN-1001: the concurrence counts as passage only as the whole chamber's vote
                # on the bill; anywhere else it stays an amendment vote
                vtype = "amendment"
            elif not vtype and motion == "Concurred in amendments":
                vtype = "amendment"
            elif "passage" in (vtype or []) and location.lower() not in (
                "senate",
                "house of representatives",
            ):
                # OPEN-1292: resolution adoption and veto override are passage only as the whole
                # chamber's vote; a committee's vote of the same wording stays unlabelled
                vtype = []

            # SD sometimes records one roll call under two VoteIds (e.g. a motion
            # restated in the minutes after a failed substitute motion), so skip
            # a vote identical to one already seen on this bill
            roll = sorted((p["UniqueName"], p["Vote1"]) for p in page["RollCalls"])
            vote_key = (
                bill.identifier,
                date,
                location,
                motion,
                str(amendment),
                str(roll),
            )
            if vote_key in self.seen_votes:
                return
            self.seen_votes.add(vote_key)

            vote = VoteEvent(
                chamber=chamber,
                start_date=date,
                motion_text=motion,
                result="pass" if passed else "fail",
                classification=vtype,
                bill=bill,
            )
            # differentiate nearly identical votes. A roll call on several bills (OPEN-1260) is one vote event per
            # bill, and the import finds an existing vote event by this key alone, so the bill goes into it then.
            vote.dedupe_key = url
            if len(page.get("Bill") or []) > 1:
                vote.dedupe_key = f"{url}#{bill.identifier}"

            # OPEN-1318: a whole chamber refusing the other chamber's amendments or a conference report is passage
            # with the direction reversed; the broker turns each legislator's round for it (BROKER-564). Marked only
            # when the guards above left "passage" on it, so a committee's vote of the same words carries no mark.
            if "passage" in (vtype or []) and yes_is_against("sd", motion):
                vote.extras["ddp_yes_is_against"] = True

            vote.add_source(url)
            vote.set_count("yes", yes_count)
            vote.set_count("no", no_count)
            vote.set_count("excused", excused_count)
            vote.set_count("absent", absent_count)

            for person in page["RollCalls"]:
                option = person["Vote1"]
                if option in ("Aye", "Yea"):
                    vote.yes(person["UniqueName"])
                elif option == "Nay":
                    vote.no(person["UniqueName"])
                elif option == "Excused":
                    vote.vote("excused", person["UniqueName"])
                elif option == "Absent":
                    vote.vote("absent", person["UniqueName"])

            yield vote
