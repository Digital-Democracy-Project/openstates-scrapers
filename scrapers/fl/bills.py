import datetime
import logging
import re
import time
import typing
from collections import defaultdict
from http.client import RemoteDisconnected
from urllib.error import URLError
from urllib.parse import urlencode

import lxml.html
import requests
from openstates.scrape import Bill, VoteEvent, Scraper
from classify_motion import classify_motion
from openstates.utils import format_datetime
from openstates.utils.ddp_manifest import manifest_value
from openstates.utils.resilience_profiles import RESILIENCE_PROFILES
from openstates.utils.cookie_provider import (
    WafBlockDetected,
    content_matches_block_markers,
)
from requests.exceptions import ConnectionError, Timeout, RequestException

try:
    # The cookie warm-up's browser error (OPEN-774); the image always has Playwright
    from playwright.sync_api import Error as PlaywrightError
except ImportError:  # pragma: no cover

    class PlaywrightError(Exception):
        pass


from spatula import HtmlPage, HtmlListPage, XPath, SelectorError, PdfPage, URL, SkipItem
from openstates.utils.tls import VerifyingScraper

from .actions import Categorizer
from .utils import (
    get_random_user_agent,
    add_random_delay,
)

# The same logger the FL cookie provider writes to, so its lines sit together in the run's log
logger = logging.getLogger("openstates")

# OPEN-1465: with start=, the bill list walk skips a row only when its last action is more
# than this many days older than start (see BillList.process_item).
FL_START_LOOKBACK_DAYS = 14

SPONSOR_RE = re.compile(
    r"by\s+(?P<sponsors>[^(]+)(\(CO-INTRODUCERS\)\s+(?P<cosponsors>[\s\S]+))?"
)
FL_ORGANIZATION_ENTITY_NAME_KEYWORDS = [
    "affairs",
    "agriculture",
    "appropriations",
    "banking and insurance",
    "committee",
    "commerce and tourism",
    "criminal justice",
    "education",
    "ethics and elections",
    "environment and natural resources",
    "fiscal policy",
    "finance and tax",
    "governmental oversight",
    "health policy",
    "regulated industries",
    "rules",
    "transportation",
]

requests.packages.urllib3.disable_warnings()

# Patch the URL class to handle connection errors more gracefully
original_get_response = URL.get_response


def patched_get_response(self, scraper):
    """
    Patch the URL.get_response method to add retry logic for connection errors.
    """
    # spatula/scrapelib default to no timeout, so a stalled connection
    # (seen on flhouse.gov) hangs the whole scrape instead of being retried
    if self.timeout is None:
        self.timeout = 60

    # Use our handle_remote_disconnected function to specifically handle RemoteDisconnected errors
    def get_response_with_retry():
        # Add a small random delay before each request
        add_random_delay(0.5, 2)

        try:
            return original_get_response(self, scraper)
        except (ConnectionError, URLError, Timeout, RequestException) as e:
            # For other connection errors, use our retry_on_connection_error function
            logging.warning(f"Connection error when fetching {self.url}: {e}")

            # Rotate user agent before retry
            if hasattr(scraper, "headers"):
                scraper.headers["User-Agent"] = get_random_user_agent()
                logging.info(f"Rotated user agent to: {scraper.headers['User-Agent']}")

            raise

    # First, handle RemoteDisconnected errors specifically
    from .utils import handle_remote_disconnected

    # Then, handle other connection errors
    from .utils import retry_on_connection_error

    return retry_on_connection_error(
        lambda: handle_remote_disconnected(
            get_response_with_retry, max_retries=5, initial_backoff=10, max_backoff=120
        ),
        # a full session takes hours, so ride out a short outage on the state's
        # sites (both have gone 500/503 for minutes at a time) instead of
        # ending the run
        max_retries=6,
        initial_backoff=30,
        max_backoff=600,
    )


# Apply the patch
URL.get_response = patched_get_response


# OPEN-642 (PLAN-companion-lineage §5.2): Florida's own links between bills. The "Related Bills" table names each
# link's relationship; only "Identical" is a companion (Ramon, D1 2026-11-19: "Identical only"). "Similar", "Compare",
# "Linked" and any word not seen before are `related`. The word itself is always kept as the link's label (OPEN-640).
FL_COMPANION_RELATIONSHIPS = {"Identical"}
# The history line "companion bill(s) passed, see CS/HB 1145 (Ch. 2025-144)" names the bill that passed in this
# one's place: a companion (D3), labelled with the legislature's phrase. Seen as "bill(s)" and "bills", any case.
FL_COMPANION_PASSED_RE = re.compile(
    r"companion\s+bill(?:\(s\)|s)?\s+passed,?\s+see\s+(.*)$", re.I
)
FL_COMPANION_PASSED_LABEL = "companion bill(s) passed"
# A bill named in that line: committee-substitute prefixes ("CS/CS/") are dropped; a special session's number is
# written "4-F" or "5001E" there but stored as "SB 4F".
FL_NAMED_BILL_RE = re.compile(r"\b([HS](?:PB|JR|CR|B|R|M))\s*(\d+)(?:-?([A-Z]))?\b")


def _fl_bill_key(identifier):
    """("H", "1105") for "HB 1105", "HJR 1105" or "H 1105": Florida numbers each chamber's measures in one series
    per session, whatever their type, so chamber and number name one bill."""
    match = re.match(r"([HS])[A-Z]*\s*(\d+)", identifier.strip())
    return (match.group(1), match.group(2)) if match else None


class PaginationError(Exception):
    pass


class SubjectPDF(PdfPage):
    preserve_layout = False

    def get_source_from_input(self):
        return URL(
            f"http://www.leg.state.fl.us/data/session/{self.input['session']}/citator/Daily/subindex.pdf",
        )

    def process_page(self):
        """
        sort of a state machine

        after a blank line if there's an all caps phrase that's the new subject

        if a line contains (H|S)(\\d+) that bill gets current subject
        """
        subjects = defaultdict(set)
        SUBJ_RE = re.compile("^[A-Z ,()]+$")
        BILL_RE = re.compile(r"[HS]\d+(?:-[A-Z])?")

        subject = None

        for line in self.text.splitlines():
            if SUBJ_RE.match(line):
                subject = line.lower().strip()
            elif subject and BILL_RE.findall(line):
                for bill in BILL_RE.findall(line):
                    # normalize bill id to [SH]#
                    bill = bill.replace("-", "")
                    subjects[bill].add(subject)

        return subjects


class BillList(HtmlListPage):
    selector = XPath("//th/a[contains(@href, '/Session/Bill/')]")
    next_page_selector = XPath("//a[@class='next']/@href")

    def get_source_from_input(self):
        # Deliberately does NOT use flsenate.gov's own billNumber= filter (a substring
        # match on a single bare number -- can't express a multi-bill target list, and
        # narrowing to a single real item per process would also skip straight past
        # _process_bill_list's consecutive-failure circuit breaker below, since that
        # only ever sees one real item and never gets a chance to trigger its 5-minute
        # WAF cooldown the way a real multi-bill scrape does). Exact matching against
        # bill_no happens in process_item() instead; the extra list-page pagination
        # cost of walking the full unfiltered session list is small next to the
        # per-bill House-page cost it lets us skip for everything not requested.
        return URL(
            f"https://flsenate.gov/Session/Bills/{self.input['session']}?chamber=both",
        )

    def get_next_source(self):
        # eliminate duplicates, not uncommon to have multiple "Next->" links
        try:
            next_urls = self.next_page_selector.match(self.root)
        except SelectorError:
            return

        # TODO: automatically reduce <a> elements to hrefs?

        # non-unique options
        if len(set(next_urls)) > 1:
            raise PaginationError("get_next_page returned multiple links: {next_urls}")

        return URL(f"{next_urls[0]}")

    def process_item(self, item):
        bill_id = item.text.strip()
        title = item.xpath("string(../following-sibling::td[1])").strip()
        bill_url = item.attrib["href"] + "/ByCategory"

        bill_nos = self.input.get("bill_nos")
        if bill_nos:
            bill_no_key = re.sub(r"\s", "", bill_id).upper()
            if bill_no_key not in bill_nos:
                raise SkipItem(f"{bill_id} does not match requested bill_no")
            # OPEN-123: recorded here, the only place FL actually matches a bill_no, so
            # scrape() can warn about requested numbers that never turned up. Keyed with
            # the same inline normalization used for the comparison just above, so the
            # diff can't fire off a spacing/case difference. The set lives in self.input,
            # which spatula passes by reference to each paginated page it builds
            # (Page._paginate -> type(self)(self.input, source=...)), so matches from
            # every list page accumulate into the one set scrape() holds.
            matched_bill_nos = self.input.get("matched_bill_nos")
            if matched_bill_nos is not None:
                matched_bill_nos.add(bill_no_key)

        start = self.input.get("start")
        if start is not None:
            last_action_str = item.xpath("string(../following-sibling::td[3])").strip()
            date_matches = re.findall(r"\d{1,2}/\d{1,2}/\d{4}", last_action_str)
            if date_matches:
                try:
                    last_action = datetime.datetime.strptime(
                        date_matches[0], "%m/%d/%Y"
                    )
                    # OPEN-1465: flsenate.gov lists a bill days after its last-action
                    # date (publication lag), so a bill that first appears on the list
                    # carries a last action older than the previous run's start. Skipping
                    # on `< start` lost those bills for good. Only rows older than start
                    # minus the margin are skipped; a row inside the margin is read again
                    # and the importer no-ops a bill that has not changed, so the extra
                    # cost is bounded by the bills with a last action in the last margin.
                    if last_action < start - datetime.timedelta(
                        days=FL_START_LOOKBACK_DAYS
                    ):
                        raise SkipItem(
                            f"{bill_id} last action {date_matches[0]} is more than "
                            f"{FL_START_LOOKBACK_DAYS} days before cutoff"
                        )
                except ValueError:
                    pass

        if bill_id.startswith(("SB ", "HB ", "SPB ", "HPB ")):
            bill_type = "bill"
        elif bill_id.startswith(("HR ", "SR ")):
            bill_type = "resolution"
        elif bill_id.startswith(("HJR ", "SJR ")):
            bill_type = "joint resolution"
        elif bill_id.startswith(("SCR ", "HCR ")):
            bill_type = "concurrent resolution"
        elif bill_id.startswith(("SM ", "HM ")):
            bill_type = "memorial"
        else:
            raise ValueError(f"Failed to identify bill type for {bill_id}")

        bill = Bill(
            bill_id,
            self.input["session"],
            title,
            chamber="lower" if bill_id[0] == "H" else "upper",
            classification=bill_type,
        )
        bill._fl_house_session_number = self.input["house_session_number"]
        bill._fl_bill_ids = self.input.get("bill_ids") or {}
        bill.add_source(bill_url)

        # normalize id from HB 0004 to H4
        subj_bill_id = re.sub(r"(H|S)\w+ 0*(\d+)", r"\1\2", bill_id)
        bill.subject = list(self.input["subjects"][subj_bill_id])

        return BillDetail(bill)


class BillIdList(BillList):
    """OPEN-642: every bill identifier of the session, from the same list pages BillList walks. The Related Bills
    table writes a bill as "S 318" without its type (it is SJR 318), so the full identifiers are read once, before
    the bills, as the subjects PDF is."""

    def process_item(self, item):
        return item.text.strip()


class BillDetail(HtmlPage):
    categorizer = Categorizer()

    input_type = Bill
    example_input = Bill(
        "HB 1", "2021", "title", chamber="upper", classification="bill"
    )
    example_source = "https://flsenate.gov/Session/Bill/2021/1"

    def get_source_from_input(self):
        return URL(self.input.sources[0]["url"])

    def process_page(self):
        if self.root.xpath("//div[@id = 'tabBodyBillHistory']//table"):
            self.process_sponsors()
            self.process_history()
            self.process_related_bills()
            self.process_versions()
            self.process_analysis()
            self.process_amendments()
            self.process_summary()
            self.process_citations()
        yield self.input  # the bill, now augmented
        yield HouseSearchPage(self.input)
        yield from self.process_votes()

    def process_sponsors(self):
        sponsor = self.root.xpath(
            'string(//div[@id="main"]/div/div/p[span[contains(text(),"by")]])'
        ).strip()

        match = SPONSOR_RE.search(sponsor)
        if match:
            sponsors = match.groupdict()["sponsors"]
            if not sponsors:
                raise ValueError(
                    "Failed to find sponsors for {}".format(self.input.identifier)
                )
            sponsors = re.sub(r"^(?:Rep|Sen)\.\s", "", sponsors)
            sponsors = re.sub(r",\s+(Jr|Sr)\.", r" \1.", sponsors)
            for sp in sponsors.split("; "):
                sp = sp.strip()
                if sp:
                    sp_type = "person"
                    if any(
                        keyword in sp.lower()
                        for keyword in FL_ORGANIZATION_ENTITY_NAME_KEYWORDS
                    ):
                        sp_type = "organization"
                    self.input.add_sponsorship(sp, "primary", sp_type, True)

            cosponsors = match.groupdict()["cosponsors"]
            if cosponsors:
                cosponsors = re.sub(r"^(?:Rep|Sen)\.\s", "", cosponsors)
                cosponsors = re.sub(r",\s+(Jr|Sr)\.", r" \1.", cosponsors)
                for csp in cosponsors.split("; "):
                    csp = csp.strip()
                    if csp:
                        csp_type = (
                            "organization" if "committee" in csp.lower() else "person"
                        )
                        self.input.add_sponsorship(csp, "cosponsor", csp_type, False)

    def process_summary(self):
        summary = self.root.xpath(
            'string(//div[@id="main"]/div/div/p[contains(@class,"width80")])'
        ).strip()
        # The site indents the CLAIM and amount lines when present
        summary = summary.replace("            ", "")
        if summary != "":
            self.input.add_abstract(summary, note="summary")

    def process_versions(self):
        try:
            version_table = self.root.xpath("//div[@id = 'tabBodyBillText']/table")[0]
            for tr in version_table.xpath("tbody/tr"):
                name = tr.xpath("string(td[1])").strip()
                version_url = tr.xpath("td/a[1]")[0].attrib["href"]
                if version_url.endswith("PDF"):
                    self.input.add_version_link(
                        name,
                        version_url,
                        media_type="application/pdf",
                        on_duplicate="ignore",
                    )

                elif version_url.endswith("HTML"):
                    self.input.add_version_link(
                        name, version_url, media_type="text/html", on_duplicate="ignore"
                    )
                    pdf_url = re.sub("HTML", "PDF", version_url)
                    self.input.add_version_link(
                        name,
                        pdf_url,
                        media_type="application/pdf",
                        on_duplicate="ignore",
                    )

        except IndexError:
            self.input.extras["places"] = []  # set places to something no matter what
            self.logger.warning("No version table for {}".format(self.input.identifier))

    # 2020 SB 230 is a Bill with populated amendments:
    # http://flsenate.gov/Session/Bill/2020/230/?Tab=Amendments
    def process_amendments(self):
        commmittee_amend_table = self.root.xpath(
            "//div[@id = 'tabBodyAmendments']" "//div[@id='CommitteeAmendment']//table"
        )
        if commmittee_amend_table:
            self.process_amendments_table(commmittee_amend_table, "Committee")

        floor_amend_table = self.root.xpath(
            "//div[@id = 'tabBodyAmendments']" "//div[@id='FloorAmendment']//table"
        )
        if floor_amend_table:
            self.process_amendments_table(floor_amend_table, "Floor")

    def process_amendments_table(self, table, amend_type):
        urls = set()
        try:
            version_to_amend = table[0].xpath("string(caption)").strip()
            for tr in table[0].xpath("tbody/tr"):
                name = tr.xpath("string(td[1])").strip().split("\n")[0].strip()

                # Amendment titles don't show which version they're amending, so add that
                name = "{} to {}".format(name, version_to_amend)

                for link in tr.xpath("td[5]/a"):
                    version_url = link.attrib["href"]

                    # avoid duplicates
                    if version_url in urls:
                        continue
                    urls.add(version_url)

                    if version_url.endswith("PDF"):
                        mimetype = "application/pdf"

                    elif version_url.endswith("HTML"):
                        mimetype = "text/html"

                    self.input.add_document_link(
                        name, version_url, media_type=mimetype, on_duplicate="ignore"
                    )
        except IndexError:
            self.logger.warning(
                "No {} amendments table for {}".format(
                    amend_type, self.input.identifier
                )
            )

    def process_analysis(self):
        try:
            analysis_table = self.root.xpath("//div[@id = 'tabBodyAnalyses']/table")[0]
            for tr in analysis_table.xpath("tbody/tr"):
                name = tr.xpath("string(td[1])").strip()
                name += " -- " + tr.xpath("string(td[3])").strip()
                name = re.sub(r"\s+", " ", name)
                date = tr.xpath("string(td[4])").strip()
                if date:
                    name += " (%s)" % date
                analysis_url = tr.xpath("td/a")[0].attrib["href"]
                self.input.add_document_link(
                    name,
                    analysis_url,
                    media_type="application/pdf",
                    on_duplicate="ignore",
                )
        except IndexError:
            self.logger.warning(
                "No analysis table for {}".format(self.input.identifier)
            )

    def process_citations(self):
        try:
            cites_table = self.root.xpath(
                "//div[@id = 'tabBodyCitations']/table[thead/tr/th[contains(.,'Citation')]]"
            )[0]
            for tr in cites_table.xpath("tbody/tr"):
                cite = tr.xpath("string(td[1])").strip()
                url = tr.xpath("td[1]/a/@href")[0]

                self.input.add_citation(
                    "Florida Statues", cite, citation_type="proposed", url=url
                )
        except IndexError:
            self.logger.warning(
                "No citations table for {}".format(self.input.identifier)
            )

        try:
            chapter_table = self.root.xpath(
                "//div[@id = 'tabBodyCitations']/table[thead/tr/th[contains(.,'Chapter Law')]]"
            )[0]
            for tr in chapter_table.xpath("tbody/tr"):
                cite = tr.xpath("string(td[1])").strip()
                url = tr.xpath("td[1]/a/@href")[0]

                self.input.add_citation(
                    "Florida Chapter Law", cite, citation_type="chapter", url=url
                )
        except IndexError:
            self.logger.warning(
                "No chapter law table for {}".format(self.input.identifier)
            )

    def process_history(self):
        hist_table = self.root.xpath("//div[@id = 'tabBodyBillHistory']//table")[0]

        for tr in hist_table.xpath("tbody/tr"):
            date = tr.xpath("string(td[1])")
            date = datetime.datetime.strptime(date, "%m/%d/%Y").date().isoformat()

            actor = tr.xpath("string(td[2])")
            if not actor:
                actor = None
            chamber = {"Senate": "upper", "House": "lower"}.get(actor, None)
            if chamber:
                actor = None

            act_text = tr.xpath("string(td[3])").strip()
            for action in act_text.split("•"):
                action = action.strip()
                if not action:
                    continue

                action = re.sub(r"-(H|S)J\s+(\d+)$", "", action)
                self.add_companions_named_in(action)

                action_attr = self.categorizer.categorize(action)
                atype = action_attr["classification"]

                self.input.add_action(
                    action,
                    date,
                    organization=actor,
                    chamber=chamber,
                    classification=atype,
                )

    def add_companions_named_in(self, action):
        """OPEN-642: a companion link for each bill named after "companion bill(s) passed, see", once per bill."""
        passed = FL_COMPANION_PASSED_RE.search(action)
        if not passed:
            return
        named = getattr(self, "_companions_named", None)
        if named is None:
            named = self._companions_named = set()
        for prefix, number, suffix in FL_NAMED_BILL_RE.findall(passed.group(1)):
            identifier = f"{prefix} {number}{suffix}"
            if identifier == self.input.identifier or identifier in named:
                continue
            named.add(identifier)
            self.input.add_related_bill(
                identifier,
                self.input.legislative_session,
                "companion",
                label=FL_COMPANION_PASSED_LABEL,
            )

    def process_related_bills(self):
        """OPEN-642: the Related Bills table. "Identical" is a companion, every other relationship is related; the
        legislature's word is the label. A row whose bill is not in this session's list is skipped, never guessed."""
        bill_ids = getattr(self.input, "_fl_bill_ids", {})
        session = self.input.legislative_session
        for tr in self.root.xpath("//div[@id = 'tabBodyRelatedBills']//table/tbody/tr"):
            link = tr.xpath("td[1]/a")
            relationship = tr.xpath("string(td[4])").strip()
            if not link or not relationship:
                continue
            href = link[0].get("href", "")
            href_parts = href.rstrip("/").split("/")
            key = _fl_bill_key(link[0].text_content())
            # The row's own text names the bill ("S 318", "H 1C" in a special session); its link must point at
            # the same number in this session, or the row is skipped.
            href_number = (
                re.match(r"\d+", href_parts[-1]) if len(href_parts) >= 2 else None
            )
            identifier = None
            if (
                key
                and href_number
                and href_parts[-2] == session
                and href_number.group(0) == key[1]
            ):
                identifier = bill_ids.get(key)
            if not identifier:
                self.logger.warning(
                    f"{self.input.identifier}: related bill {link[0].text_content().strip()} ({href}) "
                    f"not found in session {session}'s bill list; link skipped"
                )
                continue
            self.input.add_related_bill(
                identifier,
                session,
                "companion"
                if relationship in FL_COMPANION_RELATIONSHIPS
                else "related",
                label=relationship,
            )

    def process_votes(self):
        vote_tables = self.root.xpath("//div[@id='tabBodyVoteHistory']//table")

        for vote_table in vote_tables:
            for tr in vote_table.xpath("tbody/tr"):
                vote_date = tr.xpath("string(td[3])").strip()
                if vote_date.isalpha():
                    vote_date = tr.xpath("string(td[2])").strip()
                try:
                    vote_date = datetime.datetime.strptime(
                        vote_date, "%m/%d/%Y %H:%M %p"
                    )
                except ValueError:
                    self.logger.logger.warning("bad vote date: {}".format(vote_date))

                vote_date = format_datetime(vote_date, "US/Eastern")

                vote_url = tr.xpath("td[4]/a")[0].attrib["href"]
                if "SenateVote" in vote_url:
                    vote_url = URL(vote_url)
                    yield FloorVote(
                        dict(date=vote_date, chamber="upper", bill=self.input),
                        source=vote_url,
                    )
                elif "HouseVote" in vote_url:
                    vote_url = URL(vote_url)
                    yield FloorVote(
                        dict(
                            date=vote_date,
                            chamber="lower",
                            bill=self.input,
                        ),
                        source=vote_url,
                    )
                else:
                    vote_url = URL(vote_url)
                    yield UpperComVote(
                        dict(date=vote_date, bill=self.input),
                        source=vote_url,
                    )
        else:
            self.logger.warning("No vote table for {}".format(self.input.identifier))


def _vote_pdf_stamp_matches_table_row(pdf_header, row_start_date):
    """True unless the vote PDF's own "Date:/Time:" stamp shows it is a different vote from the bill page's row.

    flsenate.gov numbers a bill's Senate floor votes per bill and sometimes reuses a number: the file
    SenateVote_s07040__011.PDF is linked from both the 2/11 Third Reading row and the 3/13 Returning
    Messages row and now holds only the 3/13 vote (OPEN-1365). Read for the 2/11 row it would store March's
    tally under February's date. The row's time is stored by the date parse above with the AM/PM ignored
    (1:26 PM -> 01:26), so the clock is compared on a 12-hour face. A header that cannot be read counts as
    a match: no vote is dropped on a format we do not understand.
    """
    m_date = re.search(r"Date:\s*(\d{2})/(\d{2})/(\d{4})", pdf_header)
    m_time = re.search(r"Time:\s*(\d{1,2}):(\d{2})\s*([AP]M)", pdf_header)
    if not (m_date and m_time) or not row_start_date:
        return True
    row = datetime.datetime.fromisoformat(str(row_start_date)[:19])
    pdf_date = datetime.date(int(m_date.group(3)), int(m_date.group(1)), int(m_date.group(2)))
    return (
        row.date() == pdf_date
        and row.hour % 12 == int(m_time.group(1)) % 12
        and row.minute == int(m_time.group(2))
    )


class FloorVote(PdfPage):
    preserve_layout = True

    def process_page(self):
        MOTION_INDEX = 4
        TOTALS_INDEX = 6
        VOTE_START_INDEX = 9

        lines = self.text.splitlines()

        if len(lines) < 2:
            self.logger.warning("Bad PDF! " + self.source.url)
            return

        if not _vote_pdf_stamp_matches_table_row(
            "\n".join(lines[:3]), self.input["date"]
        ):
            self.logger.warning(
                f"Vote PDF {self.source.url} is a different vote from the bill "
                f"page's {self.input['date']} row (the file was reused by a later "
                "vote); skipping this row (OPEN-1365)"
            )
            return

        motion = lines[MOTION_INDEX].strip()
        # Sometimes there is no motion name, only "Passage" in the line above
        if not motion and not lines[MOTION_INDEX - 1].startswith("Calendar Page:"):
            motion = lines[MOTION_INDEX - 1]
            MOTION_INDEX -= 1
            TOTALS_INDEX -= 1
            VOTE_START_INDEX -= 1
        else:
            assert motion, "Floor vote's motion name appears to be empty"

        for _extra_motion_line in range(2):
            MOTION_INDEX += 1
            if lines[MOTION_INDEX].strip():
                motion = "{}, {}".format(motion, lines[MOTION_INDEX].strip())
                TOTALS_INDEX += 1
                VOTE_START_INDEX += 1
            else:
                break

        (yes_count, no_count, nv_count) = [
            int(x)
            for x in re.search(
                r"^\s+Yeas - (\d+)\s+Nays - (\d+)\s+Not Voting - (\d+)\s*$",
                lines[TOTALS_INDEX],
            ).groups()
        ]
        result = "pass" if yes_count > no_count else "fail"

        vote = VoteEvent(
            start_date=self.input["date"],
            chamber=self.input["chamber"],
            bill=self.input["bill"],
            motion_text=motion,
            result=result,
            classification=classify_motion("fl", motion),
        )
        vote.add_source(self.source.url)
        vote.set_count("yes", yes_count)
        vote.set_count("no", no_count)
        vote.set_count("not voting", nv_count)

        for line in lines[VOTE_START_INDEX:]:
            if not line.strip():
                break

            if " President " in line:
                line = line.replace(" President ", " ")
            elif " Speaker " in line:
                line = line.replace(" Speaker ", " ")

            # Votes follow the pattern of:
            # [vote code] [member name]-[district number]
            for vtype, member in re.findall(r"\s*(Y|N|EX|AV)\s+(.*?)-\d{1,3}\s*", line):
                vtype = {"Y": "yes", "N": "no", "EX": "excused", "AV": "abstain"}[vtype]
                member = member.strip()
                vote.vote(vtype, member)

        # check totals line up
        yes_count = no_count = nv_count = 0
        for vc in vote.counts:
            if vc["option"] == "yes":
                yes_count = vc["value"]
            elif vc["option"] == "no":
                no_count = vc["value"]
            else:
                nv_count += vc["value"]

        for vr in vote.votes:
            if vr["option"] == "yes":
                yes_count -= 1
            elif vr["option"] == "no":
                no_count -= 1
            else:
                nv_count -= 1

        if yes_count != 0 or no_count != 0:
            # A vote PDF occasionally has font-encoding corruption or an
            # unparsable row that throws the reconciled yes/no tally off by a
            # few votes (seen live on FL 2024's HB 5001 vote #18). Previously
            # this raised and crashed the entire multi-hour session scrape
            # over one bad vote record. Matches the log-and-skip convention
            # already used elsewhere in this file for other malformed FL PDF
            # data (UpperComVote's missing-totals case, HouseSearchPage's
            # WAF/404 handling).
            self.logger.warning(
                f"Vote count doesn't reconcile at {self.source.url} "
                f"(yes={yes_count}, no={no_count} after subtracting parsed "
                "votes); skipping this vote"
            )
            return

        if nv_count != 0:
            # On a rare occasion, a member won't have a vote code,
            # which indicates that they didn't vote. The totals reflect
            # this.
            self.logger.info("Votes don't add up; looking for additional ones")
            for line in lines[VOTE_START_INDEX:]:
                if not line.strip():
                    break
                for member in re.findall(r"\s{8,}([A-Z][a-zà-ÿ\'].*?)-\d{1,3}", line):
                    member = member.strip()
                    vote.vote("not voting", member)
        yield vote


class UpperComVote(PdfPage):
    preserve_layout = True

    def process_page(self):
        lines = self.text.splitlines()
        if len(lines) < 5:
            self.logger.warning(f"Couldn't split {self.text}, skipping")
            return

        motion_regex = re.compile(r"final action:", re.IGNORECASE)
        motion = None
        for line in lines:
            if motion_regex.search(line):
                # maxsplit=1: a line can contain "final action:" more than once,
                # which made the 2-tuple unpack raise ValueError and abort the whole
                # FL scrape. Take everything after the first occurrence as the motion.
                (_, motion) = motion_regex.split(line, maxsplit=1)
                motion = motion.strip()
        if not motion:
            self.logger.warning("Vote appears to be empty")
            return

        vote_top_row = [
            lines.index(x)
            for x in lines
            if re.search(r"^\s+Yea\s+Nay.*?(?:\s+Yea\s+Nay)+$", x)
        ][0]
        yea_columns_end = lines[vote_top_row].index("Yea") + len("Yea")
        nay_columns_begin = lines[vote_top_row].index("Nay")

        votes = {"yes": [], "no": [], "other": []}
        for line in lines[(vote_top_row + 1) :]:
            if line.strip():
                member = re.search(
                    r"""(?x)
                        ^\s+(?:[A-Z\-]+)?\s+    # Possible vote indicator
                        ([A-Z][a-z]+            # Name must have lower-case characters
                        [\w\-\s]+)              # Continue looking for the rest of the name
                        (?:,[A-Z\s]+?)?         # Leadership has an all-caps title
                        (?:\s{2,}.*)?           # Name ends when many spaces are seen
                        """,
                    line,
                ).group(1)
                # sometimes members have trailing X's from other motions in the
                # vote sheet we aren't collecting
                member = re.sub(r"(\s+X)+", "", member)
                # Usually non-voting members won't even have a code listed
                # Only a couple of codes indicate an actual vote:
                # "VA" (vote after roll call) and "VC" (vote change)
                did_vote = bool(re.search(r"^\s+(X|VA|VC)\s+[A-Z][a-z]", line))
                if did_vote:
                    # Check where the "X" or vote code is on the page
                    vote_column = len(line) - len(line.lstrip())
                    if vote_column <= yea_columns_end:
                        votes["yes"].append(member)
                    elif vote_column >= nay_columns_begin:
                        votes["no"].append(member)
                    else:
                        raise ValueError(
                            "Unparsable vote found for {} in {}:\n{}".format(
                                member, self.source.url, line
                            )
                        )
                else:
                    votes["other"].append(member)

            # End loop as soon as no more members are found
            else:
                break

        totals = re.search(r"(?msu)\s+(\d{1,3})\s+(\d{1,3})\s+.*?TOTALS", self.text)
        if not totals:
            self.logger.warning(f"Missing totals for {self.source.url}, skipping")
            return

        totals = totals.groups()
        yes_count = int(totals[0])
        no_count = int(totals[1])
        result = "pass" if (yes_count > no_count) else "fail"

        vote = VoteEvent(
            start_date=self.input["date"],
            bill=self.input["bill"],
            chamber="upper",
            motion_text=motion,
            classification="committee-passage",
            result=result,
        )
        vote.add_source(self.source.url)
        vote.set_count("yes", yes_count)
        vote.set_count("no", no_count)
        vote.set_count("other", len(votes["other"]))

        # set voters
        for vtype, voters in votes.items():
            for voter in voters:
                # Removes the few voter names with a ton of extra spaces and a code (VA, VC)
                # at the end.
                # Ex: Cruz                                                               VA
                voter = re.split(r"\s{2,}", voter.strip())[0]
                if len(voter) > 0:
                    vote.vote(vtype, voter)

        yield vote


# Shared bounded-retry budget for the flhouse.gov House-vote chain's three
# sequential hops (HouseSearchPage -> HouseBillPage -> HouseComVote). OPEN-63
# gave HouseSearchPage its own retry against the F5 WAF's transient
# "Request Rejected" page; OPEN-66 found the same stale-cookie/WAF condition
# can hit hops 2 and 3 just as easily, but neither had any retry or logging at
# all -- a bill's House committee votes could vanish completely silently. One
# shared constant/helper (below) instead of three independent copies, so a
# future 4th hop (or a change to the WAF's block-page markup) only needs
# updating in one place -- mirrors scrapers/mi/_waf_circuit_breaker.py, which
# exists for the same reason (OPEN-18 -> OPEN-22 -> OPEN-30 kept extending a
# fix that started out living in only one call site).
# OPEN-555: read from the manifest's waf.max_attempts; 3 is the fallback until both hosts and the
# image carry the field.
FLHOUSE_WAF_MAX_ATTEMPTS = manifest_value("fl", "waf.max_attempts", 3)

# OPEN-555: the bill loop's own circuit breaker (_process_bill_list): after this many bills fail in a
# row, pause this many seconds. Read from the manifest's waf.cooldown_after_failures / waf.cooldown_s;
# 3 and 300 (5 minutes) are the fallback until both hosts and the image carry the fields.
FL_COOLDOWN_AFTER_FAILURES = manifest_value("fl", "waf.cooldown_after_failures", 3)
FL_COOLDOWN_SECONDS = manifest_value("fl", "waf.cooldown_s", 300)

# OPEN-774: seconds to wait before each new try when a House visit fails outright, cookie visit
# included. On 11-22 flhouse.gov redirect-looped every visitor for about 7 minutes (23:01-23:08
# UTC) and one failed cookie visit stopped the whole session's collection; these waits add up to
# 14 minutes, so an outage like that one is outlasted.
FLHOUSE_OUTAGE_WAITS = (60, 180, 600)


def _is_flhouse_outage(e: Exception) -> bool:
    """OPEN-774: flhouse.gov could not be reached at all -- the cookie visit's browser failed, or
    the request itself failed (a redirect loop, a refused or dropped connection, a timeout). A
    "Request Rejected" page is not an outage: it keeps its own handling and never waits (OPEN-402).
    """
    if isinstance(e, PlaywrightError):
        return True
    return isinstance(e, WafBlockDetected) and isinstance(
        e.__cause__, (ConnectionError, RemoteDisconnected, URLError, RequestException)
    )


def _flhouse_bill_label(page) -> str:
    """Bill identifier for a House-vote-chain Page's log messages, tolerating
    a missing/placeholder `.input` (e.g. a unit test constructing the Page
    directly to exercise accept_response in isolation)."""
    return getattr(page.input, "identifier", "unknown bill")


def _is_flhouse_not_found_page(page) -> bool:
    """True if `page` is flhouse.gov's genuine "page not found" response.

    Distinct from a WAF block: this means the requested bill/vote really
    doesn't exist at this URL, not that the WAF is (transiently) rejecting a
    legitimate request -- so callers should accept it immediately with no
    retry.
    """
    return len(page.xpath("//div[@class='page-404']")) > 0


def _flhouse_waf_retry_verdict(
    response: requests.Response,
    page,
    attempts: int,
    max_attempts: int,
    logger,
    label: str,
) -> typing.Optional[bool]:
    """Shared WAF-"Request Rejected"-block detection for the House-vote
    chain's accept_response hooks (OPEN-66, extending OPEN-63's HouseSearchPage
    fix to all 3 hops).

    `attempts` must already reflect this call (1-indexed; the caller
    increments its own per-page attempt counter before calling this).
    Returns True to accept the response, False to reject it (spatula retries:
    a fresh get_response() call, which re-triggers _FLHouseWAFSource's
    cookie-drop, after a short sleep), or None if this isn't a recognized WAF
    block page -- callers should then apply their own page-specific judgment
    about an otherwise-clean but unexpectedly empty response.
    """
    request_rejected_msg = page.xpath("//title[contains(text(), 'Request Rejected')]")
    if len(request_rejected_msg) == 0:
        return None

    is_final_attempt = attempts >= max_attempts
    if not is_final_attempt:
        logger.warning(
            f"flhouse.gov WAF rejection at {response.url} for {label}; "
            f"retrying (attempt {attempts}/{max_attempts})"
        )
        return False
    # Retries exhausted -- accept so spatula doesn't raise RejectedResponse
    # and crash the run; this hop's data is skipped, same as before this fix,
    # just only after really trying.
    logger.warning(
        f"flhouse.gov WAF rejection persists at {response.url} for {label} "
        f"after {attempts} attempts; giving up"
    )
    return True


class _FLHouseWAFSource(URL):
    """Source for flhouse.gov, which sits behind an F5 BIG-IP ASM WAF.

    The WAF hands out a ``session_cookie_mfhp`` cookie that is valid for only
    ~1 hour. spatula runs an entire scrape on a single persistent scrapelib
    session, so any scrape lasting longer than that hour (a full FL regular
    session takes 26+ hrs) keeps presenting the now-expired cookie. The WAF then
    answers with a "Request Rejected" block page — served with HTTP 200 — for
    *every* subsequent request, silently dropping all remaining House committee
    votes for the rest of the run.

    Dropping the stale flhouse.gov cookies before each request forces a fresh
    WAF session; a cold request is served real content plus a new cookie in a
    single response, so House lookups keep working for the whole scrape.
    """

    def get_response(self, scraper):
        # scrapelib.Scraper subclasses requests.Session, so .cookies is the jar.
        for cookie in [c for c in scraper.cookies if "flhouse.gov" in (c.domain or "")]:
            try:
                scraper.cookies.clear(cookie.domain, cookie.path, cookie.name)
            except KeyError:
                pass
        return super().get_response(scraper)


class _FLHouseCookieProviderSource(URL):
    """OPEN-84: fetches flhouse.gov via FL's resilience profile (OPEN-54's
    RESILIENCE_PROFILES["fl"]/FL_COOKIE_PROVIDER) instead of _FLHouseWAFSource's blind
    cookie-drop-and-retry above.

    A live test (2026-08-15, OPEN-66's backfill investigation) found _FLHouseWAFSource's
    approach fails 100% of the time against a real sustained WAF block: 3 rapid hits to the
    identical URL within ~13-14 seconds is itself a plausible bot signature (this WAF blocks
    on User-Agent alone, see fl_cookies.py), and that retry loop had never actually fired
    against the live WAF before that test. A real Playwright-warmed cookie + matching
    User-Agent (CookieProvider.fetch_with_retry -- the same invalidate-and-rewarm-once
    contract MI's mi_waf_get() uses) got real content on the first attempt against bills that
    100% failed via the old approach moments earlier.

    accept_response()'s own WAF-classification/logging (_flhouse_waf_retry_verdict) is
    unchanged and still gets a chance to retry -- spatula re-invokes get_response() on a
    False verdict, which re-runs fetch_with_retry() here too, so a still-failing request gets
    a fresh cookie re-warm on each spatula-level retry as well, not just fetch_with_retry's
    own single internal one.
    """

    def get_response(self, scraper):
        # This source bypasses patched_get_response, so give it the same default timeout:
        # without one a stalled flhouse.gov connection hangs the scrape (spatula's default is none)
        if self.timeout is None:
            self.timeout = 60
        profile = RESILIENCE_PROFILES["fl"]

        def do_request(cookies: dict, user_agent: str) -> requests.Response:
            headers = dict(self.headers or {})
            headers["User-Agent"] = user_agent
            try:
                resp = scraper.request(
                    method=self.method,
                    url=self.url,
                    data=self.data,
                    headers=headers,
                    verify=self.verify,
                    timeout=self.timeout,
                    cookies=cookies,
                )
            except (
                ConnectionError,
                RemoteDisconnected,
                URLError,
                RequestException,
            ) as e:
                raise WafBlockDetected(str(e)) from e
            if content_matches_block_markers(resp.content):
                raise WafBlockDetected(
                    "response matched known WAF block-page heuristic"
                )
            return resp

        # OPEN-774: fetch_with_retry re-warms the cookie once and then lets the error go, and a
        # failed cookie visit (a browser error, not WafBlockDetected) was never caught at all:
        # either one stopped the whole session. When the site is unreachable, wait and try again
        # before giving up.
        tries = len(FLHOUSE_OUTAGE_WAITS) + 1
        for attempt in range(1, tries + 1):
            try:
                return profile.cookie_provider.fetch_with_retry(do_request)
            except (WafBlockDetected, PlaywrightError) as e:
                if not _is_flhouse_outage(e):
                    raise
                if attempt == tries:
                    logger.error(
                        f"fl: flhouse.gov still failing at {self.url} after {tries} tries "
                        f"({str(e)[:200]}); giving up"
                    )
                    raise
                wait = FLHOUSE_OUTAGE_WAITS[attempt - 1]
                logger.warning(
                    f"fl: flhouse.gov failed at {self.url} ({str(e)[:200]}); "
                    f"trying again in {wait}s (try {attempt}/{tries})"
                )
                time.sleep(wait)


class HouseSearchPage(HtmlListPage):
    """
    House committee roll calls are not available on the Senate's
    website. Furthermore, the House uses an internal ID system in
    its URLs, making accessing those pages non-trivial.

    This will fetch all the House committee votes for the
    given bill, and add the votes to that object.
    """

    input_type = Bill
    example_input = Bill(
        "HB 1", "2020", "title", chamber="upper", classification="bill"
    )
    selector = XPath('//a[contains(@href, "/Bills/billsdetail.aspx?BillId=")]/@href')

    # Bounded retry budget for accept_response's transient-failure branches below
    # (OPEN-63). Passed as _FLHouseWAFSource's own `retries` so spatula's built-in
    # retry loop (Page._fetch_data) has a matching total budget -- accept_response
    # always gives up (returns True) with at least one spatula attempt to spare,
    # so it can never let spatula's own retries run out and raise RejectedResponse
    # (which would crash the whole scrape). See accept_response for the actual
    # retry/give-up logic. Aliases the shared FLHOUSE_WAF_MAX_ATTEMPTS constant
    # (OPEN-66) -- kept as its own class attribute since it predates that constant
    # and existing tests reference it by this name.
    HOUSE_SEARCH_MAX_ATTEMPTS = FLHOUSE_WAF_MAX_ATTEMPTS

    def get_source_from_input(self):
        url = "https://flhouse.gov/Sections/Bills/bills.aspx"
        # Keep the digits, as of 2025 flhouse.gov seems to be stripping any trailing letters
        # eg entering "1A" into https://flhouse.gov/Sections/Bills/bills.aspx results in
        # a URL param that looks like billNumber=1
        bill_number = re.search(r"^\w+\s(\d+)\w*$", self.input.identifier).group(1)
        try:
            session_number = self.input._fl_house_session_number
        except AttributeError as e:
            raise ValueError(
                "Missing Florida House session number for "
                f"{self.input.legislative_session}; add extras.session_number to "
                "the session metadata in scrapers/fl/__init__.py"
            ) from e

        form = {"Chamber": "B", "SessionId": session_number, "BillNumber": bill_number}
        return _FLHouseCookieProviderSource(
            url + "?" + urlencode(form),
            method="GET",
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
                "Host": "flhouse.gov",
                # OPEN-84: the actual outgoing User-Agent is now overridden per-request by
                # _FLHouseCookieProviderSource with FL_COOKIE_PROVIDER's real captured UA --
                # this one is only a fallback default for do_request's headers.update() base.
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            },
            retries=self.HOUSE_SEARCH_MAX_ATTEMPTS,
        )

    def accept_response(self, response: requests.Response):
        # Check if the page response is an annoying 404 error message in the HTML
        # which sometimes happens despite a 200 HTTP code response
        # which looks like:
        # <div class="page-404">
        # We're Sorry, the page you requested can not <br/> be located within FLHouse.gov
        page = lxml.html.fromstring(response.content)
        if _is_flhouse_not_found_page(page):
            # Bill simply doesn't exist on flhouse.gov — accept the empty page
            # so process_page yields nothing rather than crashing the scrape.
            self.logger.info(
                f"Bill not found on flhouse.gov at {response.url}; skipping house committee votes"
            )
            return True

        # attempts is 1-indexed: this is the Nth time accept_response has been
        # called for this page's source (spatula re-invokes it once per retry).
        attempts = getattr(self, "_house_search_attempts", 0) + 1
        self._house_search_attempts = attempts

        # F5 WAF rejection ("Request Rejected" page) despite the fresh session
        # minted by _FLHouseWAFSource (OPEN-27's stale-cookie fix) -- OPEN-66
        # shares this detection+retry decision across all 3 House-vote hops
        # (see _flhouse_waf_retry_verdict).
        verdict = _flhouse_waf_retry_verdict(
            response,
            page,
            attempts,
            self.HOUSE_SEARCH_MAX_ATTEMPTS,
            self.logger,
            f"House search for {_flhouse_bill_label(self)}",
        )
        if verdict is not None:
            return verdict

        # Neither a genuine 404 nor a recognized WAF block page, but also check
        # whether it actually contains what process_page's selector expects
        # (OPEN-41's note recorded a "could not find bill in House Search"
        # SelectorError miss even on a scrape with no WAF rejections at all --
        # a search-page-shaped response that just came back empty). Retry that
        # too, bounded the same way, before falling through to let process_page's
        # existing SelectorError handling log the final skip. This "empty result
        # is worth retrying" judgment is local to HouseSearchPage, not shared --
        # unlike here, HouseBillPage's equivalent empty case (no "See Votes"
        # links) is a normal, common, non-error state (OPEN-66).
        is_final_attempt = attempts >= self.HOUSE_SEARCH_MAX_ATTEMPTS
        has_results = bool(page.xpath(self.selector.xpath))
        if not has_results and not is_final_attempt:
            self.logger.warning(
                f"flhouse.gov search returned no matching results at {response.url}; "
                f"retrying (attempt {attempts}/{self.HOUSE_SEARCH_MAX_ATTEMPTS})"
            )
            return False
        return True

    def process_item(self, item):
        # _FLHouseCookieProviderSource (OPEN-84) so hop 2 fetches through FL's real
        # resilience profile, same as hop 1, matching HouseBillPage.accept_response's
        # retry budget below (OPEN-66).
        source = _FLHouseCookieProviderSource(
            f"{item}", retries=FLHOUSE_WAF_MAX_ATTEMPTS
        )
        return HouseBillPage(self.input, source=source)

    # Override so that we can handle occasional bill that does not show up in search
    # by catching SelectorError. By the time we get here, accept_response has
    # already retried an empty-results page HOUSE_SEARCH_MAX_ATTEMPTS times
    # (OPEN-63) -- this is the defensive final catch for whatever's left after
    # those retries: a bill genuinely absent from House's search, or (rarely)
    # still-empty results despite retrying.
    def process_page(self) -> typing.Iterable[typing.Any]:
        if not self.selector:
            raise NotImplementedError("must either provide selector or override scrape")
        try:
            items = self.selector.match(self.root)
            yield from self._process_or_skip_loop(items)
        except SelectorError:
            # Occasionally a bill will not appear in House search even though it should!
            self.logger.error(
                f"Selector Error at source {self.source}, could not find bill in House Search"
            )


class HouseBillPage(HtmlListPage):
    selector = XPath('//a[text()="See Votes"]/@href', min_items=0)
    example_input = Bill(
        "HB 1", "2020", "title", chamber="upper", classification="bill"
    )
    example_source = (
        "https://www.myfloridahouse.gov/Sections/Bills/billsdetail.aspx?BillId=69746"
    )

    def accept_response(self, response: requests.Response):
        # OPEN-66: this hop had no accept_response at all before -- a stale
        # WAF cookie or transient rejection here silently yielded zero "See
        # Votes" links (selector has min_items=0), indistinguishable in logs
        # from a bill that genuinely had no House committee action.
        page = lxml.html.fromstring(response.content)
        if _is_flhouse_not_found_page(page):
            self.logger.info(
                f"House bill detail page not found on flhouse.gov at "
                f"{response.url}; skipping house committee votes for "
                f"{_flhouse_bill_label(self)}"
            )
            return True

        attempts = getattr(self, "_house_bill_attempts", 0) + 1
        self._house_bill_attempts = attempts

        verdict = _flhouse_waf_retry_verdict(
            response,
            page,
            attempts,
            FLHOUSE_WAF_MAX_ATTEMPTS,
            self.logger,
            f"House bill detail for {_flhouse_bill_label(self)}",
        )
        if verdict is not None:
            return verdict

        # Zero "See Votes" links after passing the WAF/404 checks is a normal,
        # common state (a bill with no House committee action) -- not itself
        # an error, so it's accepted and not retried. Logged (info, not
        # warning) so it's distinguishable from a WAF-drop, which now always
        # logs its own warning above -- closing the observability gap AC2's
        # multi-run sampling needs to tell "genuinely no votes" apart from
        # "silently dropped."
        if not page.xpath(self.selector.xpath):
            self.logger.info(
                f"No 'See Votes' links found for {_flhouse_bill_label(self)} at "
                f"{response.url}; likely no House committee action recorded"
            )
        return True

    def process_item(self, item):
        # _FLHouseCookieProviderSource (OPEN-84) so hop 3 fetches through FL's real
        # resilience profile, same as hops 1/2 (OPEN-66).
        source = _FLHouseCookieProviderSource(
            f"{item}", retries=FLHOUSE_WAF_MAX_ATTEMPTS
        )
        return HouseComVote(self.input, source=source)


class HouseComVote(HtmlPage):
    example_input = Bill(
        "HB 1", "2020", "title", chamber="upper", classification="bill"
    )
    example_source = (
        "https://www.myfloridahouse.gov/Sections/Committees/billvote.aspx?"
        "VoteId=54381&IsPCB=0&BillId=69746"
    )

    def accept_response(self, response: requests.Response):
        # OPEN-66: this hop (like HouseBillPage) had no accept_response at
        # all before -- a stale WAF cookie or transient rejection here
        # silently produced a page with no lblTotal span, which process_page
        # already guards against but never explained.
        page = lxml.html.fromstring(response.content)
        if _is_flhouse_not_found_page(page):
            self.logger.info(
                f"House committee vote page not found on flhouse.gov at "
                f"{response.url}; skipping vote for {_flhouse_bill_label(self)}"
            )
            return True

        attempts = getattr(self, "_house_com_vote_attempts", 0) + 1
        self._house_com_vote_attempts = attempts

        verdict = _flhouse_waf_retry_verdict(
            response,
            page,
            attempts,
            FLHOUSE_WAF_MAX_ATTEMPTS,
            self.logger,
            f"House committee vote for {_flhouse_bill_label(self)}",
        )
        if verdict is not None:
            return verdict
        return True

    def process_page(self):
        # Checks to see if any vote totals are provided
        if (
            len(
                self.root.xpath(
                    '//span[contains(@id, "ctl00_MainContent_lblTotal")]/text()'
                )
            )
            > 0
        ):
            (date,) = self.root.xpath('//span[contains(@id, "lblDate")]/text()')
            date = format_datetime(
                datetime.datetime.strptime(date, "%m/%d/%Y %I:%M:%S %p"), "US/Eastern"
            )
            # ctl00_MainContent_lblTotal //span[contains(@id, "ctl00_MainContent_lblTotal")]
            yes_count = int(
                self.root.xpath('//span[contains(@id, "lblYeas")]/text()')[0]
            )
            no_count = int(
                self.root.xpath('//span[contains(@id, "lblNays")]/text()')[0]
            )
            other_count = int(
                self.root.xpath('//span[contains(@id, "lblMissed")]/text()')[0]
            )
            result = "pass" if yes_count > no_count else "fail"

            (committee,) = self.root.xpath(
                '//span[contains(@id, "lblCommittee")]/text()'
            )
            (action,) = self.root.xpath('//span[contains(@id, "lblAction")]/text()')
            motion = "{} ({})".format(action, committee)

            vote = VoteEvent(
                start_date=date,
                bill=self.input,
                chamber="lower",
                motion_text=motion,
                result=result,
                classification="committee-passage",
            )
            vote.add_source(self.source.url)
            vote.set_count("yes", yes_count)
            vote.set_count("no", no_count)
            vote.set_count("not voting", other_count)

            for member_vote in self.root.xpath(
                '//div[contains(@class, "vote-list")]/div[@role="row"]'
                '[not(contains(@class, "sr-only"))]'
            ):
                (member,) = member_vote.xpath("span[2]//text()")
                (member_vote,) = member_vote.xpath(
                    'span[1]/span[@aria-hidden="true"]/text()'
                )

                member = member.strip()
                member_vote = member_vote.strip()
                if member_vote == "Y":
                    vote.yes(member)
                elif member_vote == "N":
                    vote.no(member)
                # Parenthetical votes are shown as "Did Not Vote" and are
                # counted in Total Missed, same as "-"
                elif member_vote == "-" or re.search(r"\([YN]\)", member_vote):
                    vote.vote("not voting", member)
                else:
                    raise ValueError("Unknown vote type found: {}".format(member_vote))

            parsed = (
                sum(1 for v in vote.votes if v["option"] == "yes"),
                sum(1 for v in vote.votes if v["option"] == "no"),
                sum(1 for v in vote.votes if v["option"] == "not voting"),
            )
            if parsed != (yes_count, no_count, other_count):
                # The member rows do not add up to the page's own totals. The old markup
                # produced tallies with no members at all, silently, for 2,458 stored
                # committee votes (OPEN-402); a partial match after a markup change would
                # look the same, so say so whenever the two disagree.
                self.logger.warning(
                    f"House committee vote page {self.source.url} for "
                    f"{_flhouse_bill_label(self)}: member rows do not match the page's "
                    f"totals (yes/no/not voting: parsed {parsed}, declared "
                    f"{(yes_count, no_count, other_count)}); flhouse.gov's markup may "
                    "have changed"
                )

            return vote
        else:
            # OPEN-66: this was fully silent before -- reaching this page at
            # all means a real "See Votes" link was already followed
            # (HouseBillPage's selector isn't min_items=0-empty-tolerant the
            # way it is for the "no links at all" case), so an empty result
            # here is more suspicious than HouseBillPage's equivalent case.
            self.logger.warning(
                f"No vote totals found on House committee vote page "
                f"{self.source.url} for {_flhouse_bill_label(self)}; passed "
                "WAF/404 checks but expected vote-tally spans are missing"
            )


class FlBillScraper(Scraper):
    def get_house_session_number(self, session):
        for metadata in self.jurisdiction.legislative_sessions:
            if metadata["identifier"] == session:
                session_number = metadata.get("extras", {}).get("session_number")
                if session_number:
                    return session_number
                break

        raise ValueError(
            "Missing Florida House session number for "
            f"{session}; add extras.session_number to the session metadata in "
            "scrapers/fl/__init__.py"
        )

    # bill_no can be set to one bill or a comma-separated list to target just those,
    # e.g. os-update fl --scrape bills session=2026 bill_no=HB53,HB99,HB243
    # Deliberately a single scrape() call/circuit-breaker context for the whole list
    # (not one process per bill) so a real WAF block still gets _process_bill_list's
    # normal 3-consecutive-failures/5-minute cooldown, same as a full session scrape.
    def scrape(self, session=None, start=None, bill_no=None):
        self.raise_errors = False
        self.retry_attempts = 5
        self.retry_wait_seconds = 5
        house_session_number = self.get_house_session_number(session)

        start_dt = None
        if start:
            try:
                start_dt = datetime.datetime.strptime(start, "%Y-%m-%dT%H:%M:%S")
            except ValueError:
                self.warning(f"Invalid start= '{start}', doing full scrape")

        # Set up a circuit breaker to track consecutive failures
        self._consecutive_failures = 0
        self._max_consecutive_failures = FL_COOLDOWN_AFTER_FAILURES
        self._circuit_breaker_timeout = FL_COOLDOWN_SECONDS

        self.headers["User-Agent"] = get_random_user_agent()

        # Set up connection pool reset
        self._last_reset_time = time.time()
        self._reset_interval = 600  # Reset connection pool every 10 minutes

        # Create a fresh session
        self._create_fresh_session()

        # spatula's logging is better than scrapelib's
        logging.getLogger("scrapelib").setLevel(logging.WARNING)

        bill_nos = None
        if bill_no:
            bill_nos = {
                re.sub(r"\s", "", b).upper() for b in bill_no.split(",") if b.strip()
            }

        # OPEN-123: filled in by BillList.process_item() as it matches each requested
        # number, then diffed against bill_nos once the list walk finishes below.
        matched_bill_nos = set()

        # The subjects PDF is fetched once here and handed to every page of the bill list,
        # instead of being declared as a per-BillList dependency that re-fetches it (upstream #5880).
        subjects = next(
            iter(
                SubjectPDF({"session": session}).do_scrape(scraper=VerifyingScraper())
            ),
            None,
        )
        if subjects is None:
            raise ValueError(
                f"Florida subjects PDF for {session} produced no subjects; not scraping "
                "bills without them"
            )

        # OPEN-642: ("S", "318") -> "SJR 318" for the whole session, for the Related Bills table.
        bill_ids = {}
        for identifier in BillIdList({"session": session}).do_scrape(
            scraper=VerifyingScraper()
        ):
            key = _fl_bill_key(identifier)
            if key:
                bill_ids[key] = identifier

        bill_list = BillList(
            {
                "session": session,
                "bill_ids": bill_ids,
                "house_session_number": house_session_number,
                "start": start_dt,
                "bill_nos": bill_nos,
                "matched_bill_nos": matched_bill_nos,
                "subjects": subjects,
            }
        )

        # Retry the bill-list walk itself without collapsing every bill into a list first
        # (fixed 2026-07-24 -- see PLAN-bill-document-provenance.md). The previous version wrapped
        # the entire scrape in `retry_on_connection_error(lambda: list(do_scrape_with_retry()))`,
        # which forced the whole session's bills to fully process in memory before any of them
        # got yielded/saved -- a crash near the end of a long session lost all of its progress.
        # That whole-session retry is no longer the primary safety net: _process_bill_list already
        # catches and logs a failure on any ONE bill and moves on to the next (its own circuit
        # breaker), and every individual HTTP request already retries via the patched_get_response
        # monkeypatch above. This loop is now just a backstop for failures in the bill-list
        # pagination walk itself (BillList.do_scrape()) -- retrying restarts that walk from the
        # beginning, but bills already yielded/saved before the failure stay saved, and re-scraping
        # them again is harmless (the importer already no-ops an unchanged bill).
        retries = 0
        max_retries, backoff, max_backoff = 3, 10, 120
        while True:
            try:
                yield from self._process_bill_list(bill_list)
                # OPEN-123: only on a completed walk -- a walk that died partway and is
                # about to be retried below hasn't finished looking, so warning here would
                # be premature. A retry restarts the walk from the beginning but keeps the
                # accumulated matches, so the diff stays correct across retries.
                if bill_nos:
                    for missing in sorted(bill_nos - matched_bill_nos):
                        self.warning(
                            f"Requested bill_no '{missing}' not found in session {session}"
                        )
                return
            except (
                ConnectionError,
                RemoteDisconnected,
                URLError,
                Timeout,
                RequestException,
            ) as e:
                retries += 1
                if retries > max_retries:
                    self.logger.error(
                        f"Max retries ({max_retries}) exceeded scraping bill list: {e}"
                    )
                    raise
                wait = min(backoff * (2 ** (retries - 1)), max_backoff)
                self.logger.warning(
                    f"Bill list scrape failed: {e}. Retrying in {wait}s "
                    f"(attempt {retries}/{max_retries})"
                )
                time.sleep(wait)

    def _create_fresh_session(self):
        """
        Create a fresh session with appropriate settings.
        """
        if hasattr(self, "session"):
            self.session.close()

        # Create a new session
        self.session = requests.Session()

        # Set up retry mechanism
        adapter = requests.adapters.HTTPAdapter(
            max_retries=self.retry_attempts,
            pool_connections=10,
            pool_maxsize=10,
            pool_block=False,
        )
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

        self.headers["User-Agent"] = get_random_user_agent()

        self.logger.info(
            f"Created fresh session with user agent: {self.headers['User-Agent']}"
        )

        return self.session

    def _reset_connection_pool_if_needed(self):
        """
        Reset the connection pool if it's been too long since the last reset.
        This helps prevent "Remote end closed connection without response" errors.
        """
        current_time = time.time()
        if current_time - self._last_reset_time > self._reset_interval:
            self.logger.info(
                f"Resetting connection pool after {self._reset_interval} seconds"
            )

            # Create a fresh session
            self._create_fresh_session()

            self._last_reset_time = current_time

    def _process_bill_list(self, bill_list):
        """
        Process the bill list with error handling and circuit breaker pattern.
        """
        for item in bill_list.do_scrape(scraper=VerifyingScraper()):
            try:
                # Reset connection pool if needed
                self._reset_connection_pool_if_needed()

                # Add a random delay between processing items
                add_random_delay(5, 10)

                # If we've had too many consecutive failures, pause for a while
                if self._consecutive_failures >= self._max_consecutive_failures:
                    self.logger.warning(
                        f"Circuit breaker triggered after {self._consecutive_failures} consecutive failures. "
                        f"Pausing for {self._circuit_breaker_timeout} seconds."
                    )
                    time.sleep(self._circuit_breaker_timeout)
                    self._consecutive_failures = 0

                    # Rotate user agent after circuit breaker timeout
                    self.headers["User-Agent"] = get_random_user_agent()

                yield item

                # Reset consecutive failures counter on success
                self._consecutive_failures = 0

            except Exception as e:
                self._consecutive_failures += 1
                self.logger.error(f"Error processing item: {e}")

                # If it's a connection error, add a longer delay
                if isinstance(e, (ConnectionError, RemoteDisconnected)):
                    self.logger.warning("Connection error. Adding longer delay.")
                    add_random_delay(5, 15)

                    # Rotate user agent after connection error
                    self.headers["User-Agent"] = get_random_user_agent()
