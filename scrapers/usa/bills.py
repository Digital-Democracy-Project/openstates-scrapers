import datetime
import os

import lxml
import pytz
import re
import requests
from utils import checked_requests
import xml.etree.ElementTree as ET

from openstates.exceptions import EmptyScrape
from openstates.scrape import Bill, Scraper, VoteEvent, Event
from classify_motion import classify_motion
from usa.votes import normalize_clerk_bill_id, normalize_senate_bill_id
from utils.votes import safe_lookup


# NOTE: This is a US federal bill scraper designed to output bills in the
# openstates format, for compatibility with systems that already ingest the pupa format.

# If you're looking to just collect federal bill data, you're probably better off with
# https://github.com/unitedstates/congress which offers more backdata.


# OPEN-79: a sitemap <url>/<loc> entry already encodes the bill type and number in its
# filename, e.g. https://www.govinfo.gov/bulkdata/BILLSTATUS/119/hr/BILLSTATUS-119hr160.xml
# -> congress 119, type "hr", num "160". That means bill_no matching can happen against the
# sitemap listing itself (already fetched to walk the session) with zero extra requests --
# cheaper than FL's/MI's approach, which still fetch a full bill/search list to filter against.
_US_BILL_URL_RE = re.compile(r"BILLSTATUS-\d+([a-zA-Z]+)(\d+)\.xml$")


def _us_bill_no_key(bill_type: str, bill_num) -> str:
    # Leading zeros stripped via int() so e.g. a requested "HR0160" and a real "HR160"
    # compare equal regardless of which side has the padding.
    return f"{bill_type.upper()}{int(bill_num)}"


def _normalize_bill_no_input(raw: str) -> str:
    # Accepts "HR160", "HR 160", "H.R. 160", "hr0160" -- all reduce to the same "HR160" key
    # a sitemap URL's (type, num) pair also reduces to via _us_bill_no_key.
    compact = re.sub(r"[.\s]", "", raw).upper()
    match = re.match(r"^([A-Z]+)(\d+)$", compact)
    if not match:
        return compact
    return _us_bill_no_key(match.group(1), match.group(2))


class USBillScraper(Scraper):
    # https://www.govinfo.gov/rss/billstatus-batch.xml
    # https://github.com/usgpo/bill-status/blob/master/BILLSTATUS-XML_User_User-Guide.md

    # good sample bills:
    # https://www.govinfo.gov/bulkdata/BILLSTATUS/116/hr/BILLSTATUS-116hr8337.xml
    # vetoed:
    # https://www.govinfo.gov/bulkdata/BILLSTATUS/116/sjres/BILLSTATUS-116sjres68.xml

    # custom namespace, see
    # https://docs.python.org/2/library/xml.etree.elementtree.html#parsing-xml-with-namespaces
    ns = {"us": "http://www.sitemaps.org/schemas/sitemap/0.9"}

    _TZ = pytz.timezone("US/Eastern")

    chambers = {"House": "lower", "Joint": "joint", "Senate": "upper"}
    chamber_map = {"upper": "s", "lower": "h"}
    chamber_code = {"S": "upper", "H": "lower", "J": "legislature"}
    vote_codes = {
        "Aye": "yes",
        "Yea": "yes",
        "Yes": "yes",
        "Nay": "no",
        "No": "no",
        "Not Voting": "not voting",
        "Present": "other",
        "Present, Giving Live Pair": "other",
    }
    senate_statuses = {
        "Agreed to": "pass",
        "Amendment Agreed to": "pass",
        "Bill Passed": "pass",
        "Confirmed": "pass",
        "Rejected": "fail",
        "Passed": "pass",
        "Nomination Confirmed": "pass",
        "Cloture Motion Agreed to": "pass",
        "Cloture Motion Rejected": "fail",
        "Cloture on the Motion to Proceed Rejected": "fail",
        "Cloture on the Motion to Proceed Agreed to": "pass",
        "Concurrent Resolution Agreed to": "pass",
        "Concurrent Resolution Rejected": "fail",
        "Conference Report Agreed to": "pass",
        "Amendment Rejected": "fail",
        "Decision of Chair Sustained": "pass",
        "Decision of Chair Not Sustained": "fail",
        "Motion Agreed to": "pass",
        "Motion for Attendance Agreed to": "pass",
        "Motion to Discharge Agreed to": "pass",
        "Motion to Discharge Rejected": "fail",
        "Motion to Reconsider Agreed to": "pass",
        "Motion to Table Failed": "fail",
        "Motion to Table Agreed to": "pass",
        "Motion to Table Motion to Recommit Agreed to": "pass",
        "Motion to Proceed Agreed to": "pass",
        "Motion to Proceed Rejected": "fail",
        "Motion Rejected": "fail",
        "Motion to Refer Rejected": "fail",
        "Motion to Recommit Rejected": "fail",
        "Bill Defeated": "fail",
        "Joint Resolution Passed": "pass",
        "Joint Resolution Defeated": "fail",
        "Point of Order Well Taken": "pass",
        "Point of Order Sustained": "pass",
        "Resolution Agreed to": "pass",
        "Resolution of Ratification Agreed to": "pass",
        "Veto Sustained": "fail",
    }

    classifications = {
        "HRES": "resolution",
        "HCONRES": "resolution",
        "HR": "bill",
        "HJRES": "resolution",
        "SRES": "resolution",
        "SJRES": "resolution",
        "S": "bill",
        "SCONRES": "resolution",
    }

    # to scrape everything UPDATED after a given date/time, start="2020-01-01T22:01:01"
    # OPEN-79: bill_no can be set to one bill or a comma-separated list to target just those,
    # e.g. os-update us --scrape bills session=119 bill_no=HR160,S325
    # All targeted bills still flow through this one scrape()/parse_bill_list() generator
    # chain (not one process per bill) -- parse_bill_list() does the actual per-entry
    # skip against the sitemap listing it already walks.
    def scrape(
        self, chamber=None, session=None, start=None, hearings=True, bill_no=None
    ):
        # OPEN-216: recorded before start= is overwritten below (which always leaves it a
        # real datetime, never falsy) -- this is the one signal for whether the caller
        # actually asked for an incremental window, used by the EmptyScrape guard at the
        # bottom of this method.
        is_incremental = bool(start)
        if start:
            start = datetime.datetime.strptime(start, "%Y-%m-%dT%H:%M:%S")
        else:
            start = datetime.datetime(1980, 1, 1, 0, 0, 1)

        bill_nos = None
        matched_bill_nos = set()
        if bill_no:
            bill_nos = {
                _normalize_bill_no_input(b) for b in bill_no.split(",") if b.strip()
            }

        # "hearings" flag determines whether we scrape hearing data found amongst bill data
        # this is problematic in Plural Open usage because the import pipeline wants one
        # set of events at a time as a snapshot of truth
        # and this should come from the events scraper.
        # But other users of this code may prefer the intermingled behavior.
        # Parse string flag to boolean
        if isinstance(hearings, str) and hearings.lower() in ["false", "0"]:
            hearings = False
        elif isinstance(hearings, str):
            hearings = True

        sitemap_url = (
            "https://www.govinfo.gov/sitemap/bulkdata/BILLSTATUS/sitemapindex.xml"
        )
        sitemaps = self.get(sitemap_url).content
        root = ET.fromstring(sitemaps)

        # if you want to test a bill:
        # yield from self.parse_bill('https://www.govinfo.gov/bulkdata/BILLSTATUS/119/hr/BILLSTATUS-119hr1968.xml')

        # OPEN-216: threaded into parse_bill_list() below so this method can tell, once the
        # sitemap walk is done, whether it saw real candidate entries at all (proof the
        # sitemap fetch/parse itself worked) versus whether any of them were actually newer
        # than the incremental cutoff. See the EmptyScrape check below for what this
        # distinction is for -- deliberately NOT tracking "yielded" here: an entry that IS
        # newer than start but whose parse_bill() call yields nothing for some other reason
        # (a malformed detail page, a real parse problem) must not be swallowed as "nothing
        # changed" -- only "candidates existed, none were newer than the cutoff" means that.
        scrape_stats = {"candidates_seen": 0, "newer_than_cutoff": 0}

        for link in root.findall("us:sitemap/us:loc", self.ns):
            # split by /, then check that "116s" matches the chamber
            if chamber:
                link_parts = link.text.split("/")
                chamber_code = link_parts[-2][3]
                if chamber_code != self.chamber_map[chamber]:
                    continue

            if session in link.text:
                yield from self.parse_bill_list(
                    link.text, start, hearings, bill_nos, matched_bill_nos, scrape_stats
                )

        # OPEN-123: a requested bill_no matching nothing used to yield zero bills and exit
        # successfully -- during a targeted backfill that is indistinguishable from "that
        # bill had nothing to recover". The matched set is filled by parse_bill_list()
        # (where the actual per-entry filtering happens, potentially across several
        # per-chamber sitemaps) using the same _us_bill_no_key() normalization the filter
        # itself uses, so the diff can't fire off a padding/case difference. Warns rather
        # than raises so one bad number doesn't abort the rest of the requested set.
        if bill_nos:
            for missing in sorted(bill_nos - matched_bill_nos):
                self.warning(
                    f"Requested bill_no '{missing}' not found in session {session}"
                )

        # OPEN-216: openstates-core's do_scrape() hard-fails with ScrapeError whenever a
        # scrape yields nothing, whether or not that's actually a problem -- an incremental
        # window narrow enough to have zero real changes is a normal, expected outcome, not
        # a failure, and aborting the whole os-update invocation over it (including any
        # other work queued after it) is wrong. Mirrors ut/bills.py's own EmptyScrape
        # escape hatch. Deliberately narrow, matching that precedent:
        #   - only for a real incremental run (is_incremental) -- a full scrape (no start=)
        #     finding nothing is still worth treating as a hard failure, unchanged.
        #   - never when bill_no= targeting is active -- that already has its own, different
        #     zero-match handling (the warning above, from OPEN-123); this check would only
        #     ever be reached in a mode where bill_no= is unset, but the condition is spelled
        #     out explicitly rather than relied upon implicitly.
        #   - only when candidates_seen > 0 -- i.e. at least one per-chamber sitemap listed
        #     in the top-level index was fetched and parsed successfully and had real
        #     entries to consider. If a sitemap's own fetch fails or returns something
        #     unparseable, that raises out of the earlier `self.get()`/`ET.fromstring()`
        #     calls before this is ever reached, so that failure mode is never mistaken for
        #     "nothing changed". (This does NOT protect against the top-level sitemap index
        #     itself omitting an entire per-chamber/session entry it should have listed --
        #     this scraper has no independent source of truth for how many sitemaps ought to
        #     exist for a given session, so that narrower failure mode is a known, accepted
        #     limitation shared with ut/bills.py's identical EmptyScrape precedent, not
        #     something this fix claims to catch.)
        #   - only when newer_than_cutoff is 0 -- i.e. literally none of the real candidates
        #     were newer than start=. pm-review (round 1) correctly caught that checking
        #     "yielded" instead would have masked a real problem: an entry that IS newer
        #     than the cutoff but whose parse_bill() call yields nothing for some other
        #     reason (a malformed detail page, a genuine parse failure that doesn't itself
        #     raise) is not "nothing changed" and must not be swallowed as EmptyScrape --
        #     the existing do_scrape() ScrapeError is the correct outcome for that case.
        if (
            is_incremental
            and bill_nos is None
            and scrape_stats["candidates_seen"]
            and not scrape_stats["newer_than_cutoff"]
        ):
            self.info(
                f"OPEN-216: incremental scrape (session={session!r}, chamber={chamber!r}, "
                f"start={start!r}) saw {scrape_stats['candidates_seen']} candidate(s) across "
                "the matching sitemap(s), none newer than the cutoff -- treating as a benign "
                "no-op via EmptyScrape."
            )
            raise EmptyScrape

    def parse_bill_list(
        self,
        url,
        start,
        scrape_hearings=True,
        bill_nos=None,
        matched_bill_nos=None,
        scrape_stats=None,
    ):
        sitemap = self.get(url).content
        root = ET.fromstring(sitemap)
        for row in root.findall("us:url", self.ns):
            bill_url = self.get_xpath(row, "us:loc")

            # OPEN-79: matched against the sitemap entry's own URL (already fetched, no
            # extra request) so a non-targeted bill never reaches parse_bill()'s expensive
            # detail-XML fetch -- and skipped/kept independent of the start-date cutoff
            # below, since an explicit target should be fetched regardless of staleness.
            if bill_nos is not None:
                match = _US_BILL_URL_RE.search(bill_url)
                if not match:
                    continue
                bill_no_key = _us_bill_no_key(*match.groups())
                if bill_no_key not in bill_nos:
                    continue
                if matched_bill_nos is not None:
                    matched_bill_nos.add(bill_no_key)

            if scrape_stats is not None:
                scrape_stats["candidates_seen"] += 1

            date = datetime.datetime.fromisoformat(
                self.get_xpath(row, "us:lastmod")[:-1]
            )

            if bill_nos is not None or date > start:
                # OPEN-216: recorded here, at the date-cutoff decision itself, regardless
                # of what parse_bill() below ends up yielding -- see this function's own
                # scrape_stats comment for why "reached parse_bill" and "yielded something"
                # are deliberately not conflated.
                if scrape_stats is not None:
                    scrape_stats["newer_than_cutoff"] += 1
                self.debug(
                    f"{datetime.datetime.strftime(date, '%c')} > {datetime.datetime.strftime(start, '%c')}, scraping {bill_url}"
                )
                yield from self.parse_bill(bill_url, scrape_hearings)

    def parse_bill(self, url, scrape_hearings=True):
        xml = self.get(url).content
        xml = ET.fromstring(xml)

        bill_num = self.get_xpath(xml, "bill/billNumber")
        if not bill_num:
            bill_num = self.get_xpath(xml, "bill/number")

        bill_type = self.get_xpath(xml, "bill/billType")
        if not bill_type:
            bill_type = self.get_xpath(xml, "bill/type")

        bill_id = f"{bill_type} {bill_num}"

        chamber_name = self.get_xpath(xml, "bill/originChamber")
        chamber = self.chambers[chamber_name]

        title = self.get_xpath(xml, "bill/title")

        classification = self.classifications[bill_type]

        session = self.get_xpath(xml, "bill/congress")

        bill = Bill(
            bill_id,
            legislative_session=session,
            chamber=chamber,
            title=title,
            classification=classification,
        )

        try:
            self.scrape_actions(bill, xml)
            self.scrape_amendments(bill, xml, session, chamber, bill_id)
            self.scrape_cbo(bill, xml)
            self.scrape_committee_reports(bill, xml)
            self.scrape_cosponsors(bill, xml)
            self.scrape_laws(bill, xml)
            self.scrape_related_bills(bill, xml)
            self.scrape_sponsors(bill, xml)
            self.scrape_subjects(bill, xml)
            self.scrape_summaries(bill, xml)
            self.scrape_titles(bill, xml)
            self.scrape_versions(bill, xml)

        except Exception as e:
            self.warning(f"Error parsing bill {bill_id}: {e}")
            self.error(
                f"XML content: {ET.tostring(xml, encoding='unicode', method='xml')}"
            )
            raise e

        try:
            for vote in self.scrape_votes(bill, xml):
                yield vote
        except Exception as e:
            self.warning(f"Error parsing votes for bill {bill_id}: {e}")

        xml_url = f"https://www.govinfo.gov/bulkdata/BILLSTATUS/{session}/{bill_type.lower()}/BILLSTATUS-{session}{bill_type.lower()}{bill_num}.xml"
        bill.add_source(xml_url)
        # need to get Congress.gov URL for source & additional versions
        # https://www.congress.gov/bill/116th-congress/house-bill/1
        if "J" in bill_type:
            cg_url = f"https://congress.gov/bill/{session}th-congress/{chamber_name.lower()}-joint-{classification.lower()}/{bill_num}"
        else:
            cg_url = f"https://congress.gov/bill/{session}th-congress/{chamber_name.lower()}-{classification.lower()}/{bill_num}"
        bill.add_source(cg_url)

        # use cg_url to get additional version for public law
        # disabled 9/2021 - congress.gov was giving 503s
        # self.scrape_public_law_version(bill, cg_url)
        if scrape_hearings:
            for event in self.scrape_hearing_by(bill, xml, xml_url):
                yield event

        yield bill

    def build_sponsor_name(self, row):
        first_name = self.get_xpath(row, "firstName")
        middle_name = self.get_xpath(row, "middleName")
        last_name = self.get_xpath(row, "lastName")
        return " ".join(filter(None, [first_name, middle_name, last_name]))

    # LOC actions don't make the chamber clear, but you can deduce it from the codes
    # https://github.com/usgpo/bill-status/blob/main/BILLSTATUS-XML_User_User-Guide.md
    def classify_actor_by_code(self, action_code: str):
        if action_code is None:
            return False
        # There is a new action code(Intro-H) that is not documented above.
        # Also adding (Intro-S) to mitigate against any surprise in Senate
        if action_code[0:1] == "H" or action_code == "Intro-H":
            return "lower"
        elif action_code[0:1] == "E":
            return "executive"
        elif action_code[0:1] == "S" or action_code == "Intro-S":
            return "upper"

        if action_code.isdigit():
            code = int(action_code)
            if code < 10000:
                return "lower"
            elif code < 28000:
                return "upper"
            else:
                return "executive"

        return False

    def classify_action_by_code(self, action):
        if action is None:
            return None
        # https://github.com/usgpo/bill-status/blob/master/BILLSTATUS-XML_User_User-Guide.md
        # see table 3, Action Code Element Possible Values

        # https://github.com/openstates/openstates-core/blob/082210489693b31e6534bd8328bfb895427e9eed/openstates/data/common.py
        # for the OS codes
        codes = {
            # note: E3000 can also mean vetoed, so catch executive signatures by the action text
            # see https://www.govinfo.gov/bulkdata/BILLSTATUS/116/sjres/BILLSTATUS-116sjres68.xml
            # 'E30000': 'executive-signature',
            "31000": "executive-veto",
            "E20000": "executive-receipt",
            "E40000": "became-law",
            "H11100": "referral-committee",
            "H11200": "referral-committee",
            "H14000": "receipt",
            "1000": "introduction",
            "2000": "referral-committee",
            "8000": "passage",
            "10000": "introduction",
            "11000": "referral-committee",
            "14000": "referral",
            "17000": "passage",
            "28000": "executive-receipt",
            "36000": "became-law",
            # TODO: is this always passage or do we have to check the result?
            # https://www.govinfo.gov/bulkdata/BILLSTATUS/116/hr/BILLSTATUS-116hr8337.xml
            "H37300": "passage",
            "Intro-H": "introduction",
            # new one for senate
            # https://www.govinfo.gov/bulkdata/BILLSTATUS/118/s/BILLSTATUS-118s4869.xml
            "Intro-S": "introduction",
        }

        return codes.get(action)

    def classify_action_by_name(self, action):
        action_classifiers = [
            ("Read the second time", ["reading-2"]),
            ("referred to", ["referral-committee"]),
            (
                "Received in the Senate. Read the first time",
                ["introduction", "reading-1"],
            ),
            ("Signed by President", ["executive-signature"]),
            ("Vetoed by President", ["executive-veto"]),
            ("Failed of passage in Senate over veto by", ["veto-override-failure"]),
        ]
        for regex, classification in action_classifiers:
            if re.match(regex, action):
                return classification
        return None

    def get_xpath(self, xml, xpath):
        if not xml.findall(xpath, self.ns):
            return
        return xml.findall(xpath, self.ns)[0].text

    def scrape_actions(self, bill, xml):
        # TODO: Skip all LOC actions? just some LOC actions?

        # list for deduping
        actions = []
        # GovInfo's BILLSTATUS lists a bill's actions newest first, a day's steps included. The
        # dedupe below runs in the feed's order, so it keeps the same copy of a repeated action as
        # before; the kept actions are then added oldest first (a plain reverse, not a date sort:
        # House steps carry a time, Senate steps only a date), so a day ends on its last step and
        # that becomes the latest action (OPEN-542, as OPEN-528/534/535/543 for AL/LA/NE/NC)
        kept = []
        for row in xml.findall("bill/actions/item"):
            action_text = self.get_xpath(row, "text")
            if action_text not in actions:
                source = self.get_xpath(row, "sourceSystem/name")

                if source is None:
                    self.warning(f"Skipping action with no source: {action_text}")
                    continue

                action_type = self.get_xpath(row, "type")
                actor = "lower"
                if "Senate" in source:
                    actor = "upper"
                elif "House" in source:
                    actor = "lower"
                elif action_type == "BecameLaw" or action_type == "President":
                    actor = "executive"
                elif action_type == "Committee":
                    continue

                # house actions give a time, senate just a date
                if row.findall("actionTime"):
                    action_date = f"{self.get_xpath(row, 'actionDate')} {self.get_xpath(row, 'actionTime')}"
                    action_date = datetime.datetime.strptime(
                        action_date, "%Y-%m-%d %H:%M:%S"
                    )
                else:
                    action_date = datetime.datetime.strptime(
                        self.get_xpath(row, "actionDate"), "%Y-%m-%d"
                    )
                action_date = self._TZ.localize(action_date)

                classification = self.classify_action_by_code(
                    self.get_xpath(row, "actionCode")
                )

                # senate actions dont have a code
                if classification is None:
                    classification = self.classify_action_by_name(action_text)

                # LOC doesn't make the actor clear, but you can back into it
                # from the actions
                if source == "Library of Congress":
                    possible_actor = self.classify_actor_by_code(
                        self.get_xpath(row, "actionCode")
                    )
                    if possible_actor is not None:
                        actor = possible_actor

                if not action_text:
                    action_text = "No action text provided by the source"

                kept.append((action_text, action_date, actor, classification))
                actions.append(action_text)

        for action_text, action_date, actor, classification in reversed(kept):
            bill.add_action(
                action_text,
                action_date,
                chamber=actor,
                classification=classification,
            )

    # Hearing By
    def scrape_hearing_by(self, bill, xml, url):
        actions = []

        for row in xml.findall("bill/actions/item"):
            action_text = (
                self.get_xpath(row, "text") if self.get_xpath(row, "text") else ""
            )
            if "hearings held" not in action_text.lower():
                continue
            committee_name = self.get_xpath(row, "committees/item/name")
            if action_text in actions:
                continue
            # house actions give a time, senate just a date
            if row.findall("actionTime"):
                action_date = f"{self.get_xpath(row, 'actionDate')} {self.get_xpath(row, 'actionTime')}"
                action_date = datetime.datetime.strptime(
                    action_date, "%Y-%m-%d %H:%M:%S"
                )
            else:
                action_date = datetime.datetime.strptime(
                    self.get_xpath(row, "actionDate"), "%Y-%m-%d"
                )
            action_date = self._TZ.localize(action_date)
            location = "Washington, DC 20004"
            if committee_name:
                event_name = f"{action_text} - {bill.identifier} - {committee_name}"
            else:
                event_name = f"{action_text} - {bill.identifier}"
            event = Event(
                event_name,
                action_date,
                location_name=location,
            )
            if committee_name:
                event.add_committee(committee_name)
            event.add_bill(bill=bill.identifier)

            actions.append(action_text)
            event.add_source(url)

            yield event

    def scrape_amendments(self, bill, xml, session, chamber, bill_id):
        slugs = {
            "HAMDT": "house-amendment",
            "SAMDT": "senate-amendment",
        }

        for row in xml.findall("bill/amendments/amendment"):
            session = self.get_xpath(row, "congress")
            num = self.get_xpath(row, "number")

            # 201st not 200th. If congress.gov's url scheme survivess 10 years,
            # I apologize, future maintainer.
            if int(session) > 200:
                self.warning("Check amendment url ordinals")

            bill.add_document_link(
                note=f"{self.get_xpath(row, 'type')} {num}",
                url=f"https://www.congress.gov/amendment/{session}th-congress/{slugs[self.get_xpath(row, 'type')]}/{num}",
                media_type="text/html",
            )

        # ex: https://rules.house.gov/bill/116/hr-3884
        if chamber == "lower":
            rules_url = (
                f"https://rules.house.gov/bill/{session}/{bill_id.replace(' ', '-')}"
            )
            # FYI: this request may be inefficient, because many bills do not have a page at the generated URL
            # so we may be making a lot of requests that just go to 404
            # additionally, the server occasionally returns 403, and that triggers a backoff/retry which wastes minutes
            # accordingly, we use requests directly and avoid retries
            try:
                page = lxml.html.fromstring(requests.get(rules_url).content)
                page.make_links_absolute(rules_url)
                for row in page.xpath(
                    '//article[contains(@class, "field-name-field-amendment-table")]/div/div/table/tr'
                ):
                    if row.xpath("td[3]/a"):
                        amdt_num = row.xpath("td[1]/text()")[0].strip()
                        amdt_sponsor = row.xpath("td[3]/a/text()")[0].strip()
                        amdt_name = f"House Rules Committee Amendment {amdt_num} - {amdt_sponsor}"
                        self.info(amdt_name)
                        amdt_url = row.xpath("td[3]/a/@href")[0].strip()
                        if not amdt_url.startswith("http"):
                            continue
                        bill.add_document_link(
                            note=amdt_name,
                            url=amdt_url,
                            media_type="application/pdf",
                        )
            except (requests.exceptions.HTTPError, lxml.etree.XMLSyntaxError):
                # Not every bill has a rules committee page
                return
            except requests.exceptions.ProxyError:
                self.warning(f"ProxyError exception was swallowed for {rules_url}")
                return

    # CBO cost estimates
    def scrape_cbo(self, bill, xml):
        for row in xml.findall("bill/cboCostEstimates/item"):
            bill.add_document_link(
                note=f"CBO: {self.get_xpath(row, 'title')}",
                url=self.get_xpath(row, "url"),
                media_type="text/html",
            )

    # ex: https://www.govinfo.gov/bulkdata/BILLSTATUS/116/hr/BILLSTATUS-116hr1218.xml
    def scrape_committee_reports(self, bill, xml):
        regex = r"(?P<chamber>[H|S|J])\.\s+Rept\.\s+(?P<session>\d+)-(?P<num>\d+)"

        for row in xml.findall("bill/committeeReports/committeeReport"):
            report = self.get_xpath(row, "citation")
            match = re.search(regex, report)

            url = f"https://www.congress.gov/{match.group('session')}/crpt/{match.group('chamber').lower()}rpt{match.group('num')}/CRPT-{match.group('session')}{match.group('chamber').lower()}rpt{match.group('num')}.pdf"

            bill.add_document_link(note=report, url=url, media_type="application/pdf")

    def scrape_cosponsors(self, bill, xml):
        all_sponsors = []
        for row in xml.findall("bill/cosponsors/item"):
            if not self.get_xpath(row, "sponsorshipWithdrawnDate"):
                bill.add_sponsorship(
                    self.build_sponsor_name(row),
                    classification="cosponsor",
                    primary=False,
                    entity_type="person",
                )
                all_sponsors.append(self.get_xpath(row, "bioguideId"))
        bill.extras["cosponsor_bioguides"] = all_sponsors

    def scrape_laws(self, bill, xml):
        # ex. public law, https://www.govinfo.gov/bulkdata/BILLSTATUS/117/s/BILLSTATUS-117s325.xml
        # ex. private law, https://www.govinfo.gov/bulkdata/BILLSTATUS/115/hr/BILLSTATUS-115hr4641.xml

        for row in xml.findall("bill/laws/item"):
            law_type = self.get_xpath(row, "type")
            law_ref = self.get_xpath(row, "number")

            url_slug = "pvtl" if law_type == "Private Law" else "publ"

            congress, plaw = law_ref.split("-")
            law_url = f"https://www.congress.gov/{congress}/plaws/{url_slug}{plaw}/PLAW-{congress}{url_slug}{plaw}.pdf"

            bill.add_citation(
                f"US {law_type}", law_ref, citation_type="final", url=law_url
            )

    # OPEN-638 (PLAN-companion-lineage phase 1, D1): congress.gov gives each related bill one or more types under
    # relationshipDetails. Only "Identical bill" makes a companion; every other type ("Related bill", "Procedurally
    # related", a House rules resolution, "Cross-Congress related bill", "Public law contains the text", ...) is stored
    # as "related": still listed, never a scorecard stand-in. Every link used to be "companion".
    COMPANION_TYPES = {"Identical bill"}
    # OPEN-643 (PLAN-companion-lineage phase 2, §5.1): the link also keeps congress.gov's own types as its label
    # (OPEN-640), each once, in congress.gov's order, joined by "; ". A label holds at most 100 characters (core's
    # ddp_relation_label), and four types can run longer (108 on a real 119th-Congress link), so "Identical bill",
    # the type that makes a companion, goes first, and the others follow while they fit.
    LABEL_MAX = 100

    def relation_label(self, kinds):
        kinds = sorted(
            dict.fromkeys(kinds), key=lambda k: k not in self.COMPANION_TYPES
        )
        label = ""
        for kind in kinds:
            joined = f"{label}; {kind}" if label else kind
            if len(joined) > self.LABEL_MAX:
                break
            label = joined
        return label or None

    def scrape_related_bills(self, bill, xml):
        for row in xml.findall("bill/relatedBills/item"):
            identifier = (
                f"{self.get_xpath(row, 'type')} {self.get_xpath(row, 'number')}"
            )
            kinds = [
                (t.text or "").strip()
                for t in row.findall("relationshipDetails/item/type")
                if (t.text or "").strip()
            ]

            bill.add_related_bill(
                identifier=identifier,
                legislative_session=self.get_xpath(row, "congress"),
                relation_type=(
                    "companion" if set(kinds) & self.COMPANION_TYPES else "related"
                ),
                label=self.relation_label(kinds),
            )

    def scrape_sponsors(self, bill, xml):
        all_sponsors = []
        for row in xml.findall("bill/sponsors/item"):
            if not row.findall("sponsorshipWithdrawnDate"):
                bill.add_sponsorship(
                    self.build_sponsor_name(row),
                    classification="primary",
                    primary=True,
                    entity_type="person",
                )
                all_sponsors.append(self.get_xpath(row, "bioguideId"))
        bill.extras["sponsor_bioguides"] = all_sponsors

    def scrape_subjects(self, bill, xml):
        for row in xml.findall("bill/subjects/billSubjects/legislativeSubjects/item"):
            bill.add_subject(self.get_xpath(row, "name"))

    def scrape_summaries(self, bill, xml):
        seen_abstracts = set()
        for row in xml.findall("bill/summaries/billSummaries/item"):
            abstract = self.get_xpath(row, "text")

            if abstract not in seen_abstracts:
                bill.add_abstract(
                    abstract=abstract,
                    note=self.get_xpath(row, "name"),
                )
                seen_abstracts.add(abstract)

    def scrape_titles(self, bill, xml):
        all_titles = set()
        # add current title to prevent dupes
        all_titles.add(bill.title)

        for alt_title in xml.findall("bill/titles/item"):
            all_titles.add(self.get_xpath(alt_title, "title"))

        all_titles.remove(bill.title)

        for title in all_titles:
            bill.add_title(title)

    def scrape_versions(self, bill, xml):
        for row in xml.findall("bill/textVersions/item"):
            version_title = self.get_xpath(row, "type")
            try:
                version_date = self.get_xpath(row, "date")[:10]
            except TypeError:
                version_date = ""

            for version in row.findall("formats/item"):
                url = self.get_xpath(version, "url")
                bill.add_version_link(
                    note=version_title,
                    url=url,
                    media_type="text/xml",
                    date=version_date,
                )
                bill.add_version_link(
                    note=version_title,
                    url=url.replace("xml", "pdf"),
                    media_type="application/pdf",
                    date=version_date,
                )

    def scrape_public_law_version(self, bill, url):
        # only try to scrape public law version if there's an enrolled version
        if not any(["Enrolled" in v["note"] for v in bill.versions]):
            return
        # S 164 is timing out so skipping for now
        # https://github.com/openstates/issues/issues/482
        elif bill.title == "Advancing Education on Biosimilars Act of 2021":
            return

        resp = self.get(url + "/text")
        doc = lxml.html.fromstring(resp.content)
        doc.make_links_absolute(url)

        try:
            latest_version = doc.xpath("//select[@id='textVersion']/option/text()")[0]
        except IndexError:
            return
        if "Public Law" in latest_version:
            month, day, year = re.findall(r"(\d{2})/(\d{2})/(\d{4})", latest_version)[0]
            date = f"{year}-{month}-{day}"
            latest_version_url = doc.xpath("//a[text()='PDF']/@href")[0]
            bill.add_version_link(
                note="Public Law",
                url=latest_version_url,
                media_type="application/pdf",
                date=date,
            )

    def scrape_votes(self, bill, xml):
        vote_urls = []
        for row in xml.findall("bill/actions/item/recordedVotes/recordedVote"):
            url = self.get_xpath(row, "url")
            chamber = self.get_xpath(row, "chamber")
            if (url, chamber) not in vote_urls:
                vote_urls.append((url, chamber))

        for url, chamber in vote_urls:
            # USA roll call requests sometimes fail for a long time, and the wait on retries
            # piles up very quickly, causing the whole scrape to be over 24 hours
            # so, we use requests library directly to avoid long retries cycle
            vote_xml = None
            try:
                # Nov 2025 update: roll call endpoint seems to deny a lot of cloud traffic
                # Adding support for proxy for this request specifically
                if os.environ.get("HTTPS_PROXY_SELECTIVE"):
                    proxies = {
                        "https": os.environ.get("HTTPS_PROXY_SELECTIVE"),
                        "http": os.environ.get("HTTP_PROXY_SELECTIVE"),
                    }
                    content = checked_requests.get(url, proxies=proxies).content
                else:
                    content = requests.get(url).content

                if "You don't have permission to access" in content.decode():
                    # sometimes clerk.house.gov serves an error page, but doesn't send a 403 header
                    self.info(f"Error fetching {url}, skipping")
                    return
                vote_xml = lxml.html.fromstring(content)
                if chamber.lower() == "senate":
                    vote = self.scrape_senate_votes(vote_xml, url)
                elif chamber.lower() == "house":
                    vote = self.scrape_house_votes(bill, vote_xml, url)
                yield vote
            except (requests.exceptions.HTTPError, lxml.etree.XMLSyntaxError):
                self.info(f"Error fetching {url}, skipping (used requests, no retries)")
                return
            except Exception as e:
                self.warning(f"Error parsing vote at {url}: {e}")
                if vote_xml:
                    self.error(
                        f"XML content: {ET.tostring(vote_xml, encoding='unicode', method='xml')}"
                    )
                raise e

    def scrape_senate_votes(self, page, url):
        if not page.xpath("//roll_call_vote/vote_date/text()"):
            self.error(f"Unable to parse vote date in {url}")
            return

        vote_date = page.xpath("//roll_call_vote/vote_date/text()")[0].strip()

        when = self._TZ.localize(
            datetime.datetime.strptime(vote_date, "%B %d, %Y, %H:%M %p")
        )

        session = page.xpath("//roll_call_vote/congress/text()")[0]

        roll_call = page.xpath("//roll_call_vote/vote_number/text()")[0]
        vote_id = "us-{}-upper-{}".format(when.year, roll_call)

        # note: not everything the senate votes on is a bill, this is OK
        # non bills include nominations and impeachments
        doc_type = page.xpath("//roll_call_vote/document/document_type/text()")[0]

        if page.xpath("//roll_call_vote/amendment/amendment_to_document_number/text()"):
            bill_id = page.xpath(
                "//roll_call_vote/amendment/amendment_to_document_number/text()"
            )[0]
        else:
            bill_id = page.xpath("//roll_call_vote/document/document_name/text()")[0]
        # OPEN-293: this is the live production Senate-vote code path (usa/votes.py's
        # own scrape_senate_vote is never invoked -- "votes" isn't registered in this
        # jurisdiction's scrapers dict -- so its identical-looking fix never reached
        # production). See normalize_senate_bill_id's docstring for the bug this
        # replaces: `.replace(".", "")` alone fixed spacing but left the case wrong
        # ("SJRes 55" instead of "SJRES 55"), so the vote matched no real bill and was
        # silently dropped.
        bill_id = normalize_senate_bill_id(bill_id)

        if re.match(r"PN\d*", bill_id):
            return

        motion = page.xpath("//roll_call_vote/vote_question_text/text()")[0]

        result_text = page.xpath("//roll_call_vote/vote_result/text()")[0]

        # OPEN-306: a bare self.senate_statuses[result_text] crashed this whole chamber's
        # remaining scrape the first time the Senate used a phrasing not yet in the dict
        # (real case: "Concurrent Resolution Rejected", HCONRES 89, 2026-09-26). Senate LIS
        # publishes no schema/enum for this field -- new phrasing is only discoverable by
        # encountering it -- so skip just this one vote (loudly) instead of crashing.
        result = safe_lookup(
            self.senate_statuses, result_text, what="Senate vote result", context=url
        )
        if result is None:
            return

        vote = VoteEvent(
            start_date=when,
            bill_chamber="lower" if doc_type[0] == "H" else "upper",
            motion_text=motion,
            classification=classify_motion("us", motion),
            result=result,
            legislative_session=session,
            identifier=vote_id,
            bill=bill_id,
            chamber="upper",
        )

        # The roll call's own number is the vote's dedupe_key: congress + the year, chamber and roll call number in
        # vote_id (numbers restart every year in both chambers) + the bill. The importer looks a key up across the
        # whole jurisdiction, so everything that makes the roll call unique is in it (OPEN-1274).
        vote.dedupe_key = f"{session}#{vote_id}#{bill_id}"

        vote.add_source(url)

        vote.extras["senate-rollcall-num"] = roll_call

        yeas = page.xpath("//roll_call_vote/count/yeas/text()")[0]
        nays = page.xpath("//roll_call_vote/count/nays/text()")[0]

        if page.xpath("//roll_call_vote/count/absent/text()"):
            absents = page.xpath("//roll_call_vote/count/absent/text()")[0]
        else:
            absents = 0

        if page.xpath("//roll_call_vote/count/present/text()"):
            presents = page.xpath("//roll_call_vote/count/present/text()")[0]
        else:
            presents = 0

        vote.set_count("yes", int(yeas))
        vote.set_count("no", int(nays))
        vote.set_count("absent", int(absents))
        vote.set_count("abstain", int(presents))

        skipped_voters = []
        for row in page.xpath("//roll_call_vote/members/member"):
            lis_id = row.xpath("lis_member_id/text()")[0]
            name = row.xpath("member_full/text()")[0]
            choice = row.xpath("vote_cast/text()")[0]

            # OPEN-305: id= is what actually reaches resolve_person()'s identifier lookup
            # (VoteEvent.vote() only adds "id" to the pseudo-id spec when this is truthy) --
            # note= alone is stored on PersonVote for later backfill scripts to read, but never
            # consulted at import time. This is the live production Senate-vote code path
            # (usa/votes.py's near-identical scrape_senate_vote is dead code, never invoked --
            # see scrapers/usa/__init__.py); its own vote.vote(..., note=lis_id, id=lis_id) call
            # already had this right, it just wasn't the copy that runs.
            # OPEN-306: same "no schema, don't crash on an unmapped value" guard as the
            # vote-result lookup above -- here it's per-voter, so an unmapped choice skips just
            # this one member's row rather than the whole vote.
            option = safe_lookup(
                self.vote_codes,
                choice,
                what="vote choice",
                context=f"{name} ({lis_id}), {url}",
            )
            if option is None:
                skipped_voters.append(name)
                continue
            vote.vote(option, name, note=lis_id, id=lis_id)

        # OPEN-306 (pm-review): a single unmapped choice used by many voters (not just one) would
        # otherwise look like a complete, trustworthy vote with a much smaller voter count than
        # reality -- one summary line per affected vote, not just scattered per-voter warnings,
        # so an operator scanning logs can tell this vote's data is suspect at a glance.
        if skipped_voters:
            self.warning(
                f"{url}: {len(skipped_voters)} voter(s) skipped due to an unmapped vote choice: {skipped_voters}"
            )

        yield vote

    def scrape_house_votes(self, bill, page, url):
        if not page.xpath("//rollcall-vote/vote-metadata/action-date"):
            self.error(f"No date and time for this vote, skipping {url}")
            return
        vote_date = page.xpath("//rollcall-vote/vote-metadata/action-date/text()")[0]
        vote_time = page.xpath("//rollcall-vote/vote-metadata/action-time/@time-etz")[0]

        when = self._TZ.localize(
            datetime.datetime.strptime(
                "{} {}".format(vote_date, vote_time), "%d-%b-%Y %H:%M"
            )
        )

        motion = page.xpath("//rollcall-vote/vote-metadata/vote-question/text()")[0]
        result = page.xpath("//rollcall-vote/vote-metadata/vote-result/text()")[0]
        if result == "Passed":
            result = "pass"
        else:
            result = "fail"

        session = page.xpath("//rollcall-vote/vote-metadata/congress/text()")[0]

        if not page.xpath("//rollcall-vote/vote-metadata/legis-num/text()"):
            self.warning(f"No bill id for {url}, skipping")
            return

        bill_id = page.xpath("//rollcall-vote/vote-metadata/legis-num/text()")[0]
        # OPEN-293: this is the live production House-vote code path (usa/votes.py's
        # own scrape_house_vote is never invoked -- "votes" isn't registered in this
        # jurisdiction's scrapers dict -- so its identical-looking fix never reached
        # production). See normalize_clerk_bill_id's docstring for the bug this
        # replaces: a single left-to-right regex pass silently dropped every
        # HJRES/SJRES vote (e.g. "H J RES 1" -> "HJ RES 1", matching no real bill).
        bill_id = normalize_clerk_bill_id(bill_id)

        roll_call = page.xpath("//rollcall-vote/vote-metadata/rollcall-num/text()")[0]

        vote_id = "us-{}-lower-{}".format(when.year, roll_call)

        vote = VoteEvent(
            start_date=when,
            bill_chamber="lower" if bill_id[0] == "H" else "upper",
            motion_text=motion,
            classification=classify_motion("us", motion),
            result=result,
            legislative_session=session,
            identifier=vote_id,
            bill=bill_id,
            chamber="lower",
        )

        # dedupe_key: see scrape_senate_votes (OPEN-1274).
        vote.dedupe_key = f"{session}#{vote_id}#{bill_id}"

        vote.add_source(url)

        vote.extras["house-rollcall-num"] = roll_call

        yeas = page.xpath(
            "//rollcall-vote/vote-metadata/vote-totals/totals-by-vote/yea-total/text()"
        )[0]
        nays = page.xpath(
            "//rollcall-vote/vote-metadata/vote-totals/totals-by-vote/nay-total/text()"
        )[0]
        nvs = page.xpath(
            "//rollcall-vote/vote-metadata/vote-totals/totals-by-vote/not-voting-total/text()"
        )[0]
        presents = page.xpath(
            "//rollcall-vote/vote-metadata/vote-totals/totals-by-vote/present-total/text()"
        )[0]

        vote.set_count("yes", int(yeas))
        vote.set_count("no", int(nays))
        vote.set_count("not voting", int(nvs))
        vote.set_count("abstain", int(presents))

        # vote.yes vote.no vote.vote
        skipped_voters = []
        for row in page.xpath("//rollcall-vote/vote-data/recorded-vote"):
            bioguide = row.xpath("legislator/@name-id")[0]
            name = row.xpath("legislator/@sort-field")[0]
            choice = row.xpath("vote/text()")[0]

            # OPEN-305: see scrape_senate_votes' identical comment above -- id= is what actually
            # reaches resolve_person()'s identifier lookup; without it every House vote also fell
            # back to name-only matching at import time.
            # OPEN-306: same per-voter "unmapped choice skips this row, not the whole vote"
            # guard as scrape_senate_votes' vote_codes lookup above.
            option = safe_lookup(
                self.vote_codes,
                choice,
                what="vote choice",
                context=f"{name} ({bioguide}), {url}",
            )
            if option is None:
                skipped_voters.append(name)
                continue
            vote.vote(option, name, note=bioguide, id=bioguide)

        # OPEN-306 (pm-review): see scrape_senate_votes' identical summary-warning comment above.
        if skipped_voters:
            self.warning(
                f"{url}: {len(skipped_voters)} voter(s) skipped due to an unmapped vote choice: {skipped_voters}"
            )

        return vote
