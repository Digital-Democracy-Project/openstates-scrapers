import json
import re

from openstates.scrape import Scraper, Bill, VoteEvent
from openstates.utils.transformers import fix_bill_id

from .actions import categorize_actions
from .read_json import get_json_with_retry
import requests
import scrapelib
import dateutil
import pytz

from classify_motion import classify_motion

# OPEN-694: an amendment roll call, labelled here because config/motion_classification.yaml only
# decides passage. Floor: the "2nd Reading Motion to Amend" action, or a motion naming the amendment
# ("AMD-HB0015.001.003 Romano DO PASS"); committee: the bills API's amendment motions.
AMENDMENT_VOTE = re.compile(
    r"motion to amend|(^|: )\s*amd-|: (be_amended|bill_is_amended_as_follows|further_amend_\w+)$",
    re.I,
)


def vote_classification(bill_action, motion=None):
    """What a roll call decides. The text is "<bill action>: <motion>" on the bills API and the
    bill action alone on the archive API, since the motion ("Do Pass") does not say whether it is
    the second or the third reading. Passage and committee-passage come from the mt block of
    config/motion_classification.yaml, else "amendment" for an amendment roll call, else nothing."""
    text = bill_action or ""
    if motion is not None:
        text = f"{text}: {motion}"
    classification = classify_motion("mt", text)
    if classification:
        return classification
    if AMENDMENT_VOTE.search(text):
        return ["amendment"]
    return []


# OPEN-670: committee roll calls the API lists with voters but no bill status (13 of 13 votes govbot held and we lacked
# in the 2025 session; 45 such rows on those 13 bills, read 2026-12-17). Stored only for the motions this scraper
# already stores when they have a status (the stored Montana committee votes carry only these eight motions);
# "be_amended" (22 of the 45) and "reconsider_previous_action" (2) never have a status and are not stored.
NULL_STATUS_COMMITTEE_MOTIONS = frozenset(
    {
        "do_pass",
        "do_pass_as_amended",
        "be_concurred_in",
        "be_concurred_in_as_amended",
        "to_table",
        "to_take_from_the_table",
        "resolution_adopted",
        "resolution_adopted_as_amended",
    }
)

# OPEN-670: of the 21 null-status committee roll calls stored since #667, four were the SAME vote as a roll call the
# committee entered again with a status (2025 HB 257, SB 404, HB 68, HB 860: same meeting, same motion, every voter in the
# same position, entered 7 s to 267 s apart), so a bill would show the vote twice. A null-status row is dropped ONLY if a
# STATUS-BEARING row of the SAME bill (the same page) has (a) the same standingCommitteeMeeting id, (b) the same
# motion, (c) the same voter-to-position map (positions as the vote loop counts them: YES_BY_PROXY is YES) and
# (d) a time within 10 minutes. Never between two status rows; one voter's position, the meeting or the motion
# differing keeps the row. A genuine second vote of a meeting (2025 HB 55: be_concurred_in 14:45:05, then
# be_concurred_in_as_amended 14:50:22, same 13 voters, a different motion) is kept.
NULL_STATUS_TWIN_WINDOW_SECONDS = 600


def committee_positions(row: dict) -> dict:
    """Each voter's counted position in a committee roll call: the first entry per legislator, as the vote loop reads it."""
    positions = {}
    for v in row["legislatorVotes"]:
        leg_id = (
            v["legislatorId"]
            if "legislatorId" in v
            else v["membership"]["legislatorId"]
        )
        vote_type = v["voteType"] if "voteType" in v else v["committeeVote"]
        if vote_type in ("YES_EXCUSED", "YES_BY_PROXY", "YES_VOTE"):
            vote_type = "YES"
        elif vote_type in ("NO_EXCUSED", "NO_BY_PROXY", "NO_VOTE"):
            vote_type = "NO"
        elif vote_type in ("ABSTAIN", "ABSTAINED"):
            vote_type = "ABSTAIN"
        positions.setdefault(leg_id, vote_type)
    return positions


def committee_roll_calls_with_status(page: list) -> list:
    """(meeting id, motion, time, positions) of the page's committee roll calls that have voters and a bill status."""
    calls = []
    for row in page:
        if (
            isinstance(row, dict)
            and row.get("billStatusId")
            and row.get("legislatorVotes")
            and (row.get("standingCommitteeMeeting") or {}).get("id") is not None
        ):
            calls.append(
                (
                    row["standingCommitteeMeeting"]["id"],
                    row["motion"],
                    dateutil.parser.parse(row["voteTime"]),
                    committee_positions(row),
                )
            )
    return calls


def is_twin_of_status_roll_call(row: dict, status_calls: list) -> bool:
    """True if a null-status committee roll call repeats one of the bill's roll calls that has a status."""
    meeting_id = row["standingCommitteeMeeting"].get("id")
    if meeting_id is None:
        return False
    when = dateutil.parser.parse(row["voteTime"])
    positions = committee_positions(row)
    return any(
        meeting_id == c_meeting
        and row["motion"] == c_motion
        and positions == c_positions
        and abs((when - c_when).total_seconds()) <= NULL_STATUS_TWIN_WINDOW_SECONDS
        for c_meeting, c_motion, c_when, c_positions in status_calls
    )


# OPEN-1618 (Ramon 2026-12-12): Montana counts bills only. HB and SB (amendment and referendum bills are bills too) carry
# "passage"; a resolution of every kind (HJ/SJ joint, HR/SR simple, which includes the Senate's confirmations of the
# Governor's appointees) does not. The motion text is the same for a bill and a resolution ("Do Pass", "Do Adopt",
# "Do Concur"), so the broker cannot tell them apart: the bill's own prefix decides here. Read on the govbot 2025 data
# (HB, SB, HJ, SJ, HR, SR only); any other prefix (a draft "LC nnnn", a bill type with a C) stays a bill.
RESOLUTION_PREFIX = re.compile(r"^\s*[HS][JR]", re.I)


def bills_only_classification(bill_id, classification):
    """The labels of a roll call on bill `bill_id`, minus "passage" for a resolution. Only the passage label goes: the
    committee_passage and amendment labels of a resolution's roll call stay."""
    if bill_id and RESOLUTION_PREFIX.match(bill_id):
        return [label for label in classification if label != "passage"]
    return classification


# OPEN-1772 (Ramon, /ask-me 2026-12-20: "Yes, count them as that chamber's vote"): a bill that dies in a chamber on a lost
# second-reading vote counts that lost vote as the chamber's passage vote. Second reading is otherwise unlabelled (the mt
# block of config/motion_classification.yaml). This one exception depends on the bill's other roll calls, so it is a
# settle step like Utah's (ut/bills.py settle_second_readings, OPEN-875) in reverse: Utah clears a typing a later vote
# supersedes, this adds one when nothing else is the chamber's vote. A second-reading roll call has "2nd Reading" in its
# bill action and a whole-chamber motion ("Do Pass", "Do Concur", "Do Adopt", "... As Amended"), not an amendment, a
# postponement, a reconsideration or a take-from-committee motion. It is lost by the result already read from the
# roll call, so no result changes. Resolutions stay out (OPEN-1618): bills only.
SECOND_READING_ACTION = re.compile(r"^\([hs]\) 2nd reading\b", re.I)
WHOLE_CHAMBER_MOTION = re.compile(r"^do (pass|concur|adopt)( as amended)?$", re.I)


def _is_second_reading_vote(vote):
    """True for a bill's whole-chamber roll call on second reading (not an amendment, postponement or other motion)."""
    return bool(
        SECOND_READING_ACTION.match((vote.bill_action or "").strip())
        and WHOLE_CHAMBER_MOTION.match((vote.motion_text or "").strip())
    )


def settle_failed_second_readings(votes):
    """Gives the passage typing to the last lost second-reading roll call of each chamber on a bill, unless that chamber
    already has a passage roll call on it (a third reading) or a later second-reading roll call of its own passed (the
    lost vote was reversed, so it did not end the bill there). `votes` are all the roll calls scraped for one bill,
    floor and committee, in any order."""
    # chamber -> (start date, position, roll call) of its last lost second reading
    lost = {}
    for position, vote in enumerate(votes):
        if (
            vote.result == "fail"
            and not vote.motion_classification
            and not RESOLUTION_PREFIX.match(vote.bill_identifier or "")
            and _is_second_reading_vote(vote)
        ):
            chamber = vote.organization
            if chamber not in lost or (vote.start_date, position) >= lost[chamber][:2]:
                lost[chamber] = (vote.start_date, position, vote)
    for chamber, (when, _, vote) in lost.items():
        if not any(
            other.organization == chamber
            and (
                "passage" in other.motion_classification
                or (
                    other.result == "pass"
                    and other.start_date >= when
                    and _is_second_reading_vote(other)
                )
            )
            for other in votes
        ):
            vote.motion_classification = ["passage"]


# OPEN-801: a version's name says its stage. The legislature names each text's file after the bill and its
# version number ("HB0477_1.pdf" ... "HB0477_5.pdf", then "HB0477_X.pdf"), and the LC draft after its draft
# number ("LC0382.pdf"). Read on 2025 and 2027 bills (api.legmt.gov and the texts themselves, 2026-11-23):
# _1 is the text as introduced ("HB 477.1", "INTRODUCED BY ..."); each later number is the bill reprinted after
# an amendment (SB 260's _2 after its Senate committee report, _3 after the House committee's, _4 after a House
# 2nd reading amendment; of the 1,078 later numbers of 2025, 729 follow a committee report and 102 a 2nd reading),
# or printed at enrolling as the text passed (154: SB 1's _3 is byte-identical to its _X), so they rank just
# before it; _X (or _x before 2021) is the enrolled act ("AN ACT ..."). The LC file is the drafted
# bill before introduction ("_____ BILL NO. _____"), the site's "LC Text". "SB0260_X(3).pdf" is a later upload
# of the same version (the bill page lists it under "SB0260_X.pdf"), so it is another link of that version; it
# can hold a later text (SB 116's newest _X upload carries the governor's amendments), and core reads a version's
# last link by URL, which is its newest upload. Any other file keeps its own name.
VERSION_FILE = re.compile(r"[A-Z]{2}\d{4}_([1-9]\d*|X)(?:\(\d+\))?\.pdf", re.I)
LC_FILE = re.compile(r"LC\d{4}(?:\(\d+\))?\.pdf", re.I)


def version_name(file_name: str) -> str:
    if LC_FILE.fullmatch(file_name):
        return "Bill Draft"
    version = VERSION_FILE.fullmatch(file_name)
    if not version:
        return file_name
    number = version.group(1).upper()
    if number == "X":
        return "Enrolled"
    if number == "1":
        return "Introduced"
    return f"Amended Version {int(number)}"


# OPEN-851: a status name carries no outcome ("(H) 3rd Reading" reads the same passed or failed); the status row's
# `result` field holds it. Its 21 values in 2025 (66,235 status rows of 4,495 bills, api.legmt.gov, 2026-11-24) are
# written in the legislature's own words, the ones its archive API used for 2023 and before ("(H) 3rd Reading
# Passed", "(H) 3rd Reading Failed", "(S) 2nd Reading Not Concurred", "(H) Committee Executive Action--Bill Passed
# as Amended", "(S) 3rd Reading Conference Committee Report Adopted", "(H) 2nd Reading Motion to Amend Carried").
# "" means the status name already says it ("(H) Tabled in Committee"). A value not listed here keeps its own
# words, so it is never dropped.
OUTCOME_WORDS = {
    "BILL_PASSED": "Passed",
    "BILL_PASSED_AS_AMENDED": "Passed as Amended",
    "BILL_NOT_PASSED": "Not Passed",
    "BILL_NOT_PASSED_AS_AMENDED": "Not Passed as Amended",
    "BILL_CONCURRED": "Concurred",
    "BILL_CONCURRED_AS_AMENDED": "Concurred as Amended",
    "BILL_NOT_CONCURRED": "Not Concurred",
    "BILL_NOT_CONCURRED_AS_AMENDED": "Not Concurred as Amended",
    "RESOLUTION_ADOPTED": "Adopted",
    "RESOLUTION_ADOPTED_AS_AMENDED": "Adopted as Amended",
    "RESOLUTION_FAILED": "Not Adopted",
    "REPORT_ADOPTED": "Adopted",
    "REPORT_REJECTED": "Rejected",
    "MOTION_CARRIED": "Carried",
    "MOTION_FAILED": "Failed",
    "REVOTE_ON_PREVIOUS_ACTION": "Carried",
    "NO_REVOTE_ON_PREVIOUS_ACTION": "Failed",
    "VETO_OVERRIDDEN": "Passed",
    "VETO_NOT_OVERRIDDEN": "Failed",
    "BILL_TABLED": "",
    "BILL_REMOVED_FROM_TABLE": "",
}
OUTCOME_YES = {
    "BILL_PASSED",
    "BILL_PASSED_AS_AMENDED",
    "BILL_CONCURRED",
    "BILL_CONCURRED_AS_AMENDED",
    "RESOLUTION_ADOPTED",
    "RESOLUTION_ADOPTED_AS_AMENDED",
    "REPORT_ADOPTED",
    "VETO_OVERRIDDEN",
}
OUTCOME_NO = {
    "BILL_NOT_PASSED",
    "BILL_NOT_PASSED_AS_AMENDED",
    "BILL_NOT_CONCURRED",
    "BILL_NOT_CONCURRED_AS_AMENDED",
    "RESOLUTION_FAILED",
    "REPORT_REJECTED",
    "VETO_NOT_OVERRIDDEN",
}
STATUS_PREFIX = re.compile(r"\((?:H|S|LC)\) ")
COMMITTEE_ACTION = re.compile(r"Committee (?:Executive Action|Report)")
# the third reading is the chamber's final vote (OPEN-694's motion rules): on the bill, the other chamber's
# amendments or a conference report; the governor's amendments are not passage. Only the bill's own third
# reading lost is the bill's failure.
THIRD_READING = re.compile(
    r"3rd Reading(?:; 2nd Chamber Vote Required| Senate Amendments| House Amendments"
    r"| (?:Free )?Conference Committee Report)?"
)
BILL_THIRD_READING = re.compile(r"3rd Reading(?:; 2nd Chamber Vote Required)?")


def action_outcome(name: str, result, committee_passed: bool = False) -> tuple:
    """The words a status row's result adds to its name, and the labels it decides: (words, labels).

    Committee: "--Bill Passed" (committee-passage) or "--Bill Not Passed" (committee-failure), as the archive API
    wrote it. Third reading: passage, or failure when the bill's own third reading is lost ("3rd Reading Failed",
    the archive's words). A simple resolution is adopted on 2nd reading (passage). Veto override passed or failed.
    `committee_passed`: the same committee's last executive action on the bill passed it (see the report below).
    """
    if not result:
        return "", []
    status = STATUS_PREFIX.sub("", name, count=1)
    if COMMITTEE_ACTION.fullmatch(status):
        # a committee report's "concurred in as amended" is filed as BILL_NOT_CONCURRED_AS_AMENDED: all 273 such
        # 2025 rows follow the same committee's passing executive action (270 BILL_CONCURRED_AS_AMENDED), 248 go
        # on to be concurred in on 2nd reading, and no report row says BILL_CONCURRED_AS_AMENDED. Without that
        # passing executive action the value is kept as written.
        if (
            status == "Committee Report"
            and result == "BILL_NOT_CONCURRED_AS_AMENDED"
            and committee_passed
        ):
            result = "BILL_CONCURRED_AS_AMENDED"
        if result in OUTCOME_WORDS:
            kind = result.split("_", 1)[0].title()
            words = f"--{kind} {OUTCOME_WORDS[result]}"
        else:
            words = f"--{result.replace('_', ' ').title()}"
        if result in OUTCOME_YES:
            return words, ["committee-passage"]
        if result in OUTCOME_NO:
            return words, ["committee-failure"]
        return words, []

    words = OUTCOME_WORDS.get(result, result.replace("_", " ").title())
    labels = []
    if THIRD_READING.fullmatch(status):
        if result in OUTCOME_YES:
            labels = ["passage"]
        elif result in OUTCOME_NO and BILL_THIRD_READING.fullmatch(status):
            words, labels = "Failed", ["failure"]
    elif status == "2nd Reading" and result.startswith("RESOLUTION_"):
        if result in OUTCOME_YES:
            labels = ["passage"]
        elif result in OUTCOME_NO:
            labels = ["failure"]
    elif status == "Veto Override":
        if result in OUTCOME_YES:
            labels = ["veto-override-passage"]
        elif result in OUTCOME_NO:
            labels = ["veto-override-failure"]
    return (f" {words}" if words else ""), labels


# OPEN-952: a roll call's result is the outcome its bill action states, not yeas > nays. Some Montana bills need
# more than a majority (a constitutional amendment, 2025 HB 316: 33-17 in the Senate is short of two thirds), and the
# legislature records that vote as lost: "(S) 3rd Reading Failed; 2nd House Vote Required" (the archive API's words),
# "(S) 3rd Reading; 2nd Chamber Vote Required" with no result (the bills API's, the second vote being the retry
# of a first that fell short). Only a final vote (a passage roll call) and a bare floor motion take it; every other
# roll call keeps yeas > nays (a motion to amend or concur is carried when its yeas win, whatever the amendment did).
STATED_FAILED = re.compile(r"\b(?:Failed|Not (?:Passed|Concurred|Adopted)|Rejected)\b")
STATED_PASSED = re.compile(r"\b(?:Passed|Concurred|Adopted|Carried)\b")
# a floor motion on its own ("(H) Motion Failed": a motion to take a bill from a committee, which needs 60 votes)
BARE_MOTION = re.compile(r"\((?:H|S)\) Motion (?:Failed|Carried)")
SECOND_VOTE_REQUIRED = re.compile(r"; 2nd (?:House|Chamber) Vote Required")


def vote_result(classification, action_text, yes, no) -> str:
    """The result of a roll call, "pass" or "fail": a passage vote (or a bare floor motion) takes the outcome its action
    text states, else (no outcome stated, or any other roll call) yeas > nays. An action that says a second vote
    is required and states no outcome is a first vote that fell short. A stated pass needs yeas > nays too."""
    if action_text and (
        "passage" in classification or BARE_MOTION.fullmatch(action_text)
    ):
        if STATED_FAILED.search(action_text):
            return "fail"
        if STATED_PASSED.search(action_text):
            # OPEN-1663: the bills API words a lost or tied third reading "3rd Reading Concurred" too (2025: Senate
            # HB 176 23-27, HB 557, HB 827 25-25, HB 856, HB 93; House SB 150, SB 15; each bill died in process). No
            # Montana vote passes without more yeas than nays, so a stated pass on a lost tally is a loss.
            return "pass" if yes > no else "fail"
        if SECOND_VOTE_REQUIRED.search(action_text):
            return "fail"
    return "pass" if yes > no else "fail"


class MTBillScraper(Scraper):
    tz = pytz.timezone("America/Denver")
    results_per_page = 100

    session_ord = None
    mt_session_id = None

    bill_chambers = {
        "H": "lower",
        "S": "upper",
        "L": "legislature",  # draft requests
    }

    bill_types = {"B": "bill", "J": "joint resolution", "R": "resolution", "C": "bill"}

    # OPEN-1015: an item with no bill number is a legislative draft request ("LC nnnn"), not yet a filed bill. It is kept
    # and stored, and labelled as what it is, like Massachusetts' reports and Hawaii's governor's messages, so it is not
    # listed, counted, staged "Introduced", polled or scored as a bill; once a number is assigned the numbered bill
    # replaces it (add_related_bill below) and takes its place.
    draft_request_type = "draft request"

    # legislator and action lookup tables for populating votes
    legislators_by_id = {}
    actions_by_id = {}
    # OPEN-952: the same actions with the outcome words added ("(S) 3rd Reading Failed"), for a roll call's result
    action_text_by_id = {}

    # OPEN-670: the importer keeps one bill per (session, identifier), after it spaces and unpads the identifier
    # ("LC0970" -> "LC 970"), and stops the whole load (DuplicateItemError, nothing written) when two scraped items
    # reach the same one. The scraper therefore emits the first item of each such identifier and skips the rest.
    # seen_identifiers: normalized identifier -> hash of the row first read for it
    # duplicate_identifiers: normalized identifier -> True when a repeat's row differed from the first
    seen_identifiers = None
    duplicate_identifiers = None

    def first_of_identifier(self, bill_id, row):
        """True when this row is the first for its identifier in this scrape; a repeat is counted and skipped."""
        if self.seen_identifiers is None:
            self.seen_identifiers, self.duplicate_identifiers = {}, {}
        key = fix_bill_id(bill_id)
        digest = hash(json.dumps(row, sort_keys=True, default=str))
        if key not in self.seen_identifiers:
            self.seen_identifiers[key] = digest
            return True
        differs = self.seen_identifiers[key] != digest
        self.duplicate_identifiers[key] = (
            self.duplicate_identifiers.get(key, False) or differs
        )
        return False

    def report_duplicate_identifiers(self):
        dups = self.duplicate_identifiers or {}
        if dups:
            differing = sorted(k for k, differs in dups.items() if differs)
            self.warning(
                f"MT: {len(dups)} duplicate bill identifiers skipped (kept the first row read, "
                f"{len(differing)} of them had a different row from the first: {', '.join(differing[:20])}): "
                f"{', '.join(sorted(dups)[:20])}"
            )

    def scrape(self, session=None):
        self.seen_identifiers, self.duplicate_identifiers = {}, {}

        for i in self.jurisdiction.legislative_sessions:
            if i["identifier"] == session:
                self.session_ord = i.get("extras", {}).get("legislatureOrdinal", None)
                self.mt_session_id = i["_scraped_name"]
                self.session_year = i["start_date"][0:4]
                self.new_api_session_identifier = i.get("extras", {}).get(
                    "newAPIIdentifier", None
                )

        # MT appears to have two sets of endpoints to its API: archive and [non-archive]
        # if we are missing a new_api_identifier for the session, use the archive endpoint
        if self.new_api_session_identifier is None:
            yield from self.scrape_archive_list_page(session, 0)
            self.report_duplicate_identifiers()
        else:
            # Get prerequisite data
            self.scrape_standing_committees()
            self.scrape_non_standing_committees()
            self.scrape_requesting_agencies()
            self.scrape_legislators()

            # scrape bills (TODO: votes)
            yield from self.scrape_list_page(session, 0)
            self.report_duplicate_identifiers()

    def legislator_term(self, legislator):
        """The term that holds a legislator's chamber, district, party, position and dates (OPEN-1741).

        Since 2026-12 the feed keeps those in `legislativeTerms`, not on the record. Choose the term of the legislature
        being scraped, else the latest by start date. A record without `legislativeTerms` (the old flat shape) is its own
        term. No usable term gives an empty one (the fields then stay None).
        """
        terms = legislator.get("legislativeTerms")
        if terms is None:
            return legislator
        terms = [t for t in terms if t]
        if self.session_ord is not None:
            same = [
                t
                for t in terms
                if str((t.get("legislature") or {}).get("ordinals"))
                == str(self.session_ord)
            ]
            terms = same or terms
        if not terms:
            return {}
        return max(terms, key=lambda t: t.get("startDate") or "")

    def scrape_legislators(self):
        self.legislators = []
        url = "https://api.legmt.gov/legislators/v1/legislators"
        response = get_json_with_retry(url)

        missing_start = []
        # OPEN-670: the 2026-12-17 nightly died on KeyError 'chamber' one record after the startDate one. Only id and
        # the names are read from self.legislators (sponsor and requester names); the other fields are carried along.
        # A record that lacks one of them (chamber, party, district, email, position) keeps the name and gets None.
        # OPEN-1741: those fields now live in each person's `legislativeTerms` (all 238 records on 2026-12-17), read below.
        missing_other = {}
        for legislator in response:
            # OPEN-1737: a record can come without startDate (the 2026-12-16 nightly died on one). The dates are only
            # carried along in this list (nothing reads them), so a missing one stays None; no date is invented.
            term = self.legislator_term(legislator)
            if term.get("startDate") is None:
                missing_start.append(legislator.get("id"))
            chamber = term.get("chamber")
            party = (term.get("politicalParty") or {}).get("name")
            district = (term.get("district") or {}).get("number")
            email = legislator.get("emailAddress")
            for field, value in (
                ("chamber", chamber),
                ("politicalParty", party),
                ("district", district),
                ("emailAddress", email),
            ):
                if value is None:
                    missing_other.setdefault(field, []).append(legislator.get("id"))
            self.legislators.append(
                {
                    "id": legislator["id"],
                    "first_name": legislator["firstName"],
                    "last_name": legislator["lastName"],
                    "middle_name": legislator.get("middleName"),
                    "start_date": term.get("startDate"),
                    "end_date": term.get("endDate"),
                    "chamber": None
                    if chamber is None
                    else "upper"
                    if chamber == "SENATE"
                    else "lower",
                    "party": party,
                    "district": district,
                    "email": email,
                    "legislative_position": term.get("position") or None,
                }
            )

            display_name = " ".join(
                filter(
                    None,
                    [
                        legislator.get("namePrefix"),
                        legislator["firstName"],
                        legislator.get("middleName"),
                        legislator["lastName"],
                        legislator.get("nameSuffix"),
                    ],
                )
            )

            self.legislators_by_id[str(legislator["id"])] = display_name

        if missing_start:
            self.warning(
                "MT legislators feed: %d record(s) without startDate, start_date left empty: ids %s",
                len(missing_start),
                missing_start,
            )
        for field, ids in missing_other.items():
            self.warning(
                "MT legislators feed: %d record(s) without %s, left empty (name kept): ids %s",
                len(ids),
                field,
                ids,
            )

    def scrape_requesting_agencies(self):
        self.requesting_agencies = []
        url = "https://api.legmt.gov/legislators/v1/organizations"
        response = get_json_with_retry(url)

        for agency in response:
            self.requesting_agencies.append(
                {
                    "id": agency["id"],
                    "name": agency["name"],
                    "type": agency["type"],
                }
            )

    def scrape_non_standing_committees(self):
        self.non_standing_committees = []
        url = "https://api.legmt.gov/committees/v1/nonStandingCommittees/search"
        params = {"limit": 500, "offset": 0}
        json_data = {"legislatureIds": [self.new_api_session_identifier]}
        response = requests.post(url, params=params, json=json_data).json()

        for committee in response["content"]:
            cmte_code = committee["committeeDetails"]["committeeCode"]
            self.non_standing_committees.append(
                {
                    "id": committee["id"],
                    "committee_code_id": cmte_code["id"],
                    "name": cmte_code["name"],
                    "code": cmte_code["code"],
                    "type": cmte_code["committeeType"]["description"],
                }
            )

    def scrape_standing_committees(self):
        self.standing_committees = []
        url = f"https://api.legmt.gov/committees/v1/standingCommittees/findBySessionId?sessionId={self.new_api_session_identifier}"
        response = get_json_with_retry(url)

        for committee in response:
            cmte_code = committee["committeeDetails"]["committeeCode"]
            self.standing_committees.append(
                {
                    "id": committee["id"],
                    "committee_code_id": cmte_code["id"],
                    "name": cmte_code["name"],
                    "chamber": committee["chamber"],
                    "code": cmte_code["code"],
                }
            )

    def scrape_list_page(self, session, page_num: int):
        self.info(f"Scraping page {str(page_num)}")
        params = {
            "limit": "1000",
            "offset": str(page_num),
            "sort": ["billType.code,desc", "billNumber,asc", "draft.draftNumber,asc"],
        }

        json_data = {
            "sessionIds": [self.new_api_session_identifier],
        }

        response = self.post(
            "https://api.legmt.gov/bills/v1/bills/search", params=params, json=json_data
        ).json()

        for row in response["content"]:
            is_draft = False
            if row["billNumber"]:
                bill_id = f"{row['billType']['code']} {row['billNumber']}"
            else:
                bill_id = row["draft"]["draftNumber"]
                is_draft = True
            if not self.first_of_identifier(bill_id, row):
                continue

            chamber = self.bill_chambers[bill_id[0]]
            title = row["draft"]["shortTitle"]
            bill = Bill(
                bill_id,
                legislative_session=session,
                chamber=chamber,
                title=title,
                classification=self.draft_request_type
                if is_draft
                else self.bill_types[bill_id[1]],
            )

            bills_base_url = "https://bills.legmt.gov/#"
            if is_draft:
                source_url = f"{bills_base_url}/lc/bill/{self.new_api_session_identifier}/{row['draft']['draftNumber']}"
            else:
                source_url = (
                    f"{bills_base_url}/laws/bill/{self.new_api_session_identifier}/{row['draft']['draftNumber']}"
                    f"?open_tab=sum"
                )
            bill.add_source(source_url)

            if not is_draft:
                # attempt to add a bill relation to the LC/draft version of this bill
                bill.add_related_bill(row["draft"]["draftNumber"], session, "replaces")

            self.scrape_actions(bill, row)
            self.scrape_extras(bill, row)
            self.scrape_subjects(bill, row)

            if not is_draft:
                self.scrape_versions(bill, row["billType"]["code"], row["billNumber"])
                if row["draft"]["fiscalNote"]:
                    self.scrape_fiscal_note(
                        bill, row["billType"]["code"], row["billNumber"]
                    )
            self.scrape_lc_versions(bill, row["draft"]["draftNumber"])

            if row["sponsorId"]:
                for legislator in self.legislators:
                    if row["sponsorId"] == legislator["id"]:
                        sponsor_name = (
                            f"{legislator['first_name']} {legislator['last_name']}"
                        )
                        bill.add_sponsorship(
                            sponsor_name,
                            classification="primary",
                            entity_type="person",
                            primary=True,
                        )

            yield bill
            # LC drafts have no floor or committee votes
            if not is_draft:
                # held back until the bill's last roll call is known (OPEN-1772)
                votes = list(self.scrape_votes(bill, str(row["id"])))
                votes += self.scrape_committee_votes(bill, str(row["id"]))
                settle_failed_second_readings(votes)
                yield from votes

        if response["totalPages"] > page_num + 1:
            yield from self.scrape_list_page(session, page_num + 1)

    def scrape_actions(self, bill: Bill, row: dict):
        # OPEN-851: each committee's last executive action result on this bill, for its report
        executive_results = {}
        for action in row["draft"]["billStatuses"]:
            name = action["billStatusCode"]["name"]
            # Try to add committee Name to description where applicable
            standing_committee_id = action["standingCommitteeId"]
            committee = None

            if standing_committee_id:
                committee = next(
                    (
                        comm
                        for comm in self.standing_committees
                        if comm.get("id") == standing_committee_id
                    ),
                    None,
                )
            # OPEN-851: the outcome follows the name ("(H) 3rd Reading Passed"), before the committee
            result = action.get("result")
            if result and result not in OUTCOME_WORDS:
                self.warning(
                    f"Unknown Montana status result {result} on {bill.identifier}"
                )
            # (statuses come oldest first: all 4,495 bills of 2025)
            if name.endswith("Committee Executive Action"):
                executive_results[standing_committee_id] = result
            words, outcome_labels = action_outcome(
                name,
                result,
                committee_passed=executive_results.get(standing_committee_id)
                in OUTCOME_YES,
            )
            description = f"{name}{words}"
            if committee:
                description = f"{description} - {committee['name']}"

            when = dateutil.parser.parse(action["timeStamp"])
            when = self.tz.localize(when)
            if "(H)" in name:
                chamber = "lower"
            elif "(S)" in name:
                chamber = "upper"
            else:
                chamber = "legislature"

            bill.add_action(
                description,
                date=when,
                chamber=chamber,
                classification=categorize_actions(name) + outcome_labels,
            )

            # we want to be able to look up the action name later for votes
            self.actions_by_id[str(action["id"])] = name
            self.action_text_by_id[str(action["id"])] = f"{name}{words}"

    def scrape_extras(self, bill: Bill, row: dict):
        bill.extras["bill_draft_number"] = row["draft"]["draftNumber"]

        # MT-specific data point of legislation requester (by_request_of)
        requester_type = row["draft"]["requesterType"]
        requester_id = row["draft"]["requesterId"]
        if requester_type == "LEGISLATOR":
            for legislator in self.legislators:
                if requester_id == legislator["id"]:
                    bill.extras[
                        "by_request_of"
                    ] = f"{legislator['first_name']} {legislator['last_name']}"
        elif requester_type == "AGENCY":
            for agency in self.requesting_agencies:
                if requester_id == agency["id"]:
                    bill.extras["by_request_of"] = agency["name"]
        elif requester_type == "NON_STANDING_COMMITTEE":
            for committee in self.non_standing_committees:
                if requester_id == committee["id"]:
                    bill.extras["by_request_of"] = committee["name"]

        # legal citation
        # TODO verify this still works with new API, currently no data populates this field
        if row["sessionLawChapterNumber"]:
            cite = f"{self.session_year} Chapter {row['sessionLawChapterNumber']}, {bill.identifier}"
            bill.add_citation("Montanta Chapter Laws", cite, "chapter")

    def scrape_subjects(self, bill: Bill, row: dict):
        for subject in row["draft"]["subjects"]:
            bill.add_subject(subject["subjectCode"]["description"])

    def scrape_archive_list_page(self, session, page_num: int):
        self.info(f"Scraping page {str(page_num)}")
        params = {
            "limit": str(self.results_per_page),
            "offset": str(page_num),
        }

        json_data = {
            "sessionId": self.mt_session_id,
            # "sortBy": "billNumber", # it appears that giving no sort defaults to revcron
        }

        page = requests.post(
            "https://api.legmt.gov/archive/v1/bills/search",
            params=params,
            json=json_data,
        ).json()

        for row in page["bills"]["content"]:
            is_draft = False
            if row["billNumber"]:
                bill_id = f"{row['billType']} {row['billNumber']}"
            else:
                bill_id = row["id"]["billDraftNumber"]
                is_draft = True
            if not self.first_of_identifier(bill_id, row):
                continue

            chamber = self.bill_chambers[bill_id[0]]
            title = row["shortTitle"]
            bill = Bill(
                bill_id,
                legislative_session=session,
                chamber=chamber,
                title=title,
                classification=self.draft_request_type
                if is_draft
                else self.bill_types[bill_id[1]],
            )
            bill.add_source(
                f"https://bills.legmt.gov/#/bill/{self.mt_session_id}/{row['id']['billDraftNumber']}"
            )

            yield from self.scrape_archive_actions(bill, row)
            self.scrape_archive_extras(bill, row)
            self.scrape_archive_subjects(bill, row)

            if not is_draft:
                self.scrape_versions(bill, row["billType"], row["billNumber"])

            if row["hasFiscalNote"]:
                self.scrape_fiscal_note(bill, row["billType"], row["billNumber"])

            if row["coSponsor"]:
                print(row["coSponsor"])
                raise Exception("COSPONSOR HERE WRITE THE CODE BASED ON JSON VALUE")

            for sponsor in row["primarySponsorBillRoles"]:
                sponsor_name = f"{sponsor['lawEntity']['firstName']} {sponsor['lawEntity']['lastName']}"
                bill.add_sponsorship(
                    sponsor_name,
                    classification="primary",
                    entity_type="person",
                    primary=True,
                )

            yield bill

        if page["bills"]["totalPages"] > page_num:
            yield from self.scrape_archive_list_page(session, page_num + 1)

    def scrape_archive_actions(self, bill: Bill, row: dict):
        keys_seen = set()
        for action in row["billActions"]:
            name = action["actionType"]["description"]
            when = dateutil.parser.parse(action["date"])
            when = self.tz.localize(when)
            if "(H)" in name:
                chamber = "lower"
            elif "(S)" in name:
                chamber = "upper"
            else:
                chamber = "legislature"

            bill.add_action(
                name,
                date=when,
                chamber=chamber,
                classification=categorize_actions(name),
            )

            if action["yesVotes"] or action["noVotes"]:
                classification = vote_classification(name)
                vote = VoteEvent(
                    start_date=when,
                    motion_text=name,
                    bill_action=name,
                    result=vote_result(
                        classification,
                        name,
                        int(action["yesVotes"]),
                        int(action["noVotes"]),
                    ),
                    chamber=chamber,
                    bill=bill,
                    # OPEN-1618: the result above is read from the unfiltered label, so it does not change
                    classification=bills_only_classification(
                        bill.identifier, classification
                    ),
                )

                vote.set_count("yes", int(action["yesVotes"]))
                vote.set_count("no", int(action["noVotes"]))
                vote.add_source(bill.sources[0]["url"])
                # OPEN-760: a floor vote carries its chamber's roll-call number for the session ("H2534",
                # "S1204"), the vote's dedupe_key with the bill's page (session, bill); a committee vote has none
                # and keeps the importer's match on motion + time + chamber
                if action.get("voteSeq"):
                    vote.dedupe_key = f"{bill.sources[0]['url']}#{action['voteSeq']}"
                    if vote.dedupe_key in keys_seen:
                        continue
                    keys_seen.add(vote.dedupe_key)
                yield vote

    def scrape_archive_extras(self, bill: Bill, row: dict):
        bill.extras["bill_draft_number"] = row["id"]["billDraftNumber"]

        # this is a for loop but there's only ever one entity
        for requester in row["requestOf"]:
            if requester["lawEntity"]:
                bill.extras["by_request_of"] = requester["lawEntity"]["lastName"]
            elif requester["legislator"]:
                bill.extras[
                    "by_request_of"
                ] = f"{requester['legislator']['firstName']} {requester['legislator']['lastName']}"

        if row["sessionLawChapterNumber"]:
            cite = f"{self.session_year} Chapter {row['sessionLawChapterNumber']}, {bill.identifier}"
            bill.add_citation("Montanta Chapter Laws", cite, "chapter")

    def scrape_fiscal_note(self, bill: Bill, bill_type: str, bill_number: str):
        url = f"https://api.legmt.gov/docs/v1/documents/getBillFiscalNotes?legislatureOrdinal={self.session_ord}&sessionOrdinal={self.mt_session_id}&billType={bill_type}&billNumber={bill_number}"
        try:
            page = self.get(url).json()
        except scrapelib.HTTPError:
            # no data = 404 instead of empty json
            return

        for doc_row in page:
            doc_url = f"https://api.legmt.gov/docs/v1/documents/getContent?documentId={str(doc_row['id'])}"
            bill.add_document_link(
                f"Fiscal Note: {doc_row['fileName']}",
                doc_url,
                media_type="application/pdf",
                on_duplicate="ignore",
            )

    def scrape_archive_subjects(self, bill: Bill, row: dict):
        for subject in row["subjects"]:
            bill.add_subject(subject["subject"]["description"])

    def scrape_versions(self, bill: Bill, bill_type: str, bill_number: str):
        for endpoint in ["Versions", "Amendments", "Other"]:
            url = f"https://api.legmt.gov/docs/v1/documents/getBill{endpoint}?legislatureOrdinal={self.session_ord}&sessionOrdinal={self.mt_session_id}&billType={bill_type}&billNumber={bill_number}"
            try:
                page = self.get(url).json()
            except scrapelib.HTTPError:
                # no data = 404 instead of empty json
                continue

            # TODO: this url returns binary data without the correct content type header,
            # we could POST to https://api.legmt.gov/docs/v1/documents/shortPdfUrl?documentId=2710 and get back a better
            # GET url, but is that worth 5x the requests?
            for doc_row in page:
                doc_url = f"https://api.legmt.gov/docs/v1/documents/getContent?documentId={str(doc_row['id'])}"
                if endpoint != "Versions":
                    # OPEN-801: amendments ("HB0313.001.001.pdf", "..._Amendments-in-Context_final-full.pdf") and
                    # the governor's veto papers ("HB0217GovVeto.pdf") are not texts of the bill
                    bill.add_document_link(
                        doc_row["fileName"],
                        doc_url,
                        media_type="application/pdf",
                        on_duplicate="ignore",
                    )
                    continue
                bill.add_version_link(
                    version_name(doc_row["fileName"]),
                    doc_url,
                    media_type="application/pdf",
                    on_duplicate="ignore",
                )

    def scrape_lc_versions(self, bill: Bill, lc_number: str):
        lc_docs_url = f"https://api.legmt.gov/docs/v1/documents/getBillLcs?legislatureOrdinal={self.session_ord}&sessionOrdinal={self.mt_session_id}&lcnumber={lc_number}"
        try:
            response = self.get(lc_docs_url).json()
        except scrapelib.HTTPError:
            # no data = 404 instead of empty json
            return

        # TODO: this url returns binary data without the correct content type header,
        # we could POST to https://api.legmt.gov/docs/v1/documents/shortPdfUrl?documentId=2710 and get back a better
        # GET url, but is that worth 5x the requests?
        for doc_row in response:
            doc_url = f"https://api.legmt.gov/docs/v1/documents/getContent?documentId={str(doc_row['id'])}"
            bill.add_version_link(
                version_name(doc_row["fileName"]),
                doc_url,
                media_type="application/pdf",
                on_duplicate="ignore",
            )

    def scrape_votes(self, bill: Bill, bill_id: str):
        yield from self.scrape_votes_page(
            f"https://api.legmt.gov/bills/v1/votes/findByBillId?billId={bill_id}",
            bill,
        )

    def scrape_committee_votes(self, bill: Bill, bill_id: str):
        yield from self.scrape_votes_page(
            f"https://api.legmt.gov/committees/v1/executiveActions/findByBillId?billId={bill_id}",
            bill,
        )

    # this scrapes both regular and committee votes, which have slightly different json
    def scrape_votes_page(self, vote_url: str, bill: Bill):
        try:
            page = self.get(vote_url).json()
        except scrapelib.HTTPError:
            # no data = 404 instead of empty json
            return

        keys_seen = set()
        status_calls = committee_roll_calls_with_status(page)
        for row in page:
            # OPEN-760: the API's vote id with the page it came from is the vote's dedupe_key. Floor votes
            # (bills/v1/votes) and committee votes (committees/v1/executiveActions) are numbered separately, so
            # one bill's floor and committee votes can share an id; the page tells them apart. A vote the page
            # lists twice is kept once.
            dedupe_key = f"{vote_url}#{row['id']}"
            if dedupe_key in keys_seen:
                continue
            # at least one example where this value is "null" in source
            # https://api.legmt.gov/bills/v1/votes/findByBillId?billId=2308
            motion = row["motion"] if row["motion"] else "Unknown"

            # the API sometimes repeats a legislator's vote under a new record id
            # (e.g. executiveActions billId=724, id 4221 lists all 21 members twice)
            # so keep only the first vote per legislator
            seen = set()
            legislator_votes = []
            for v in row["legislatorVotes"]:
                leg_id = (
                    v["legislatorId"]
                    if "legislatorId" in v
                    else v["membership"]["legislatorId"]
                )
                if leg_id not in seen:
                    seen.add(leg_id)
                    legislator_votes.append(v)
            row["legislatorVotes"] = legislator_votes

            counts = {
                "YES": 0,
                "NO": 0,
                "ABSENT": 0,
                "EXCUSED": 0,
                "ABSTAIN": 0,
            }
            for v in row["legislatorVotes"]:
                vote_type_key = "voteType" if "voteType" in v else "committeeVote"
                # validation doesn't allow hybrid votes eg YES_EXCUSED, YES_BY_PROXY
                # so translate these to YES and NO
                if v[vote_type_key] in ("YES_EXCUSED", "YES_BY_PROXY", "YES_VOTE"):
                    counts["YES"] += 1
                elif v[vote_type_key] in ("NO_EXCUSED", "NO_BY_PROXY", "NO_VOTE"):
                    counts["NO"] += 1
                elif v[vote_type_key] in ("ABSTAIN", "ABSTAINED"):
                    counts["ABSTAIN"] += 1
                else:
                    if v[vote_type_key] not in counts:
                        self.warning(
                            f"Unknown vote type {v[vote_type_key]} found at {vote_url}"
                        )
                    else:
                        counts[v[vote_type_key]] += 1

            status_id = None  # the bill action this roll call belongs to, for its stated outcome

            # regular vs committee votes
            if "billStatus" in row and row["billStatus"] and "id" in row["billStatus"]:
                status_id = str(row["billStatus"]["id"])
                if str(row["billStatus"]["id"]) in self.actions_by_id:
                    bill_action = self.actions_by_id[str(row["billStatus"]["id"])]
                else:
                    # somehow earlier part of scrape didn't find this action
                    # see if we can find the action in the Vote's copy of the bill data
                    # OPEN-670: the vote's `bill` object has no `draft` key in the live feed (read 2026-12-17), so
                    # every step is a .get: with no copy of the statuses the vote is stored with no bill action
                    statuses = ((row.get("bill") or {}).get("draft") or {}).get(
                        "billStatuses"
                    ) or []
                    action_names = [
                        status["billStatusCode"]["name"]
                        for status in statuses
                        if status.get("id") == row["billStatus"]["id"]
                        and (status.get("billStatusCode") or {}).get("name")
                    ]
                    if len(action_names) > 0:
                        bill_action = action_names[0]
                    else:
                        self.warning(
                            f"Unable to find Vote's bill action matching {str(row['billStatus']['id'])} for vote {row['id']} on {vote_url}"
                        )
                        bill_action = None

                if (
                    "billStatusCode" in row["billStatus"]
                    and "chamber" in row["billStatus"]["billStatusCode"]
                ):
                    chamber = (
                        "lower"
                        if row["billStatus"]["billStatusCode"]["chamber"] == "HOUSE"
                        else "upper"
                    )
                elif "systemId" in row and "chamber" in row["systemId"]:
                    chamber = (
                        "lower" if row["systemId"]["chamber"] == "HOUSE" else "upper"
                    )
                else:
                    chamber = None
                when = dateutil.parser.parse(row["dateTime"])
            elif "standingCommitteeMeeting" in row:
                if not row["legislatorVotes"]:
                    # voice vote, skip it there's no data
                    self.info(f"Skipping voice vote {row['id']}")
                    continue
                if not row["billStatusId"] and (
                    row["motion"] not in NULL_STATUS_COMMITTEE_MOTIONS
                ):
                    # OPEN-670: a roll call with voters but no bill status is kept (below) only for the motions
                    # that are stored when they do have a status; an amendment roll call ("be_amended") never has one
                    self.info(
                        f"Skipping committee roll call {row['id']} with no status"
                    )
                    continue

                if not row["billStatusId"] and is_twin_of_status_roll_call(
                    row, status_calls
                ):
                    # OPEN-670: the same vote as a roll call of this bill that has a status (see
                    # NULL_STATUS_TWIN_WINDOW_SECONDS): stored once, with its status
                    self.info(
                        f"Skipping committee roll call {row['id']}: repeats a roll call with a status"
                    )
                    continue

                chamber = (
                    "lower"
                    if row["standingCommitteeMeeting"]["standingCommittee"]["chamber"]
                    == "HOUSE"
                    else "upper"
                )
                if not row["billStatusId"]:
                    # OPEN-670: no status, so no bill action to link (a roll call the committee entered
                    # without one, or a second entry of a vote); the vote still counts, under its own key
                    status_id = None
                    bill_action = None
                elif str(row["billStatusId"]) in self.actions_by_id:
                    status_id = str(row["billStatusId"])
                    bill_action = self.actions_by_id[status_id]
                else:
                    status_id = str(row["billStatusId"])
                    self.warning(
                        f"Unable to find bill action {str(row['billStatusId'])}"
                    )
                    bill_action = None
                when = dateutil.parser.parse(row["voteTime"])
            elif "billStatus" in row and row["billStatus"] is None:
                # Possibly when voting on a crossover bill?
                # see the third entry on https://api.legmt.gov/bills/v1/votes/findByBillId?billId=559
                bill_action = None
                when = dateutil.parser.parse(row["dateTime"])
                chamber = "lower" if row["systemId"]["chamber"] == "HOUSE" else "upper"
            else:
                self.warning(
                    f"Found MT vote with neither an action nor a meeting. {vote_url}"
                )
                continue

            when = self.tz.localize(when)
            vote_id = f"{bill.legislative_session}-{bill.identifier}-{str(row['id'])}"

            classification = vote_classification(bill_action, motion)
            vote = VoteEvent(
                identifier=vote_id,
                start_date=when,
                motion_text=motion,
                bill_action=bill_action,
                result=vote_result(
                    classification,
                    self.action_text_by_id.get(status_id, bill_action),
                    counts["YES"],
                    counts["NO"],
                ),
                chamber=chamber,
                bill=bill,
                # OPEN-1618: the result above is read from the unfiltered label, so it does not change
                classification=bills_only_classification(
                    bill.identifier, classification
                ),
            )

            vote.dedupe_key = dedupe_key
            for count_key in counts.keys():
                vote.set_count(count_key.lower(), counts[count_key])
            vote.add_source(bill.sources[0]["url"])

            for v in row["legislatorVotes"]:
                leg_id = (
                    v["legislatorId"]
                    if "legislatorId" in v
                    else v["membership"]["legislatorId"]
                )
                voter = self.legislators_by_id[str(leg_id)]
                vote_type_key = "voteType" if "voteType" in v else "committeeVote"

                if "YES" in v[vote_type_key]:
                    vote.yes(voter)
                elif "NO" in v[vote_type_key]:
                    vote.no(voter)
                elif v[vote_type_key] == "ABSENT":
                    vote.vote("absent", voter)
                elif v[vote_type_key] == "EXCUSED":
                    vote.vote("excused", voter)
                elif v[vote_type_key] == "ABSTAINED":
                    vote.vote("abstain", voter)
                else:
                    self.warning(
                        f"Could not match vote {vote_id} option for legislator vote: {v}"
                    )
                    vote.vote("other", voter)

            keys_seen.add(dedupe_key)
            yield vote
