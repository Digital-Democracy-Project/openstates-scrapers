import datetime
import json
import re

import lxml.etree
from openstates.scrape import Scraper, Bill, VoteEvent
from classify_motion import classify_motion
from . import actions
from .voter_names import voters
from utils import LXMLMixin

# the action that only records who asked for a roll call ("Roll Call, Requested by Sen. White"); the vote itself is
# a separate action, "Roll Call, requested by Senator White, Failed -- ..." (OPEN-1492)
ROLL_CALL_REQUEST_RE = re.compile(r"^roll call, requested by sen\.", re.IGNORECASE)


def action_before_roll_call(actions, i):
    """The action just before the roll call at actions[i], passing over a roll-call request line.

    The Senate lists the request line either side of the vote, and a bare "Roll Call, requested by Senator X"
    text does not say what was voted on, so the classifier needs the action the vote was taken on (OPEN-1393, OPEN-1492).
    """
    for earlier in reversed(actions[:i]):
        text = re.sub(r"<.*?>", "", earlier.get("FullStatus") or "").strip()
        if not ROLL_CALL_REQUEST_RE.match(text):
            return text
    return None


# OPEN-1068: the roll call's action line the vote was taken on, passing over the lines that only frame a roll call: the
# Senate's request line and the House's "Rep. X demanded yeas and nays".
DEMAND_RE = re.compile(r"demanded yeas and nays\s*$", re.IGNORECASE)

# An amendment roll call. The Senate's own text says it ("Proposal of amendment agreed to on roll call, requested by ...",
# "... motion to amend ... disagreed to on roll call"); the House's text is the generic "Which was agreed to / disagreed to
# on a Roll Call", and so is the Senate's bare "Roll Call, requested by Senator X", so the action before them says it:
# "Rep. X moved to amend the bill / the report of the Committee on Y", "First division of amendment agreed to",
# "Motion to substitute proposal of amendment agreed to", "Pending third reading, Senator X proposal of amendment,
# disagreed to", "Proposal of amendment not agreed to". Read from the 151 stored roll calls (Mac replica, 2026-12-15).
AMENDMENT_TEXT_RE = re.compile(
    r"^(proposal of amendment (agreed|disagreed)|.*\bmotion to amend\b.* (agreed|disagreed) to on roll call)",
    re.IGNORECASE,
)
AMENDMENT_ACTION_RE = re.compile(
    r"\bmoved to amend the (bill|report)\b"
    r"|^(first|second|third) division of amendment\b"
    r"|^division \d+ of the (proposal of )?amendment\b"
    r"|^motion to substitute proposal of amendment\b"
    r"|^proposal of amendment not agreed to$"
    r"|^pending third reading, .*\bproposal of amendment\b",
    re.IGNORECASE,
)
# A roll call on the vote that orders a bill to its third reading is a second-reading vote even when the line before it
# is an amendment. A vote on concurring in the other chamber's amendment is matched by none of the patterns above and so
# stays unlabelled (the owner, 2026-12-11).
SECOND_READING_VOTE_RE = re.compile(
    r"^(3rd|third) reading (ordered|refused)\b", re.IGNORECASE
)


def subject_before_roll_call(actions, i):
    """The action the roll call at actions[i] was taken on: the one before it, passing over a roll-call request line and a
    "demanded yeas and nays" line."""
    for earlier in reversed(actions[:i]):
        text = re.sub(r"<.*?>", "", earlier.get("FullStatus") or "").strip()
        if not ROLL_CALL_REQUEST_RE.match(text) and not DEMAND_RE.search(text):
            return text
    return None


def is_amendment_vote(motion_text, subject_action):
    """True for a roll call on an amendment (OPEN-1068). The Senate's "Recommendation of amendment by Committee on X" texts
    are not matched on purpose: the broker reads a motion text with "committee" in it and no label as a committee motion
    and keeps it out of a bill's scored scope, and an "amendment" label would change that."""
    if SECOND_READING_VOTE_RE.search(motion_text):
        return False
    return bool(
        AMENDMENT_TEXT_RE.search(motion_text)
        or (subject_action and AMENDMENT_ACTION_RE.search(subject_action))
    )


# OPEN-1606 (the owner, 2026-12-11): Vermont counts a bill (H, S) and a proposal of amendment to the Constitution (PR)
# only; every other resolution (H.R., S.R., J.R.H., J.R.S., H.C.R., S.C.R.) is a statement or housekeeping, whatever its
# roll call says. These are the bill types vt/bills.py assigns from the BillNumber prefix.
COUNTED_BILL_TYPES = frozenset({"bill", "constitutional amendment"})


def vote_classification(motion_text, previous_action, bill_type, subject_action=None):
    """The roll call's classification: the `vt` rules of motion_classification.yaml, then the passage gate.

    A resolution's adoption is never passage (OPEN-1606), so passage is removed when the measure is not a bill or a
    constitutional amendment; the yaml decides what a motion is, this decides what is counted.

    OPEN-1068: a roll call on an amendment that no rule calls passage gets the vocabulary's own "amendment" label, which
    the broker never reads as passage; every other unlabelled roll call stays unlabelled.
    """
    classification = classify_motion("vt", motion_text, bill_action=previous_action)
    if bill_type not in COUNTED_BILL_TYPES:
        classification = [c for c in classification if c != "passage"]
    if not classification and is_amendment_vote(motion_text, subject_action):
        classification = ["amendment"]
    return classification


def visible_link_text(link):
    # the legislature's links carry a screen-reader-only span ("Opens in a new
    # window") that text_content() would append to the name
    return "".join(
        link.xpath(
            "./descendant::text()[not(ancestor::*[contains("
            "concat(' ', normalize-space(@class), ' '), ' sr-only ')])]"
        )
    ).strip()


def version_links(doc):
    """(note, url) for each version link on a bill's status page."""
    out = []
    for link in doc.xpath("//ul[contains(@class,'bill-path')]/li/div/a"):
        version_name = visible_link_text(link)

        # links are either directly to the item ("As Introduced")
        # or a div with the version name "As Introduced" followed by
        # multiple links named "Official" and "Unofficial"
        if "official" in version_name.lower():
            printing_name = link.xpath("parent::div/text()")[0].strip()
            version_name = f"{printing_name} ({version_name})"

        out.append((version_name, link.xpath("@href")[0]))
    return out


class VTBillScraper(Scraper, LXMLMixin):
    def scrape(self, session=None):
        HTML_TAGS_RE = r"<.*?>"

        year_slug = self.jurisdiction.get_year_slug(session)

        # Load all bills and resolutions via the private API
        bills_url = "http://legislature.vermont.gov/bill/loadBillsReleased/{}/".format(
            year_slug
        )
        bills_json = self.get(bills_url).text
        bills = json.loads(bills_json)["data"] or []

        bills_url = (
            "http://legislature.vermont.gov/bill/loadBillsIntroduced/{}/".format(
                year_slug
            )
        )
        bills_json = self.get(bills_url).text
        bills.extend(json.loads(bills_json)["data"] or [])

        resolutions_url = "http://legislature.vermont.gov/bill/loadAllResolutionsByChamber/{}/both".format(
            year_slug
        )
        resolutions_json = self.get(resolutions_url).text
        bills.extend(json.loads(resolutions_json)["data"] or [])

        # Parse the information from each bill
        for info in bills:
            # Strip whitespace from strings
            info = {k: v.strip() for k, v in info.items()}

            # Identify the bill type and chamber
            if info["BillNumber"].startswith("J.R.H."):
                bill_type = "joint resolution"
                bill_chamber = "lower"
            elif info["BillNumber"].startswith("J.R.S."):
                bill_type = "joint resolution"
                bill_chamber = "upper"

            elif info["BillNumber"].startswith("H.C.R."):
                bill_type = "concurrent resolution"
                bill_chamber = "lower"
            elif info["BillNumber"].startswith("S.C.R."):
                bill_type = "concurrent resolution"
                bill_chamber = "upper"

            elif info["BillNumber"].startswith("H.R."):
                bill_type = "resolution"
                bill_chamber = "lower"
            elif info["BillNumber"].startswith("S.R."):
                bill_type = "resolution"
                bill_chamber = "upper"

            elif info["BillNumber"].startswith("PR."):
                bill_type = "constitutional amendment"
                if info["Body"] == "H":
                    bill_chamber = "lower"
                elif info["Body"] == "S":
                    bill_chamber = "upper"
                else:
                    raise AssertionError("Amendment not tied to chamber")

            elif info["BillNumber"].startswith("H."):
                bill_type = "bill"
                bill_chamber = "lower"
            elif info["BillNumber"].startswith("S."):
                bill_type = "bill"
                bill_chamber = "upper"

            else:
                raise AssertionError(
                    "Unknown bill type found: '{}'".format(info["BillNumber"])
                )

            bill_id_original_format = (
                info["BillNumber"].replace(".", "").replace(" ", "")
            )

            bill_id = bill_id_original_format

            # put one space back in between type and number
            bill_id = re.sub(r"([a-zA-Z]+)(\d+)", r"\1 \2", bill_id)

            # Create the bill using its basic information
            bill = Bill(
                identifier=bill_id,
                legislative_session=session,
                chamber=bill_chamber,
                title=info["Title"],
                classification=bill_type,
            )
            if "resolution" in bill_type:
                bill.add_source(resolutions_url)
            else:
                bill.add_source(bills_url)

            # Load the bill's information page to access its metadata
            bill_url = "http://legislature.vermont.gov/bill/status/{0}/{1}".format(
                year_slug, info["BillNumber"]
            )
            doc = self.lxmlize(bill_url)
            bill.add_source(bill_url)

            # Capture sponsors
            sponsors = doc.xpath(
                '//dl[@class="summary-table"]/dt[text()="Sponsor(s)"]/'
                "following-sibling::dd[1]/ul/li[a]"
            )
            sponsor_type = "primary"
            for sponsor in sponsors:
                if sponsor.xpath("span/text()") == ["Additional Sponsors"]:
                    sponsor_type = "cosponsor"
                    continue

                chamber = None
                sponsor_name = sponsor.xpath("a/text()")[0]

                if sponsor_name.startswith("Rep.") or sponsor_name.startswith("House"):
                    chamber = "lower"
                    sponsor_name = sponsor_name.replace("Rep.", "").strip()
                elif sponsor_name.startswith("Sen.") or sponsor_name.startswith(
                    "Senate"
                ):
                    chamber = "upper"
                    sponsor_name = sponsor_name.replace("Sen.", "").strip()
                entity_type = (
                    "organization" if "committee" in sponsor_name else "person"
                )
                if sponsor_name and sponsor_name != "Less…":
                    bill.add_sponsorship(
                        name=sponsor_name,
                        classification=sponsor_type,
                        entity_type=entity_type,
                        primary=(sponsor_type == "primary"),
                        chamber=chamber,
                    )

            for version_name, version_url in version_links(doc):
                bill.add_version_link(
                    note=version_name,
                    url=version_url,
                    media_type="application/pdf",
                )

            # Identify the internal bill ID, used for actions and votes
            # If there is no internal bill ID, then it has no extra information
            try:
                internal_bill_id = re.search(
                    r'"bill/loadBillDetailedStatus/.+?/(\d+)"',
                    lxml.etree.tostring(doc).decode("utf-8"),
                ).group(1)
            except AttributeError:
                self.warning(
                    "Bill {} appears to have no activity".format(info["BillNumber"])
                )
                yield bill
                continue

            # Capture actions
            actions_url = "http://legislature.vermont.gov/bill/loadBillDetailedStatus/{0}/{1}".format(
                year_slug, internal_bill_id
            )
            actions_json = self.get(actions_url)

            # Checks if page actually has json posted
            these_actions = []
            if "json" in actions_json.headers.get("Content-Type"):
                these_actions = json.loads(actions_json.text)["data"] or []
                bill.add_source(actions_url)
            else:
                # likely an error page: skip rather than save the bill with no
                # actions, which would wipe its stored actions on import
                self.warning(
                    "Skipping {}: actions response is not JSON".format(
                        info["BillNumber"]
                    )
                )
                continue

            chambers_passed = set()
            for action in these_actions:
                action = {k: v for k, v in action.items() if v is not None}

                if "Signed by Governor" in action["FullStatus"]:
                    actor = "executive"
                elif action["ChamberCode"] == "H":
                    actor = "lower"
                elif action["ChamberCode"] == "S":
                    actor = "upper"
                else:
                    raise AssertionError("Unknown actor for bill action")

                # Categorize action
                action_classification = actions.categorize_actions(
                    action["FullStatus"].lower()
                )

                # If both an action type and actor were assigned
                if action_classification:
                    action_type = action_classification

                    # if len(action_classification) > 1:
                    # actor = action_classification[1]

                # More action categorization
                # These classifications are done separately because they require more rules
                # in order to correctly classify

                elif actor == "lower" and any(
                    x.lower().startswith("aspassed")
                    for x in action["keywords"].split(";")
                ):
                    action_type = "passage"
                    chambers_passed.add("H")
                elif actor == "upper" and any(
                    x.lower().startswith(" aspassed")
                    or x.lower().startswith("aspassed")
                    for x in action["keywords"].split(";")
                ):
                    action_type = "passage"
                    chambers_passed.add("S")

                elif (
                    "favorable report" in action["FullStatus"].lower()
                    and "by committee" in action["FullStatus"].lower()
                ):
                    action_type = "committee-passage"

                elif (
                    "proposal of amendment" in action["FullStatus"].lower()
                    and "passed" not in action["FullStatus"].lower()
                ):
                    action_type = "amendment-introduction"

                elif (
                    "become law without signature of governor"
                    in action["FullStatus"].lower()
                ):
                    actor = "executive"

                else:
                    action_type = None

                # Manual fix for data error in
                # https://legislature.vermont.gov/bill/status/2020/H.511
                action["StatusDate"] = action["StatusDate"].replace("/0209", "/2019")

                # Manual fix for data error in
                # https://legislature.vermont.gov/bill/status/2020/H.754
                if bill_id == "H 754" and session == "2019-2020":
                    action["StatusDate"] = action["StatusDate"].replace(
                        "/0202", "/2020"
                    )

                # https://legislature.vermont.gov/bill/status/2020/H.942
                if bill_id == "H 942" and session == "2019-2020":
                    action["StatusDate"] = action["StatusDate"].replace(
                        "/0200", "/2020"
                    )

                action_date = datetime.datetime.strftime(
                    datetime.datetime.strptime(action["StatusDate"], "%m/%d/%Y"),
                    "%Y-%m-%d",
                )
                # strftime doesn't always pad year value (%Y)  (https://bugs.python.org/issue32195)
                # and sometimes this state has typos in year part of the StatusDate value
                # which can cause validation errors, so fix leading zeroes if they are missing
                if action_date.find("-") < 4:
                    action_date = ("0" * (4 - action_date.find("-"))) + action_date

                bill.add_action(
                    description=re.sub(HTML_TAGS_RE, "", action["FullStatus"]),
                    date=action_date,
                    chamber=actor,
                    classification=action_type,
                )

            # Capture votes
            # roll calls are the actions that have a VoteHeaderID
            votes_url = (
                "http://legislature.vermont.gov/bill/loadBillRollCalls/{0}/{1}".format(
                    year_slug, internal_bill_id
                )
            )
            bill.add_source(votes_url)

            for i, vote in enumerate(these_actions):
                if not vote.get("VoteHeaderID"):
                    continue
                # the action just before the roll call: a conference report's adoption is told apart from a
                # committee-relief or amendment vote only by it (OPEN-1393), and so is a bare Senate "Roll Call,
                # requested by Senator X" (OPEN-1492)
                previous_action = action_before_roll_call(these_actions, i)
                subject_action = subject_before_roll_call(these_actions, i)
                roll_call_id = vote["VoteHeaderID"]
                roll_call_url = (
                    "http://legislature.vermont.gov/bill/"
                    "loadBillRollCallDetails/{0}/{1}".format(year_slug, roll_call_id)
                )
                roll_call_json = self.get(roll_call_url).text
                roll_call = json.loads(roll_call_json)["data"]

                roll_call_yea = []
                roll_call_nay = []
                roll_call_not_voting = []
                # a surname printed twice in one roll call (two sitting members) is kept with
                # its town and a voter id from the legislature's PersonID (OPEN-1490)
                for option, member_name, voter_id in voters(roll_call):
                    member = (member_name, voter_id)
                    if option == "Yea":
                        roll_call_yea.append(member)
                    elif option == "Nay":
                        roll_call_nay.append(member)
                    else:
                        roll_call_not_voting.append(member)

                if (
                    "Passed -- " in vote["FullStatus"]
                    # seems like we've seen both
                    or "Governor overridden" in vote["FullStatus"]
                    or "Governor overriden" in vote["FullStatus"]
                ):
                    did_pass = True
                elif (
                    "Failed -- " in vote["FullStatus"]
                    or "Veto of the Governor sustained" in vote["FullStatus"]
                ):
                    did_pass = False
                else:
                    raise AssertionError(
                        "Roll call vote result is unclear: " + vote["FullStatus"]
                    )

                # Check vote counts
                yea_count = int(re.search(r"Yeas = (\d+)", vote["FullStatus"]).group(1))
                nay_count = int(re.search(r"Nays = (\d+)", vote["FullStatus"]).group(1))

                vote_start_date = datetime.datetime.strftime(
                    datetime.datetime.strptime(vote["StatusDate"], "%m/%d/%Y"),
                    "%Y-%m-%d",
                )
                motion_text = re.sub(HTML_TAGS_RE, "", vote["FullStatus"]).strip()
                vote_identifer = (
                    vote["StatusDate"] + "--" + motion_text + "--" + roll_call_url
                )
                vote_to_add = VoteEvent(
                    identifier=vote_identifer,
                    bill=bill,
                    chamber=("lower" if vote["ChamberCode"] == "H" else "upper"),
                    start_date=vote_start_date,
                    motion_text=motion_text,
                    result="pass" if did_pass else "fail",
                    # the "vt" block of config/motion_classification.yaml (OPEN-1073); it used to be
                    # "passage" for every roll call, amendment votes included
                    classification=vote_classification(
                        motion_text, previous_action, bill_type, subject_action
                    ),
                    legislative_session=session,
                )
                vote_to_add.add_source(roll_call_url)
                # OPEN-1494: the legislature's own address for this roll call is the vote's key (the
                # address carries the biennium; the 151 stored House and Senate roll calls all have a
                # distinct one), so the importer matches on it and not on the motion text.
                vote_to_add.dedupe_key = roll_call_url

                vote_to_add.set_count("yes", yea_count)
                vote_to_add.set_count("no", nay_count)
                vote_to_add.set_count("not voting", len(roll_call_not_voting))

                for option, members in (
                    ("yes", roll_call_yea),
                    ("no", roll_call_nay),
                    ("not voting", roll_call_not_voting),
                ):
                    for member_name, voter_id in members:
                        vote_to_add.vote(option, member_name)
                        if voter_id:
                            vote_to_add.votes[-1]["voter_id"] = voter_id

                yield vote_to_add

            # Witnesses:
            #   http://legislature.vermont.gov/bill/loadBillWitnessList/{year_slug}/{internal_bill_id}
            witnesses_doc_link_url = (
                "https://legislature.vermont.gov/bill/print/{0}/{1}/witnesses".format(
                    year_slug, bill_id_original_format
                )
            )
            bill.add_document_link(
                note="Witness List", url=witnesses_doc_link_url, media_type="text/html"
            )

            # Conference committee members:
            #   http://legislature.vermont.gov/bill/loadBillConference/{year_slug}/{bill_number}
            conferees_doc_link_url = (
                "https://legislature.vermont.gov/bill/print/{0}/{1}/conference".format(
                    year_slug, bill_id_original_format
                )
            )
            if doc.xpath('//div[@id="conference-members"]//li'):
                bill.add_document_link(
                    note="Conference Committee Members",
                    url=conferees_doc_link_url,
                    media_type="text/html",
                )

            # Committee meetings:
            #   http://legislature.vermont.gov/committee/loadHistoryByBill/{year_slug}?LegislationId={internal_bill_id}
            meetings_doc_link_url = (
                "https://legislature.vermont.gov/bill/print/{0}/{1}/meetings".format(
                    year_slug, bill_id_original_format
                )
            )
            bill.add_document_link(
                note="Committee Meetings",
                url=meetings_doc_link_url,
                media_type="text/html",
            )

            yield bill
