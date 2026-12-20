import re

import dateutil
import json
import lxml
import os
import pytz
import urllib3

from openstates.exceptions import EmptyScrape
from openstates.scrape import Scraper, Bill, VoteEvent
from classify_motion import classify_motion
from utils.votes import safe_lookup, count_only_vote
from .actions import Categorizer
from openstates.utils.transformers import fix_bill_id

# OPEN-1078: the Senate's tied floor votes. LIS lists the 40 senators (and, in one line's text, "Chair: Yea"), never the
# Lieutenant Governor's tie-breaking vote, so a 20-20 tally is not the result. The result is what the legislature's own
# action says: "Passed Senate (20-Y 20-N 0-A)", "House substitute agreed to by Senate (20-Y 20-N 0-A)", "Senate concurred
# in Governor's recommendation (19-Y 19-N 0-A)" (9 stored 2026 votes, all stored "fail" although the bills went on).
# Every other tie stays "fail": a committee's "Failed to report" and any wording that is not a Senate passage or agreement.
# The "agreed to by Senate" forms are anchored on what was agreed to: a stored "Reconsideration of Defeated action agreed
# to by Senate" or "Reconsider receding from amendment agreed to by Senate" only mentions an earlier agreement.
SENATE_TIE_PASSED_RE = re.compile(
    r"^(read third time and )?passed senate\b"
    r"|^(house|senate) (substitute|amendment)s? agreed to by senate\b"
    r"|^conference report agreed to by senate\b"
    r"|^senate concurred in\b",
    re.IGNORECASE,
)


# OPEN-1749: LIS prints a vote's tally as "(30-Y 9-N 0-A)"; a few rows drop the abstain part or the opening bracket.
VOTE_TALLY_RE = re.compile(
    r"(\d+)\s*-\s*Y\s+(\d+)\s*-\s*N(?:\s+(\d+)\s*-\s*A)?", re.IGNORECASE
)


def parse_vote_tally(text):
    """(yes, no, abstain) from LIS's VoteTally text, or None when it has no Y-N counts ("(Voice Vote)", empty)."""
    m = VOTE_TALLY_RE.search(text or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


def tie_result(chamber, motion_text):
    """ "pass" for a tied Senate floor vote whose own wording says it passed or was agreed to, else "fail"."""
    if chamber == "upper" and SENATE_TIE_PASSED_RE.search(motion_text or ""):
        return "pass"
    return "fail"


# OPEN-646 (PLAN-companion-lineage §5.3): Virginia states a bill's links inside its summary (the LIS feed's
# LegislationSummary; there is no link field): "This bill is identical to SB 1." (553 bills of 2026), "This bill
# incorporates HB 122.", "This bill was incorporated into SB 780.". Ramon, 2026-11-20 ("Yes, same rule"): "identical
# to" is a companion, as for Congress and Florida (D1); the others are related. "identical to relevant provisions of"
# names only part of the bill, so it is related too. The legislature's own words are the label (OPEN-640).
_VA_BILL = r"(?:HB|SB|HJ|SJ|HR|SR)\s*\d+"
_VA_BILL_LIST = rf"{_VA_BILL}(?:\s*(?:,\s*and|,|and)\s*{_VA_BILL})*"
_VA_SUMMARY_LINKS = [
    # (pattern, relation_type, label); the partial wording is tried before the whole-bill one
    (
        re.compile(rf"\bidentical to relevant provisions of ({_VA_BILL_LIST})", re.I),
        "related",
        "identical to relevant provisions of",
    ),
    (
        re.compile(
            rf"(?<!not )(?<!not necessarily )\bidentical to (?:both )?({_VA_BILL_LIST})",
            re.I,
        ),
        "companion",
        "identical to",
    ),
    (re.compile(rf"\bincorporates ({_VA_BILL_LIST})", re.I), "related", "incorporates"),
    (
        re.compile(rf"\bwas incorporated into ({_VA_BILL_LIST})", re.I),
        "related",
        "was incorporated into",
    ),
]


def summary_links(summary):
    """OPEN-646: the bills a Virginia summary links to, as (identifier, relation_type, label), each bill once (the
    first wording that names it wins, so a partial "identical to relevant provisions of" is never also a companion)."""
    links, seen = [], set()
    for pattern, relation_type, label in _VA_SUMMARY_LINKS:
        for match in pattern.finditer(summary or ""):
            for number in re.findall(_VA_BILL, match.group(1), re.I):
                identifier = fix_bill_id(re.sub(r"\s+", "", number.upper()))
                if identifier not in seen:
                    seen.add(identifier)
                    links.append((identifier, relation_type, label))
    return links


urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

four_digit_regex = re.compile("[0-9]{4}")


class VaBillScraper(Scraper):
    tz = pytz.timezone("America/New_York")
    headers: object = {}
    base_url: str = "https://lis.virginia.gov"
    session_code: str = ""
    categorizer = Categorizer()

    chamber_map = {
        "S": "upper",
        "H": "lower",
    }

    vote_map = {
        "Y": "yes",
        "N": "no",
        "X": "not voting",
        "A": "abstain",
        "V": "other",
    }

    ref_num_map: object = {}

    # we can also scrape a "chunk" of all available bills by specifying an integer 1-12 (inclusive)
    # chunks are available to split up this long, slow scrape into 12 smaller scrapes
    # os-update va bills --scrape scrape_chunk_number=1
    # this trades off comprehensivity for limited scope of failure/faster time to recovery

    # bill_no can be set to one bill or a comma-separated list to target just those,
    # skipping the four expensive per-bill detail calls for every other bill in the session
    # os-update va bills --scrape session=<code> bill_no=HB30,SB12
    # not expected to be combined with scrape_chunk_number -- each is an independent,
    # alternative way to narrow a scrape
    def scrape(self, session=None, scrape_chunk_number=None, start=None, bill_no=None):
        start_dt = None
        if start:
            try:
                start_dt = dateutil.parser.parse(start).replace(tzinfo=None)
            except Exception:
                self.warning(f"Invalid start= '{start}', doing full scrape")

        # OPEN-220: deliberately keyed on whether start_dt actually parsed, not on whether
        # start= was passed at all -- an unparseable start= already falls back to a full
        # scrape above (with its own warning), so it must not be treated as incremental here
        # either; the EmptyScrape guard below only applies to a real cutoff-based scrape.
        is_incremental = start_dt is not None

        bill_nos = None
        if bill_no:
            bill_nos = {
                re.sub(r"\s", "", b).upper() for b in bill_no.split(",") if b.strip()
            }

        for i in self.jurisdiction.legislative_sessions:
            if i["identifier"] == session:
                self.session_code = i["extras"]["session_code"]

        if not os.getenv("VA_API_KEY"):
            self.error(
                "Virginia requires an LIS api key. Register at https://lis.virginia.gov/developers \n API key registration can take days, the csv_bills scraper works without one."
            )
            return

        self.headers = {
            "x-oxylabs-force-headers": "1",
            "WebAPIKey": os.getenv("VA_API_KEY"),
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        # If we don't IncludeFailed, we will only get a subset of legislation
        body = {"SessionCode": self.session_code, "IncludeFailed": True}

        page = self.post(
            f"{self.base_url}/Legislation/api/getlegislationlistasync",
            headers=self.headers,
            json=body,
        ).json()

        # The list repeats a bill once per summary version (same LegislationID),
        # which scraped it and its votes several times. Keep the latest row.
        bill_list = list({r["LegislationID"]: r for r in page["Legislations"]}.values())
        # if scrape_chunk_number is specified, we are being asked to scrape
        # only a specific chunk of the total bills
        # let's use 1-based counting so we're not doing scrape_chunk_number=0
        if scrape_chunk_number:
            # divide up the  into 12 equal-sized lists
            chunk_size = len(bill_list) // 12 if len(bill_list) >= 12 else 1
            if len(bill_list) % 12 > 0:
                chunk_size += 1
            bill_chunks = [
                bill_list[i : i + chunk_size]
                for i in range(0, len(bill_list), chunk_size)
            ]
            chunk_number = int(scrape_chunk_number)

            bill_list = bill_chunks[chunk_number - 1]

        # OPEN-220: candidates_seen counts real, non-duplicate bill_no= targeted rows from
        # the API response; newer_than_cutoff counts how many of those actually passed the
        # existing "nothing changed since start_dt" check below (i.e. were not skipped by
        # the `continue` a few lines down). See the EmptyScrape guard at the end of this
        # method for what the distinction is for -- mirrors usa/bills.py's OPEN-216 fix,
        # applying the same round-1 pm-review lesson from that PR up front: this deliberately
        # does NOT key off whether a bill was actually yielded, since a real per-bill failure
        # further down (in add_versions/add_sponsors/add_votes) must still surface as a hard
        # failure rather than being swallowed as a benign no-op.
        scrape_stats = {"candidates_seen": 0, "newer_than_cutoff": 0}

        seen_bill_ids = set()
        matched_bill_nos = set()
        for row in bill_list:
            if row["LegislationNumber"] in seen_bill_ids:
                self.warning(
                    f"Duplicate bill {row['LegislationNumber']} in API response, skipping"
                )
                continue
            seen_bill_ids.add(row["LegislationNumber"])

            normalized_bill_no = re.sub(r"\s", "", row["LegislationNumber"]).upper()
            if bill_nos:
                if normalized_bill_no not in bill_nos:
                    continue
                matched_bill_nos.add(normalized_bill_no)

            scrape_stats["candidates_seen"] += 1

            # the short title on the VA site is 'description',
            # LegislationTitle is on top of all the versions
            title = row["Description"]
            # these properties can occasionally be null
            if row["LegislationTitle"] is not None:
                subtitle = self.text_from_html(row["LegislationTitle"])
            else:
                subtitle = None
            if row["LegislationSummary"] is not None:
                description = self.text_from_html(row["LegislationSummary"])
            else:
                description = None

            bill = Bill(
                row["LegislationNumber"],
                session,
                title,
                chamber=self.chamber_map[row["ChamberCode"]],
                classification=self.classify_bill(row),
            )

            events = self._fetch_events(row["LegislationID"])
            self.add_actions(bill, events)

            if start_dt:
                event_dates = [e["EventDate"] for e in events if e.get("EventDate")]
                if event_dates:
                    latest = max(
                        dateutil.parser.parse(d).replace(tzinfo=None)
                        for d in event_dates
                    )
                    if latest <= start_dt:
                        # Nothing's changed since our cutoff -- skip this bill entirely rather
                        # than yielding a partially-populated one. Found 2026-07-28: yielding it
                        # anyway (with only actions + source set) handed the importer a bill
                        # with zero versions/sponsors/votes/abstracts, and openstates-core's
                        # importer treats "scrape found zero of these" as "delete whatever's
                        # already in the database" for that bill -- silently wiping every
                        # unchanged VA bill's already-good data on each incremental run (same
                        # bug as ut/bills.py, fixed the same way; see
                        # ddp-open-states/PLAN-open-states.md for the full writeup). Not
                        # yielding at all leaves the existing database row untouched.
                        continue

                # OPEN-220: reached only when this candidate was NOT skipped by the cutoff
                # check above -- either because it has real events newer than start_dt, or
                # because it has no event history to compare at all (in which case the
                # existing code above already lets it through unconditionally).
                scrape_stats["newer_than_cutoff"] += 1

            self.add_versions(bill, row["LegislationID"])
            self.add_carryover_related_bill(bill)
            self.add_sponsors(bill, row["LegislationID"])
            yield from self.add_votes(bill, row["LegislationID"])
            if subtitle is not None:
                bill.add_abstract(subtitle, note="title")
            if description is not None:
                bill.add_abstract(description, row["SummaryVersion"])
                own = fix_bill_id(bill.identifier)
                for identifier, relation_type, label in summary_links(description):
                    if identifier != own:
                        bill.add_related_bill(
                            identifier, session, relation_type, label=label
                        )

            bill.extras["VA_LEG_ID"] = row["LegislationID"]

            bill.add_source(
                f"https://lis.virginia.gov/bill-details/{self.session_code}/{row['LegislationNumber']}"
            )

            yield bill

        if bill_nos:
            for missing in sorted(bill_nos - matched_bill_nos):
                self.warning(
                    f"Requested bill_no '{missing}' not found in session {session}"
                )

        # OPEN-220: openstates-core's do_scrape() hard-fails with ScrapeError whenever a
        # scrape yields nothing -- but a real incremental window with zero changed bills is
        # a normal, expected outcome, not a failure. Mirrors usa/bills.py's OPEN-216 fix and
        # ut/bills.py's original EmptyScrape precedent. Deliberately narrow, matching both:
        #   - only for a real incremental run (is_incremental) -- a full scrape (no start=,
        #     or an unparseable start= that already fell back to a full scrape above)
        #     finding nothing is still worth a hard failure, unchanged.
        #   - never when bill_no= targeting is active -- that already has its own, different
        #     zero-match handling (the warning immediately above, matching USA's OPEN-123
        #     pattern); this check would only ever be reached with bill_nos unset regardless,
        #     but the condition is spelled out explicitly rather than relied upon implicitly.
        #   - only when candidates_seen > 0 -- i.e. the API actually returned real bill rows
        #     to consider. A missing VA_API_KEY (the `return` above, before bill_list is even
        #     fetched) or a getlegislationlistasync failure leaves candidates_seen at 0, so
        #     that failure mode still falls through to do_scrape()'s normal ScrapeError
        #     rather than being mistaken for "nothing changed".
        #   - only when newer_than_cutoff is 0 -- i.e. every real candidate was genuinely
        #     filtered out by the "nothing changed since start_dt" check. Deliberately NOT
        #     keyed on whether a bill was actually yielded: a real failure further down (in
        #     add_versions/add_sponsors/add_votes, all of which run after this counter is
        #     incremented) must still surface as a hard failure, not be swallowed here --
        #     the exact bug pm-review round 1 caught in usa/bills.py's first attempt at this
        #     same fix, applied proactively here instead of repeating it.
        if (
            is_incremental
            and not bill_nos
            and scrape_stats["candidates_seen"]
            and not scrape_stats["newer_than_cutoff"]
        ):
            self.info(
                f"OPEN-220: incremental scrape (session={session!r}, start_dt={start_dt!r}) "
                f"saw {scrape_stats['candidates_seen']} candidate(s), none newer than the "
                "cutoff -- treating as a benign no-op via EmptyScrape."
            )
            raise EmptyScrape

    def _fetch_events(self, legislation_id: str):
        body = {
            "sessionCode": self.session_code,
            "legislationID": legislation_id,
        }
        page = self.get(
            f"{self.base_url}/LegislationEvent/api/getlegislationeventbylegislationidasync",
            params=body,
            headers=self.headers,
        ).json()
        return page["LegislationEvents"]

    def add_actions(self, bill: Bill, events: list):
        for row in events:
            when = dateutil.parser.parse(row["EventDate"]).date()
            description = row["Description"]
            if not description and row["VoteTally"]:
                description = f"Vote {row['VoteTally']}"

            if description:
                action_attr = self.categorizer.categorize(description)
                classification = action_attr["classification"]

                if not row["ChamberCode"] and row["ActorType"] == "Governor":
                    chamber = "executive"
                elif not row["ChamberCode"] and row["ActorType"] == "Conference":
                    chamber = "legislature"
                elif row["ChamberCode"]:
                    chamber = self.chamber_map[row["ChamberCode"]]
                else:
                    chamber = "legislature"
                    self.logger.warning(
                        f"Encountered unexpected action actor for {bill.identifier} "
                        f"LegislationEventID {row['LegislationEventID']}"
                    )
                bill.add_action(
                    chamber=chamber,
                    description=description,
                    date=when,
                    classification=classification,
                )
            else:
                self.logger.warning(
                    f"Could not add action due to missing description for {bill.identifier} LegislataionEventID {row['LegislationEventID']}"
                )

            # map reference numbers back to their actions for impact filenames
            # HB9F122.PDF > { 'HB9F122' => "Impact statement from DPB (HB9)" }
            if row["ReferenceNumber"] and row["ReferenceNumber"].strip() != "":
                ref_num = row["ReferenceNumber"].split(".")[0].strip()
                self.ref_num_map[ref_num] = row["Description"]

    def add_carryover_related_bill(self, bill: Bill):
        # Many bills are carried from one session to the next
        # but this does not apply to special sessions
        if four_digit_regex.fullmatch(bill.legislative_session) is not None:
            prior_session = int(bill.legislative_session) - 1
        else:
            return

        has_carryover_action = False
        for action in bill.actions:
            if (
                f"continued to {bill.legislative_session}"
                in action["description"].lower()
            ):
                has_carryover_action = True

        if has_carryover_action:
            bill.add_related_bill(bill.identifier, f"{prior_session}", "prior-session")

    def add_sponsors(self, bill: Bill, legislation_id: str):
        page = self.get(
            f"{self.base_url}/LegislationPatron/api/GetLegislationPatronsByIdAsync/{legislation_id}",
            headers=self.headers,
        ).json()
        sponsors = page["Patrons"]
        for row in sponsors:
            primary = True if row["Name"] == "Chief Patron" else False
            bill.add_sponsorship(
                row["MemberDisplayName"],
                chamber=self.chamber_map[row["ChamberCode"]],
                entity_type="person",
                classification="primary" if primary else "cosponsor",
                primary=primary,
            )

    def add_versions(self, bill: Bill, legislation_id: str):
        body = {
            "sessionCode": self.session_code,
            "legislationID": legislation_id,
        }
        response = self.get(
            f"{self.base_url}/LegislationText/api/getlegislationtextbyidasync",
            params=body,
            headers=self.headers,
        )
        # occasionally this returns empty response, HTTP 204
        if len(response.text) == 0:
            return

        page = response.json()

        # The API occasionally returns an unexpected shape (e.g. a bare string or
        # error body) instead of the expected object. Guard so one malformed
        # response skips versions for this bill instead of aborting the whole
        # VA scrape with `TypeError: string indices must be integers`.
        if not isinstance(page, dict) or not isinstance(page.get("TextsList"), list):
            self.warning(
                f"unexpected legislation-text response for {legislation_id}; "
                f"skipping versions"
            )
            return

        for row in page["TextsList"]:
            # Since the 2025 LIS relaunch, a version can carry multiple
            # PDF/HTML files (e.g. lis.blob.core.windows.net/files/*.PDF).
            # Add a version link for each one instead of just the first.
            for pdf in row["PDFFile"] or []:
                bill.add_version_link(
                    row["Description"],
                    pdf["FileURL"],
                    media_type="application/pdf",
                    on_duplicate="ignore",
                )

            for html in row["HTMLFile"] or []:
                bill.add_version_link(
                    row["Description"],
                    html["FileURL"],
                    media_type="text/html",
                    on_duplicate="ignore",
                )

            # A version with no PDFFile/HTMLFile (committee and subcommittee
            # amendment papers, some still-prefiled texts) carries its text only
            # inline as DraftText, which is not a URL we can hand off. An older
            # fallback linked the legacylis.virginia.gov full-text page for the
            # BILL; that page answers 200 with "the document you requested does
            # not exist or is not available", so the archive stored a blank
            # error document. OPEN-1773: on the replica every legacylis link
            # ever stored (2026: 4, 2026S1: 1, 2027: 74) is an error document,
            # none ever held text. No link is emitted for such a row.
            if not row["PDFFile"] and not row["HTMLFile"] and row.get("DraftText"):
                self.info(
                    f"{bill.identifier}: version {row['Description']!r} has only "
                    f"inline draft text; no linkable document, skipped"
                )

            if row["ImpactFile"]:
                for impact in row["ImpactFile"]:
                    # map 241HB9F122 => HB9F122
                    # however somtimes ReferenceNumber does NOT have a weird prefix
                    if impact["ReferenceNumber"][3:] in self.ref_num_map:
                        action = self.ref_num_map[impact["ReferenceNumber"][3:]]
                    elif impact["ReferenceNumber"] in self.ref_num_map:
                        action = self.ref_num_map[impact["ReferenceNumber"]]
                    else:
                        action = "Unknown"
                    bill.add_document_link(
                        action, impact["FileURL"], media_type="application/pdf"
                    )

    def add_votes(self, bill: Bill, legislation_id: str):
        body = {
            "sessionCode": self.session_code,
            "legislationID": legislation_id,
        }

        vote_page_url = f"{self.base_url}/Vote/api/getvotebyidasync"
        page = self.get(
            vote_page_url,
            params=body,
            headers=self.headers,
        ).content

        if not page:
            return

        page = json.loads(page)

        vote_ids_processed = set()
        votes_processed = set()
        for row in page["Votes"]:
            if row["VoteID"] in vote_ids_processed:
                # there tends to be lots of duplicates of votes in this page["Votes"] list, no idea why
                continue
            if row["PassFail"] or row["IsVoice"] is not True:
                vote_date = dateutil.parser.parse(row["VoteDate"]).date()

                # Our historical votes have mostly used the bill action descrioption, so we stick with this
                bill_action = row["LegislationActionDescription"]
                if bill_action is None:
                    # The top-level field is null on current LIS data; the bill's
                    # action text lives on its VoteLegislation entry instead
                    bill_action = next(
                        (
                            vl["LegislationActionDescription"]
                            for vl in row.get("VoteLegislation") or []
                            if vl.get("LegislationNumber")
                            == bill.identifier.replace(" ", "")
                            and vl.get("LegislationActionDescription")
                        ),
                        None,
                    )
                motion_text = bill_action
                if motion_text is None and row["VoteActionDescription"]:
                    # VoteActionDescription doesn't seem as user friendly, when looking at the text values.
                    # A lot of "H Vote:" values
                    motion_text = row["VoteActionDescription"]
                elif motion_text is None:
                    # second layer of fallback :(
                    motion_text = "Unknown motion"
                    self.logger.warning(
                        f"Failed to get motion text for {bill} vote on {vote_date}"
                    )

                # the api returns 'Continued to %NextSessionYear% in Finance' so fix that
                motion_text = motion_text.replace(
                    "%NextSessionYear%", str(vote_date.year + 1)
                )

                # LIS sometimes records the same committee vote twice under two
                # VoteIDs (same time, description and roll), so skip the repeat
                vote_key = (
                    row["VoteDate"],
                    row["ChamberCode"],
                    row.get("CommitteeName"),
                    row.get("Description"),
                    motion_text,
                    frozenset(
                        (m.get("MemberDisplayName"), m.get("ResponseCode"))
                        for m in row["VoteMember"]
                    ),
                )
                if vote_key in votes_processed:
                    self.info(f"Skipping duplicate vote {row['VoteID']} for {bill}")
                    continue
                votes_processed.add(vote_key)

                v = VoteEvent(
                    start_date=vote_date,
                    motion_text=motion_text,
                    identifier=str(row["VoteID"]),
                    bill_action=bill_action,
                    result="fail",  # placeholder for now
                    chamber=self.chamber_map[row["ChamberCode"]],
                    bill=bill,
                    classification=classify_motion(
                        "va",
                        motion_text,
                        bill_action=bill_action,
                    ),
                )

                if not row["VoteID"]:
                    # I think VoteID is reliable, but just in case let's error
                    self.logger.error(
                        f"Could not process vote. VoteID not found for bill {bill.identifier} vote described as  {row['LegislationActionDescription']}."
                    )
                    continue
                v.dedupe_key = (f"{row['VoteID']}-{bill.identifier.strip()}")[:500]
                # OPEN-628: VoteDate carries the time the vote was taken. start_date stays the day
                # (the broker matches a stored vote on its date), so the time goes here as HHMMSS:
                # the extras key the broker reads into Motion.rollcall_num to order two same-day
                # votes in one chamber. LIS's VoteID is not in that order (HB 29, 2026-02-09). Some
                # committee votes come with no time (00:00:00); they sort first on their day.
                v.extras[
                    "senate-rollcall-num"
                    if self.chamber_map[row["ChamberCode"]] == "upper"
                    else "house-rollcall-num"
                ] = dateutil.parser.parse(row["VoteDate"]).strftime("%H%M%S")

                tally = {
                    "Y": 0,
                    "N": 0,
                    "X": 0,  # not voting
                    "A": 0,  # abstain
                    "V": 0,  # voting
                }

                skipped_voters = []
                for subrow in row["VoteMember"]:
                    if "ResponseCode" not in subrow:
                        # Found one example where an entry in row["VoteMember"] has no response
                        # and that voter is not listed on the source page.
                        # (Karrie K. Delaney, https://lis.virginia.gov/vote-details/HB1549/20251/H19004V2511813)
                        # So I think we just skip that "voter"
                        continue
                    # OPEN-306: same "no published schema, don't crash on an unmapped value"
                    # guard as usa/dc's vote-result lookups -- here it's VA's own ResponseCode
                    # enum, per-voter, so an unmapped code skips just this one member's row.
                    option = safe_lookup(
                        self.vote_map,
                        subrow["ResponseCode"],
                        what="VA vote response code",
                        context=f"{subrow['MemberDisplayName']}, VoteID {row['VoteID']}",
                    )
                    if option is None:
                        skipped_voters.append(subrow["MemberDisplayName"])
                        continue
                    v.vote(option, subrow["MemberDisplayName"])

                    tally[subrow["ResponseCode"]] += 1

                # OPEN-306 (pm-review): a single unmapped response code used by many voters (not
                # just one) would otherwise look like a complete, trustworthy vote with a much
                # smaller voter count than reality -- one summary line per affected vote, not just
                # scattered per-voter warnings.
                if skipped_voters:
                    self.logger.warning(
                        f"VoteID {row['VoteID']}: {len(skipped_voters)} voter(s) skipped due to "
                        f"an unmapped response code: {skipped_voters}"
                    )

                v.set_count("yes", tally["Y"])
                v.set_count("no", tally["N"])
                v.set_count("abstain", tally["A"])
                v.set_count("not voting", tally["X"])
                v.set_count("other", tally["V"])

                if tally["Y"] == 0 and tally["N"] == 0 and tally["A"] == 0:
                    # some voice votes are miscoded so don't contain data
                    # OPEN-1749: but a recorded (not voice) vote LIS passes or fails and prints a tally for, with no
                    # member list (HB 728, Senate 30-9, 2026-03-02), is stored as a count-only vote: totals, no names.
                    # Its key is the key a full vote would have, so a later LIS fix that adds the members replaces it.
                    count_only = self.count_only_event(bill, row, bill_action, v)
                    if count_only is not None:
                        vote_ids_processed.add(row["VoteID"])
                        yield count_only
                    continue

                if tally["Y"] > tally["N"]:
                    v.result = "pass"
                elif tally["Y"] == tally["N"]:
                    v.result = tie_result(
                        self.chamber_map[row["ChamberCode"]], motion_text
                    )
                else:
                    v.result = "fail"

                # Vote detail urls like vote-details/{identifier}/{session}/{batch number}
                # https://lis.virginia.gov/vote-details/HB88/20251/H1003V0001
                # or
                # vote-details/{identifier}/{session}/{vote ID}
                # https://lis.virginia.gov/vote-details/HB1549/20251/SV565
                # BatchNumber can be a key that's present but None-valued, not just absent --
                # `in` doesn't catch that, so check truthiness instead (else the URL literally
                # ends in "/None").
                vote_identifier_url_part = row.get("BatchNumber") or row["VoteID"]
                v.add_source(
                    f"https://lis.virginia.gov/vote-details/"
                    f"{bill.identifier}/"
                    f"{self.session_code}/{vote_identifier_url_part}"
                )
                vote_ids_processed.add(row["VoteID"])
                yield v
            else:
                self.info(f"Skipping vote {row['BatchNumber']} with no pass fail")

    def count_only_event(self, bill, row, bill_action, full_event):
        """OPEN-1749: the count-only vote for a LIS vote row with a tally and no members, or None (a voice vote, no
        P/F, or no readable Y-N tally stay skipped as before). full_event is the event add_votes built for the row:
        its key and roll-call extras are reused so the two shapes never differ."""
        if row["IsVoice"] is not False or row["PassFail"] not in ("P", "F"):
            return None
        counts = parse_vote_tally(row.get("VoteTally"))
        if counts is None:
            return None
        yes, no, abstain = counts
        return count_only_vote(
            bill,
            self.chamber_map[row["ChamberCode"]],
            dateutil.parser.parse(row["VoteDate"]).date(),
            yes,
            no,
            "pass" if row["PassFail"] == "P" else "fail",
            text=bill_action,
            abstain=abstain,
            source_key=full_event.dedupe_key,
            identifier=row["VoteID"],
            source_url=f"https://lis.virginia.gov/vote-details/{bill.identifier}/"
            f"{self.session_code}/{row.get('BatchNumber') or row['VoteID']}",
            extras={
                k: v for k, v in full_event.extras.items() if k.endswith("rollcall-num")
            },
        )

    def classify_bill(self, row: dict):
        # OPEN-545: resolutions are labelled by their number, as upstream does since
        # openstates-scrapers #5909 (this function only): HB/SB stay "bill", HJ/SJ are
        # "joint resolution", HR/SR "resolution". Before this every Virginia item was
        # "bill" (1,579 stored resolutions, 2026-11-17) and the broker read the type from
        # the number instead (BROKER-478). Core's openstates/ddp_states/va.py holds the
        # same rule for `os-text-extract relabel va` (stored history); keep the two equal.
        if "constitutional amendment" in row["Description"].lower():
            return "constitutional amendment"
        # HB/SB, HJ/SJ, HR/SR
        return {"J": "joint resolution", "R": "resolution"}.get(
            row["LegislationNumber"][1], "bill"
        )

    def text_from_html(self, html: str):
        return lxml.html.fromstring(html).text_content()
