import json
import datetime
import re

from lxml import html
from openstates.scrape import Scraper, Bill, VoteEvent
from classify_motion import classify_motion
from utils import get_session_meta

from . import utils
from . import session_metadata


BASE_URL = "https://www.azleg.gov/"
# Module-level so other tools (e.g. ddp-open-states's bill-document archive step) can import
# this directly instead of keeping their own hand-copied duplicate that can drift out of sync.
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/93.0.4577.82 Safari/537.36"


# OPEN-430: azleg began putting the version's date in Engrossed names, e.g.
# "Senate Engrossed Version (02/26/2026)". A stored version (and its archived document,
# keyed by note) is identified by its note, so a rescrape would rename ~1,200 stored
# "... Engrossed Version" notes into new versions with new diffs and summaries. The
# date adds nothing we use (core ranks the dated and undated names identically), so
# keep the undated name stored data already has. Only this exact shape is touched; any
# other new naming stays visible as drift.
ENGROSSED_DATE_SUFFIX = re.compile(
    r"^((?:House|Senate|Conference) Engrossed Version)\s*\(\d{1,2}/\d{1,2}/\d{4}\)\s*$"
)

# OPEN-625: a floor roll call's motion text is only "Passed" or "failed to pass"; which vote it
# was is the floor step it is filed under (its FloorHeader's CommitteeShortName). Only Third
# Reading and Final Reading (the vote after concurrence or a conference report) are votes on the
# bill. Committee of the Whole (COW, ADDCOW), its motions to amend (MOTION), motions to
# reconsider (RECON_3RD, RECON_FNL), miscellaneous motions (MISC), motions to return a bill
# (MOTIONRETURN), concurrence (CONCUR) and conference (CONF) roll calls are not, so they get no
# classification. Floor steps read from every 2026 header (57th-2nd-regular, 2,190 bills).
BILL_VOTE_FLOOR_STEPS = frozenset({"THIRD", "FINAL"})


def vote_classification(floor_step, motion_text):
    """Classify one floor roll call from its floor step and motion text.

    The text rules (the az block of config/motion_classification.yaml) apply only to a Third
    or Final Reading roll call; any other floor step, or none, is not a vote on the bill.
    HB 2689 (2026): the House's "COW Motion to Amend" roll call failed 24-32 and was stored
    as a passage vote.
    """
    if floor_step not in BILL_VOTE_FLOOR_STEPS:
        return []
    return classify_motion("az", motion_text)


# OPEN-627: a reading fails when it gets fewer yeas than it needs, not when the nays outnumber
# them: HB 2918's third reading (2026) failed 28-25, short of the House's 31. azleg says which:
# the roll call's Action text is "Passed" or "failed to pass" (a Committee of the Whole report,
# "do pass" or "do pass amended"). Some readings need more than a majority: SB 1152's third
# reading (2026) failed 16-11 although 16 is a Senate majority. So the text decides; only when it
# says neither does the count, against a majority of the chamber's members (60 House, 30 Senate).
CHAMBER_MAJORITY = {"lower": 31, "upper": 16}


def vote_result(chamber, motion_text, yes_count, unanimous=False):
    """'pass' or 'fail' for one floor roll call, from azleg's own outcome where it gives one."""
    text = (motion_text or "").lower()
    if "fail" in text:
        return "fail"
    if "pass" in text or unanimous:
        return "pass"
    return "pass" if yes_count >= CHAMBER_MAJORITY[chamber] else "fail"


def undated_version_name(name):
    match = ENGROSSED_DATE_SUFFIX.match(name)
    return match.group(1) if match else name


# OPEN-649 (PLAN-companion-lineage §5.3): azleg's own links between bills, the bill feed's NowPartOf, e.g. 2026 HB 2042
# "Identical to SB 1278; See HBs 2125 and 2141; SBs 1098 and 1279". A clause that starts with a bill type continues the
# kind before it ("SBs 1098 and 1279" are "See" bills). Only "Identical to" is a companion (Ramon, 2026-11-20, "Yes, same
# rule": D1, as for Congress and Florida); "See" is related. The label is azleg's own words. The substitute pair
# (SubstBill/SubstBill2) is not read: on every one of the 52 bills read for this (50 polled 2026 bills, HB 2042, SB 1278)
# it is the "Identical to" pair again.
NOW_PART_OF_KINDS = {"Identical to": "companion", "See": "related"}
NOW_PART_OF_CLAUSE = re.compile(r"^(?:(Identical to|See)\s+)?([A-Z]+s?\s+\d.*)$")
NOW_PART_OF_BILLS = re.compile(r"\b([A-Z]+)s?\s+(\d+(?:(?:\s*,\s*|\s+and\s+)\d+)*)")


def now_part_of_links(now_part_of):
    """(links, unread) for one bill's NowPartOf. links: [(identifier, relation_type, label)] in order, each bill once
    (as a companion if "Identical to" names it anywhere, else the first kind). unread: the clauses in any other form,
    for the scraper to log."""
    links, unread, kind, seen = [], [], None, {}
    for clause in filter(None, (c.strip() for c in (now_part_of or "").split(";"))):
        match = NOW_PART_OF_CLAUSE.match(clause)
        if not match or not (match.group(1) or kind):
            unread.append(clause)
            kind = None
            continue
        kind = match.group(1) or kind
        for bill_type, numbers in NOW_PART_OF_BILLS.findall(match.group(2)):
            for number in re.split(r"\s*,\s*|\s+and\s+", numbers):
                identifier = f"{bill_type} {number}"
                link = (identifier, NOW_PART_OF_KINDS[kind], kind)
                if identifier not in seen:
                    seen[identifier] = len(links)
                    links.append(link)
                elif link[1] == "companion":
                    links[seen[identifier]] = link
    return links, unread


class AZBillScraper(Scraper):
    chamber_map = {"lower": "H", "upper": "S"}
    chamber_map_rev = {"H": "upper", "S": "lower", "G": "executive", "SS": "executive"}
    chamber_map_rev_eng = {
        "H": "House",
        "S": "Senate",
        "G": "Governor",
        "SS": "Secretary of State",
    }

    def scrape_bill(self, chamber, session, bill_id, session_id, start_dt=None):
        bill_json_url = (
            "https://apps.azleg.gov/api/Bill/?billNumber={}&sessionId={}&"
            "legislativeBody={}".format(bill_id, session_id, self.chamber_map[chamber])
        )
        response = self.get(bill_json_url, timeout=80)
        page = json.loads(response.content.decode("utf-8"))

        if not page:
            self.warning("null page for %s", bill_id)
            return

        if start_dt:
            all_dates = []
            for action in page.get("BillStatusAction") or []:
                d = action.get("ReportDate", "")
                if d:
                    all_dates.append(d.split(".")[0])
            for key in ("IntroducedDate", "PreFileDate", "GovernorActionDate"):
                if page.get(key):
                    all_dates.append(page[key].split(".")[0])
            if all_dates:
                try:
                    latest = max(
                        datetime.datetime.strptime(d, "%Y-%m-%dT%H:%M:%S")
                        for d in all_dates
                    )
                    if latest <= start_dt:
                        return
                except ValueError:
                    pass

        bill_title = page["ShortTitle"]
        bill_id = page["Number"]
        internal_id = page["BillId"]
        bill_type = self.get_bill_type(bill_id)
        bill = Bill(
            bill_id,
            legislative_session=session,
            chamber=chamber,
            title=bill_title,
            classification=bill_type,
        )

        self.scrape_actions(bill, page, chamber)
        self.scrape_related_bills(bill, page)
        self.scrape_versions_and_documents(bill, internal_id)
        self.scrape_sponsors(bill, internal_id)
        self.scrape_subjects(bill, internal_id)
        yield from self.scrape_votes(bill, page)

        bill_url = (
            "https://apps.azleg.gov/BillStatus/BillOverview/{}?SessionId={}".format(
                internal_id, session_id
            )
        )
        bill.add_source(bill_url)

        bill.actions = sorted(bill.actions, key=lambda action: action["date"])

        yield bill

    def scrape_related_bills(self, bill, page):
        # OPEN-649: the bills azleg names in NowPartOf, all in this bill's own session
        links, unread = now_part_of_links(page.get("NowPartOf"))
        for clause in unread:
            self.warning(f"{bill.identifier}: NowPartOf clause not read: {clause!r}")
        # bill.identifier is azleg's "HB2042" here; the links are written "HB 2042", as stored
        own = bill.identifier.replace(" ", "")
        for identifier, relation_type, label in links:
            if identifier.replace(" ", "") != own:
                bill.add_related_bill(
                    identifier, bill.legislative_session, relation_type, label=label
                )

    def scrape_versions_and_documents(self, bill, internal_id):
        # Careful, this sends XML to a browser but JSON to machines
        # https://apps.azleg.gov/api/DocType/?billStatusId=68408

        # These DocumentGroupName items will be saved as versions not documents
        version_types = ["Bill Versions", "Adopted Amendments", "Proposed Amendments"]

        versions_url = "https://apps.azleg.gov/api/DocType/?billStatusId={}".format(
            internal_id
        )
        page = json.loads(self.get(versions_url, timeout=80).content.decode("utf-8"))
        for document_set in page:
            type_ = document_set["DocumentGroupName"]
            for doc in document_set["Documents"]:
                if type_ in version_types:
                    # renamed in place on purpose: nothing below needs the dated source name
                    doc["DocumentName"] = undated_version_name(doc["DocumentName"])
                media_type = "text/html" if doc["HtmlPath"] else "application/pdf"
                url = doc["HtmlPath"] or doc["PdfPath"]
                if not url:
                    self.warning(
                        "No PDF or HTML version found for %s" % doc["DocumentName"]
                    )
                # Sometimes the URL is just a relative path; make it absolute
                if not url.startswith("http"):
                    url = "https://apps.azleg.gov{}".format(url)

                if type_ in version_types:
                    # OPEN-404: upstream (openstates-scrapers #5807) appends
                    # " (<document Id>)" to a DocumentName repeated within one bill so
                    # same-named committee-substitute drafts stay separate versions.
                    # Held back here: it splits stored versions into extra ones and a
                    # failed amendment's note with the suffix is no longer recognised
                    # by core's is_procedural_document. Re-enable once core tolerates
                    # a trailing " (<id>)". Until then same-named documents collapse
                    # into one version (the pre-#5807 behaviour).
                    note = doc["DocumentName"]

                    if media_type == "text/html":
                        pdf_url = re.sub("(.docx)?.htm(l)?$", ".pdf", url.lower())
                        bill.add_version_link(
                            note=note,
                            url=pdf_url,
                            media_type="application/pdf",
                        )
                    bill.add_version_link(note=note, url=url, media_type=media_type)
                else:
                    bill.add_document_link(
                        note=doc["DocumentName"], url=url, media_type=media_type
                    )

    def scrape_sponsors(self, bill, internal_id):
        # Careful, this sends XML to a browser but JSON to machines
        # https://apps.azleg.gov/api/BillSponsor/?id=68398
        sponsors_url = "https://apps.azleg.gov/api/BillSponsor/?id={}".format(
            internal_id
        )
        page = json.loads(self.get(sponsors_url, timeout=80).content.decode("utf-8"))
        for sponsor in page:
            if "Prime" in sponsor["SponsorType"]:
                sponsor_type = "primary"
            else:
                sponsor_type = "cosponsor"

            # Some older bills don't have the FullName key
            if "FullName" in sponsor["Legislator"]:
                sponsor_name = sponsor["Legislator"]["FullName"]
            else:
                sponsor_name = "{} {}".format(
                    sponsor["Legislator"]["FirstName"],
                    sponsor["Legislator"]["LastName"],
                )
            bill.add_sponsorship(
                classification=str(sponsor_type),
                name=sponsor_name,
                entity_type="person",
                primary=sponsor_type == "primary",
            )

    def scrape_subjects(self, bill, internal_id):
        # https://apps.azleg.gov/api/Keyword/?billStatusId=68149
        subjects_url = "https://apps.azleg.gov/api/Keyword/?billStatusId={}".format(
            internal_id
        )
        page = json.loads(self.get(subjects_url, timeout=80).content.decode("utf-8"))
        for subject in page:
            if subject.get("Name", None):
                bill.add_subject(subject["Name"])

    def get_action_committee(self, status_actions):
        committee = None
        committee_obj = status_actions["Committee"]
        if committee_obj and committee_obj["TypeName"] != "Floor":
            committee = committee_obj["CommitteeName"]
        return committee

    def scrape_actions(self, bill, page, self_chamber):
        """
        Scrape the actions for a given bill

        AZ No longer provides a full list, just a series of keys and dates.
        So map that backwards using action_map
        """
        for status in page["BillStatusAction"]:
            self.action_from_struct(bill, status)

        for action in utils.action_map:
            if page[action] and utils.action_map[action]["name"] != "":
                # sometimes instead of a date they placeholder with True
                # see 2021 SB1308
                if page[action] is True:
                    continue
                try:
                    # Remove milliseconds from date if present
                    cleaned_date = page[action].split(".")[0]
                    action_date = datetime.datetime.strptime(
                        cleaned_date, "%Y-%m-%dT%H:%M:%S"
                    ).strftime("%Y-%m-%d")

                    bill.add_action(
                        chamber=self.actor_from_action(bill, action, self_chamber),
                        description=utils.action_map[action]["name"],
                        date=action_date,
                        classification=utils.action_map[action]["action"],
                    )
                except (ValueError, TypeError):
                    self.info(
                        "Invalid Action Time {} for {}".format(page[action], action)
                    )

        # Governor Signs and Vetos get different treatment
        if page["GovernorAction"] == "Signed":
            action_date = page["GovernorActionDate"].split("T")[0]
            bill.add_action(
                chamber="executive",
                description="Signed by Governor",
                date=action_date,
                classification="executive-signature",
            )

        if page["GovernorAction"] == "Vetoed":
            action_date = page["GovernorActionDate"].split("T")[0]
            bill.add_action(
                chamber="executive",
                description="Vetoed by Governor",
                date=action_date,
                classification="executive-veto",
            )

        # Transmit to (X) has its own data structure as well
        for transmit in page["BodyTransmittedTo"]:
            action_date = transmit["TransmitDate"].split("T")[0]
            # upper, lower, executive
            action_actor = self.chamber_map_rev[transmit["LegislativeBody"]]
            # house, senate, governor
            body_text = self.chamber_map_rev_eng[transmit["LegislativeBody"]]

            action_text = "Transmit to {}".format(body_text)

            if action_actor == "executive":
                action_type = "executive-receipt"
            else:
                action_type = None

            bill.add_action(
                chamber=action_actor,
                description=action_text,
                date=action_date,
                classification=action_type,
            )

    def action_from_struct(self, bill, status):
        if status["Action"] in utils.status_action_map:
            category = utils.status_action_map[status["Action"]]
            if status["Committee"]["TypeName"] == "Floor":
                # A Committee of The Whole Do Pass is not Official even if the entire floor voted.
                # The vote is not recorded.
                if (
                    status["Committee"]["CommitteeShortName"] == "COW"
                    and category == "passage"
                ):
                    categories = ["informal-passage"]
                else:
                    categories = [category]
                if status["Committee"]["CommitteeShortName"] == "THIRD":
                    categories.append("reading-3")
            elif status["Committee"]["TypeName"] == "Standing":
                # Differentiate committee passage from chamber passage. A standing
                # committee's "DPA" / "DPA/SE" (do pass as amended) is the committee
                # passing the bill, not a floor amendment passing (OPEN-1092).
                if category in ("passage", "amendment-passage"):
                    categories = ["committee-passage"]
                else:
                    categories = [category]
            else:
                raise ValueError(
                    "Unexpected committee type: {}".format(
                        status["Committee"]["TypeName"]
                    )
                )
            if status["ReportDate"]:
                cleaned_date = status["ReportDate"].split(".")[0]
                action_date = datetime.datetime.strptime(
                    cleaned_date, "%Y-%m-%dT%H:%M:%S"
                ).strftime("%Y-%m-%d")
                action_instance = bill.add_action(
                    description=status["Action"],
                    chamber={"S": "upper", "H": "lower"}[
                        status["Committee"]["LegislativeBody"]
                    ],
                    date=action_date,
                    classification=categories,
                )
                committee = self.get_action_committee(status)
                if committee:
                    action_instance.add_related_entity(
                        committee, entity_type="organization"
                    )
            else:
                self.info("Action without report date: {}".format(status["Action"]))
        else:
            # most of the unclassified ones are hearings
            # https://www.azleg.gov/faq/abbreviations/
            self.info("Unclassified action: {}".format(status["Action"]))

    def actor_from_action(self, bill, action, self_chamber):
        """
        Determine the actor from the action key
        If the action_map = 'chamber', return the bill's home chamber
        """
        action_map = utils.action_chamber_map
        for key in action_map:
            if key in action:
                if action_map[key] == "chamber":
                    return self_chamber
                else:
                    return action_map[key]

    def scrape_votes(self, bill, page):
        base_url = "https://apps.azleg.gov/api/BillStatusFloorAction"
        for header in page["FloorHeaders"]:
            params = {
                "billStatusId": page["BillId"],
                "billStatusActionId": header["BillStatusActionId"],
                "includeVotes": "true",
            }
            resp = self.get(base_url, timeout=80, params=params)
            actions = json.loads(resp.content.decode("utf-8"))

            for action in actions:
                if action["Action"] == "No Action":
                    continue
                if action["ReportDate"] is None:
                    continue
                cleaned_date = action["ReportDate"].split(".")[0]
                action_date = datetime.datetime.strptime(
                    cleaned_date, "%Y-%m-%dT%H:%M:%S"
                )
                """
                safely handle empty keys with ternary operators
                Basically, if the vote type exists in the dict and is non-falsey (0/None/etc.)
                use the value. Otherwise, use 0
                """
                ayes = action["Ayes"] if "Ayes" in action and action["Ayes"] else 0
                nays = action["Nays"] if "Nays" in action and action["Nays"] else 0
                # Skip summary/procedural passage actions that carry no recorded
                # vote: AZ's feed includes "Passed" lines with no Ayes/Nays and an
                # empty Votes[] list. Emitting a VoteEvent for those creates an empty
                # motion that can shadow the real recorded vote downstream.
                votes_list = (
                    action["Votes"] if "Votes" in action and action["Votes"] else []
                )
                if not votes_list and ayes == 0 and nays == 0:
                    continue
                vote_chamber = {"S": "upper", "H": "lower"}[header["LegislativeBody"]]
                vote = VoteEvent(
                    chamber=vote_chamber,
                    motion_text=action["Action"],
                    classification=vote_classification(
                        header.get("CommitteeShortName"), action["Action"]
                    ),
                    result=vote_result(
                        vote_chamber,
                        action["Action"],
                        ayes,
                        action.get("UnanimouslyAdopted", False),
                    ),
                    start_date=action_date.strftime("%Y-%m-%d"),
                    bill=bill,
                )
                vote.add_source(resp.url)
                # OPEN-628: Arizona prints no roll-call number, but ReportDate carries the time
                # the roll call was taken. start_date stays the day (the broker matches a stored
                # vote on its date), so the time goes here as HHMMSS: the extras key the broker
                # reads into Motion.rollcall_num to order two same-day votes in one chamber.
                vote.extras[
                    "senate-rollcall-num"
                    if header["LegislativeBody"] == "S"
                    else "house-rollcall-num"
                ] = action_date.strftime("%H%M%S")
                vote.set_count("yes", ayes)
                vote.set_count("no", nays)
                vote.set_count(
                    "other",
                    (
                        action["Present"]
                        if "Present" in action and action["Present"]
                        else 0
                    ),
                )
                vote.set_count(
                    "absent",
                    action["Absent"] if "Absent" in action and action["Absent"] else 0,
                )
                vote.set_count(
                    "excused",
                    (
                        action["Excused"]
                        if "Excused" in action and action["Excused"]
                        else 0
                    ),
                )
                vote.set_count(
                    "not voting",
                    (
                        action["NotVoting"]
                        if "NotVoting" in action and action["NotVoting"]
                        else 0
                    ),
                )

                for v in action["Votes"]:
                    vote_type = {"Y": "yes", "N": "no", "NV": "not voting"}.get(
                        v["Vote"], "other"
                    )
                    vote.vote(vote_type, v["Legislator"]["FullName"])
                vote.dedupe_key = f"{resp.url}{action['ReferralNumber']}"
                yield vote

    # bill_no can be set to one bill or a comma-separated list to target just those,
    # e.g. os-update az --scrape bills session=57th-2nd-regular bill_no=HB2001,SB1075
    # bill_id is already in hand from the single, shared bill-list page fetch below
    # (no extra request), so non-matching bills are skipped before scrape_bill()'s
    # ~5 per-bill API calls -- same single scrape()-call circuit as a full scrape,
    # just fewer detail-page fetches.
    def scrape(self, chamber=None, session=None, start=None, bill_no=None):
        start_dt = None
        if start:
            try:
                start_dt = datetime.datetime.strptime(start, "%Y-%m-%dT%H:%M:%S")
            except (ValueError, AttributeError):
                pass

        bill_nos = None
        if bill_no:
            bill_nos = {
                re.sub(r"\s", "", b).upper() for b in bill_no.split(",") if b.strip()
            }

        meta = get_session_meta(self, session)
        session_id = meta.get("extras", {}).get("session_id", None)

        if not session_id:
            session_id = session_metadata.session_id_meta_data[session]

        # Get the bills page to start the session
        req = self.get("https://www.azleg.gov/bills/", timeout=80)
        session_cookies = dict(req.cookies)

        session_form_url = "https://www.azleg.gov/azlegwp/setsession.php"
        form = {"sessionID": session_id}
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.9",
            "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
            "Referer": "https://www.azleg.gov/azlegwp/",
            "User-Agent": USER_AGENT,
        }
        req = self.post(
            url=session_form_url,
            data=form,
            cookies=session_cookies,
            headers=headers,
            allow_redirects=True,
        )
        session_cookies.update(dict(req.cookies))

        bill_list_url = "https://www.azleg.gov/bills/"

        page = self.get(bill_list_url, timeout=80, cookies=session_cookies).content
        # There's an errant close-comment that browsers handle
        # but LXML gets really confused.
        page = page.replace(b"--!>", b"-->")
        page = html.fromstring(page)
        assert (
            len(page.xpath(f"//option[@value={session_id} and @selected]")) == 1
        ), "Session ID not in bill list"

        bill_rows = []
        chambers = [chamber] if chamber else ["upper", "lower"]
        # Accumulated across both chamber tables before the diff below, since a requested
        # bill_no only appears in one of them -- diffing per chamber would warn about every
        # Senate target while scraping the House table, and vice versa.
        matched_bill_nos = set()
        for chamber in chambers:
            if chamber == "lower":
                bill_rows = page.xpath('//div[@name="HBTable"]//tbody//tr')
            else:
                bill_rows = page.xpath('//div[@name="SBTable"]//tbody//tr')
            for row in bill_rows:
                bill_id = row.xpath("th/a/text()")[0]
                if bill_nos:
                    # Same inline normalization used to build bill_nos above, so the diff
                    # can't fire off a spacing/case difference.
                    bill_no_key = re.sub(r"\s", "", bill_id).upper()
                    if bill_no_key not in bill_nos:
                        continue
                    matched_bill_nos.add(bill_no_key)
                yield from self.scrape_bill(
                    chamber, session, bill_id, session_id, start_dt=start_dt
                )

        # OPEN-123: a requested bill_no matching nothing used to produce a clean exit with
        # zero bills scraped, which during a targeted backfill is indistinguishable from
        # "that bill had nothing to recover". Warns rather than raises so one bad number
        # doesn't abort the rest of the requested set.
        if bill_nos:
            for missing in sorted(bill_nos - matched_bill_nos):
                self.warning(
                    f"Requested bill_no '{missing}' not found in session {session}"
                )

        # TODO: MBTable - Non-bill Misc Motions?

    def get_bill_type(self, bill_id):
        for key in utils.bill_types:
            if key in bill_id.lower():
                return utils.bill_types[key]
        return None
