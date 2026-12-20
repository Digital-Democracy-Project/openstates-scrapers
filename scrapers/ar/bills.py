import csv
import re
import datetime
import pytz
import urllib.parse

from openstates.scrape import Scraper, Bill, VoteEvent
from openstates.exceptions import EmptyScrape, ScrapeError
from openstates.scrape.popolo import pseudo_organization

import lxml.html

from classify_motion import classify_motion

from .common import get_slug_for_session, get_biennium_year

TIMEZONE = pytz.timezone("US/Central")

# OPEN-1762: the range path is for the small sessions LegislativeMeasures.txt no longer lists (a special
# session has a few dozen measures). A session that lists more than this many is NOT read that way:
# a regular session is thousands of page requests and a partial read would look complete.
AR_RANGE_MEASURE_CAP = 150
_AR_CHAMBERS = {"H": "lower", "S": "upper"}
_AR_BILL_TYPES = {
    "B": "bill",
    "R": "resolution",
    "JR": "joint resolution",
    "CR": "concurrent resolution",
    "MR": "memorial",
    "CMR": "concurrent memorial",
}
_AR_ORGANIZATION_ENTITY_NAME_KEYWORDS = [
    "Committee",
    "House Management",
    "Senate Efficiency",
]


class ARBillScraper(Scraper):
    ftp_user = ""
    ftp_pass = ""
    bills = {}
    sponsors_chamber_cache = {}
    history = {}
    range_skipped_measures = ()

    def scrape(self, chamber=None, session=None):

        self.slug = get_slug_for_session(session)
        self.votes = []
        self.history = {}
        self.range_skipped_measures = []

        for i in self.jurisdiction.legislative_sessions:
            if i["identifier"] == session:
                self.session_name = i["name"]
                self.biennium = get_biennium_year(self.session_name)

        leg_chambers = [chamber] if chamber else ["upper", "lower"]

        for leg_chamber in leg_chambers:
            self.scrape_bill(leg_chamber, session)

        self.scrape_actions()

        if not self.bills and self.range_skipped_measures:
            # OPEN-1762: EmptyScrape is swallowed by the runner ("continuing without any results"),
            # so a session whose every measure was skipped would look like a clean empty run.
            raise ScrapeError(
                f"Every measure of {session} was skipped, none read: "
                f"{', '.join(self.range_skipped_measures)} (see the warnings)"
            )

        if not self.bills:
            raise EmptyScrape

        for bill_id, bill in self.bills.items():
            yield bill

        # OPEN-1174: scrape_bill_page yields the votes linked from each bill page; they were
        # being thrown away, so Arkansas never stored a vote.
        for vote in self.label_votes():
            yield vote

    def label_votes(self):
        """OPEN-1632: label each roll call from the bill's history, not from the vote page.

        An Arkansas vote page shows only a tally and names, so the page cannot say passed or failed.
        A roll call is the chamber's passage only when the same chamber's history line of the same
        date reads "Read the third time and passed|failed"; the result comes from that line. When
        several roll calls of the bill share that chamber and date (an amendment vote on
        third-reading day), only the one whose own history row also reads that way is labelled; if
        that does not pick exactly one, the day stays unlabelled. A vote with no matching history
        line is unlabelled (a veto-override vote keeps its own label).
        """
        for bill_id, vote in self.votes:
            day = str(vote.start_date)[:10]
            lines = [
                text
                for (actor, d, text) in self.history.get(bill_id, [])
                if pseudo_organization(None, actor, "legislature") == vote.organization
                and d == day
                and classify_motion("ar", text)
            ]
            same_day = [
                v
                for (b, v) in self.votes
                if b == bill_id
                and v.organization == vote.organization
                and str(v.start_date)[:10] == day
            ]
            if len(same_day) > 1:
                same_day = [v for v in same_day if classify_motion("ar", v.motion_text)]
            if vote.motion_classification == ["veto-override"]:
                pass
            elif len(lines) == 1 and same_day == [vote]:
                vote.motion_classification = ["passage"]
                vote.result = "fail" if "failed" in lines[0].lower() else "pass"
            else:
                vote.motion_classification = []
            yield vote

    def scrape_bill(self, chamber, session):
        url = "LegislativeMeasures.txt"

        page = csv.reader(self.get_utf_16_ftp_content(url).splitlines(), delimiter="|")

        # OPEN-1762: the file lists only the CURRENT session; a past or special session (2026S1) has
        # no row in it at all, and that is the only case read through the range list instead.
        session_rows = 0
        for row in page:
            bill_chamber = {"H": "lower", "S": "upper"}[row[0]]

            if row[-1] == self.slug:
                session_rows += 1

            if bill_chamber != chamber:
                continue
            bill_id = "%s%s %s" % (row[0], row[1], row[2])

            type_spec = re.match(r"(H|S)([A-Z]+)\s", bill_id).group(2)
            bill_type = {
                "B": "bill",
                "R": "resolution",
                "JR": "joint resolution",
                "CR": "concurrent resolution",
                "MR": "memorial",
                "CMR": "concurrent memorial",
            }[type_spec]

            if row[-1] != self.slug:
                self.warning(
                    f"Skipping row in session {row[-1]} because it does not match {self.slug}"
                )
                continue

            bill = Bill(
                bill_id,
                legislative_session=session,
                chamber=chamber,
                title=row[3],
                classification=bill_type,
            )
            bill.add_source(
                f"https://www.arkleg.state.ar.us/Bills/FTPDocument/?path=%2fSessionInformation%2{url}"
            )

            self.add_introduced_version(bill, session, bill_id)

            # scrape_bill_page is a generator: running it fills the bill and yields its votes,
            # which are kept and yielded by scrape() after the bills (OPEN-1174).
            self.votes.extend((bill_id, v) for v in self.scrape_bill_page(bill))

            self.bills[bill_id] = bill

        if session_rows == 0:
            self.scrape_bills_by_range(chamber, session)

    def add_introduced_version(self, bill, session, bill_id):
        # need year before if it's a fiscal or special session beyond first
        year = session[0:4]
        if len(session) > 4 and session[-1] != "1":
            year = int(year) - 1
        bill_url = bill_id.replace(" ", "")

        # versions for special sessions have a different format
        is_special = True if len(session) > 5 else False
        if is_special:
            version_url = f"https://www.arkleg.state.ar.us/Bills/FTPDocument?path=%2FBills%2F{self.slug}%2FPublic%2F{bill_url}.pdf"
        else:
            version_url = f"https://www.arkleg.state.ar.us/assembly/{year}/{self.slug}/Bills/{bill_url}.pdf"
        # OPEN-1289: the note was the bill id ("HB 1004"), which openstates-core note_stage()
        # cannot read, so every Arkansas version had no stage. "Introduced" is the base text.
        bill.add_version_link("Introduced", version_url, media_type="application/pdf")

    def odd_year(self):
        session_year = int(self.slug[:4])
        return session_year if session_year % 2 else session_year - 1

    def range_page_url(self):
        return (
            "https://www.arkleg.state.ar.us/Bills/SearchByRange"
            f"?ddBienniumSession={self.odd_year()}%2F{self.slug}"
        )

    def bill_page_url(self, measureno):
        return (
            "https://www.arkleg.state.ar.us/assembly/%s/%s/"
            "Pages/BillInformation.aspx?measureno=%s"
            % (self.odd_year(), self.slug, measureno)
        )

    def parse_measure_range(self, html):
        """The measures the legislature's "Search by Range" page lists for the session, as
        (prefix, number) pairs: each row reads "HB1001 through HB1040"."""
        page = lxml.html.fromstring(html)
        measures = []
        for cell in page.xpath(
            "//*[@id='billTypesListWrapper']//div[a]/following-sibling::div"
        ):
            found = re.match(
                r"^\s*([A-Z]+)(\d+)\s+through\s+([A-Z]+)(\d+)\s*$",
                cell.text_content(),
            )
            if not found or found.group(1) != found.group(3):
                continue
            for number in range(int(found.group(2)), int(found.group(4)) + 1):
                measures.append((found.group(1), number))
        return measures

    def scrape_bills_by_range(self, chamber, session):
        """OPEN-1762: the bills of a session LegislativeMeasures.txt no longer lists (2026S1),
        read from the session's own pages: the range list names the measures; each measure's
        BillInformation page gives the title, actions, sponsors, versions and votes. A page that
        fails or has no title is skipped with a warning and counted, never a crash."""
        range_url = self.range_page_url()
        measures = self.parse_measure_range(self.get(range_url).text)
        if not measures:
            self.warning(f"No measures listed by {range_url}")
            return
        if len(measures) > AR_RANGE_MEASURE_CAP:
            self.warning(
                f"{len(measures)} measures listed by {range_url}, more than the "
                f"{AR_RANGE_MEASURE_CAP} this path reads: reading none"
            )
            return

        skipped_measures = []
        for prefix, number in measures:
            measure_chamber = _AR_CHAMBERS.get(prefix[0])
            if measure_chamber is not None and measure_chamber != chamber:
                continue
            measureno = f"{prefix}{number}"
            bill_type = _AR_BILL_TYPES.get(prefix[1:])
            if measure_chamber is None or bill_type is None:
                self.warning(f"Skipping {measureno}: unknown measure type {prefix}")
                skipped_measures.append(measureno)
                continue
            try:
                html = self.get(self.bill_page_url(measureno)).text
                heading = lxml.html.fromstring(html).xpath("string(//h1)")
            except Exception as exc:  # an HTTP 4xx/5xx, or a body that is not a page at all
                self.warning(f"Skipping {measureno}: its page failed ({exc})")
                skipped_measures.append(measureno)
                continue
            titled = re.match(rf"^\s*{measureno}\s*-\s*(.+?)\s*$", heading)
            if not titled:
                self.warning(f"Skipping {measureno}: its page has no title")
                skipped_measures.append(measureno)
                continue

            bill_id = f"{prefix} {number}"
            page_url = self.bill_page_url(measureno)
            # OPEN-1762: a page shape nobody has seen (a vote count that is not a number, a history
            # date in another format, a table with other columns) skips THIS measure, not the run.
            # The measure is read completely into locals first; self.bills / self.votes / self.history
            # are touched only when the whole read succeeded, so a measure that fails halfway leaves
            # no half-built bill (no bill without its votes or actions) in the output.
            try:
                bill = Bill(
                    bill_id,
                    legislative_session=session,
                    chamber=chamber,
                    title=titled.group(1),
                    classification=bill_type,
                )
                bill.add_source(range_url)
                self.add_introduced_version(bill, session, bill_id)
                history = self.add_page_actions(
                    bill, bill_id, lxml.html.fromstring(html)
                )
                votes = [(bill_id, v) for v in self.scrape_bill_page(bill, html=html)]
            except Exception as exc:
                self.warning(
                    f"Skipping {measureno}: {type(exc).__name__} reading {page_url}: {exc}"
                )
                skipped_measures.append(measureno)
                continue
            self.history[bill_id] = history
            self.votes.extend(votes)
            self.bills[bill_id] = bill

        # one line for the whole run so far (the bills count is cumulative over the chamber passes too)
        self.range_skipped_measures = (
            list(self.range_skipped_measures) + skipped_measures
        )
        all_skipped = self.range_skipped_measures
        listed = f" ({', '.join(all_skipped)})" if all_skipped else ""
        self.info(
            f"Range list for {session}: {len(self.bills)} bills read, "
            f"{len(all_skipped)} measures skipped{listed}"
        )

    def add_page_actions(self, bill, bill_id, doc):
        """The actions of a bill whose session has no ChamberActions.txt rows: the "Bill Status
        History" table of its page (chamber, date, action, vote link). They also go into
        the history list this returns (the caller stores it in self.history, which label_votes() reads,
        as scrape_actions() does): nothing of the scraper's state is touched here, so a failure
        halfway leaves nothing behind."""
        history = []
        rows = doc.xpath(
            "//h3[normalize-space(.)='Bill Status History']/ancestor::div[@class='row'][1]"
            "/following-sibling::div[@id='tableDataWrapper']"
            "/div[@role='row' and not(contains(@class, 'tableHeader'))]"
        )
        for row in rows:
            cells = [" ".join(c.text_content().split()) for c in row.xpath("./div")]
            if len(cells) < 3 or not cells[2]:
                continue
            actor = {"house": "lower", "senate": "upper"}.get(
                cells[0].lower(), "legislature"
            )
            date = TIMEZONE.localize(
                datetime.datetime.strptime(cells[1], "%m/%d/%Y %I:%M:%S %p")
            )
            history.append((actor, date.strftime("%Y-%m-%d"), cells[2]))
            bill.add_action(
                cells[2],
                date,
                chamber=actor,
                classification=self.classify_action(cells[2]),
            )
        return history

    def classify_action(self, action):
        action_type = []
        if action.startswith("Filed"):
            action_type.append("introduction")
        elif action.startswith("Read first time") or action.startswith(
            "Read the first time"
        ):
            action_type.append("reading-1")
        if re.match("Read the first time, .*, read the second time", action):
            action_type.append("reading-2")
        elif action.startswith("Read the third time and passed"):
            action_type.append("passage")
            action_type.append("reading-3")
        elif action.startswith("Read the third time"):
            action_type.append("reading-3")
        elif action.startswith("DELIVERED TO GOVERNOR"):
            action_type.append("executive-receipt")
        elif action.startswith("Notification"):
            action_type.append("executive-signature")
        elif "vetoed by the Governor" in action or "Governor Vetoed" in action:
            action_type.append("executive-veto")
        elif "override" in action.casefold() and "veto passed" in action.casefold():
            action_type.append("veto-override-passage")
            action_type.append("passage")
        elif "override" in action.casefold() and "veto failed" in action.casefold():
            action_type.append("veto-override-failure")
            action_type.append("failure")

        if "referred to" in action:
            action_type.append("referral-committee")

        if "Returned by the Committee" in action:
            if "recommendation that it Do Pass" in action:
                action_type.append("committee-passage-favorable")
            else:
                action_type.append("committee-passage")

        if re.match(r"Amendment No\. \d+ read and adopted", action):
            action_type.append("amendment-introduction")
            action_type.append("amendment-passage")
        return action_type

    def scrape_actions(self):
        url = "ChamberActions.txt"
        page = csv.reader(self.get_utf_16_ftp_content(url).splitlines(), delimiter="|")

        for row in page:
            bill_id = "%s%s %s" % (row[1], row[2], row[3])

            if bill_id not in self.bills:
                continue

            if len(row) < 11:
                continue

            # different term
            if row[10] != self.slug:
                continue

            actor = {"H": "lower", "S": "upper"}[row[7].upper()]

            date = TIMEZONE.localize(
                datetime.datetime.strptime(row[5], "%Y-%m-%d %H:%M:%S.%f").replace(
                    microsecond=0
                )
            )

            action = row[6]

            self.history.setdefault(bill_id, []).append(
                (actor, date.strftime("%Y-%m-%d"), action)
            )

            action_type = self.classify_action(action)

            if not action:
                action = "[No text provided]"
            self.bills[bill_id].add_action(
                action, date, chamber=actor, classification=action_type
            )

    def get_entity_name(self, link):
        entity_type = "person"
        if any(keyword in link for keyword in _AR_ORGANIZATION_ENTITY_NAME_KEYWORDS):
            entity_type = "organization"
        return entity_type

    def get_chamber(self, name):
        chamber = ""
        if "senator" in name.lower() or "senate" in name.lower():
            chamber = "upper"
        elif "representative" in name.lower() or "house" in name.lower():
            chamber = "lower"
        elif "joint" in name.lower():
            chamber = "legislature"
        return chamber

    def scrape_bill_page(self, bill, html=None):
        # We need to scrape each bill page in order to grab associated votes.
        # It's still more efficient to get the rest of the data we're
        # interested in from the CSVs, though, because their site splits
        # other info (e.g. actions) across many pages
        # OPEN-1762: html is the page already fetched (the range path reads the title from it).
        url = self.bill_page_url(bill.identifier.replace(" ", ""))
        page = html if html is not None else self.get(url).text
        bill.add_source(url)
        page = lxml.html.fromstring(page)
        page.make_links_absolute(url)

        primary_sponsors_path = page.xpath(
            "//div[text()[contains(.,'Lead Sponsor:')]]/../div[2]/a"
        )
        for sponsor_path in primary_sponsors_path:
            primary_sponsors = sponsor_path.text_content().strip()
            if primary_sponsors == "":
                continue

            primary_sponsors_link = sponsor_path.attrib["href"]
            chamber = self.scrape_chamber(primary_sponsors_link, bill.identifier)

            bill.add_sponsorship(
                primary_sponsors,
                classification="primary",
                entity_type=self.get_entity_name(primary_sponsors_link),
                primary=True,
                chamber=chamber,
            )

        other_primary_sponsors_path = page.xpath(
            "//div[text()[contains(.,'Other Primary Sponsor:')]]/../div[2]/a"
        )
        for sponsor_path in other_primary_sponsors_path:
            other_primary_sponsors = sponsor_path.text_content().strip()
            other_primary_sponsors_link = sponsor_path.attrib["href"]
            chamber = self.scrape_chamber(other_primary_sponsors_link, bill.identifier)

            bill.add_sponsorship(
                other_primary_sponsors,
                classification="primary",
                entity_type=self.get_entity_name(other_primary_sponsors_link),
                primary=True,
                chamber=chamber,
            )

        cosponsor_path = page.xpath(
            "//div[text()[contains(.,'CoSponsors:')]]/../div[2]/a"
        )
        for sponsor_path in cosponsor_path:
            cosponsor = sponsor_path.text_content().strip()
            cosponsor_link = sponsor_path.attrib["href"]
            chamber = self.scrape_chamber(cosponsor_link, bill.identifier)

            bill.add_sponsorship(
                cosponsor,
                classification="cosponsor",
                entity_type=self.get_entity_name(cosponsor_link),
                primary=False,
                chamber=chamber,
            )

        amendment_path = page.xpath(
            "//h3[text()[contains(.,'Amendments')]]/../../.."
            "/div/div/div[contains(@class, 'row tableRow')"
            " and descendant::div[contains(span, 'Amendment Number:')]]"
        )
        for row in amendment_path:
            div = list(row)
            amendment_number = (
                div[1].text_content().replace("Amendment Number:", "").strip()
            )
            for a in div[4]:
                amendment_url = a.attrib["href"].strip()
            amendment_date = div[3].text_content().strip()
            date = TIMEZONE.localize(
                datetime.datetime.strptime(amendment_date, "%m/%d/%Y %I:%M:%S %p")
            )
            date = "{:%Y-%m-%d}".format(date)
            bill.add_version_link(
                note="Amendment " + amendment_number,
                url=amendment_url,
                classification="amendment",
                date=date,
                media_type="application/pdf",
            )

        acts_link_xpath = (
            "//a[contains(@aria-label, 'Act') and contains(@href, '/Acts/')"
            " and contains(@aria-label,'.PDF')]"
        )

        if page.xpath(acts_link_xpath):
            act_link = page.xpath(acts_link_xpath)[0]
            act_link_parent = "//div[a[contains(@aria-label, 'Act') and contains(@href, '/Acts/') and contains(@aria-label,'.PDF')]]/text()"
            # two text matches here, before the image (blank), and after
            act_num = page.xpath(act_link_parent)[1].strip()
            act_num = f"Act {act_num}"
            act_url = act_link.xpath("@href")[0]
            bill.add_version_link(
                act_num,
                act_url,
                media_type="application/pdf",
                classification="became-law",
            )
            bill.add_citation(
                f"AR Acts, {self.biennium} - {self.session_name}",
                act_num,
                citation_type="chapter",
                url=act_url,
            )

        FI_path = page.xpath(
            "//h3[text()[contains(.,'DFA Fiscal Impacts')"
            " or contains(.,'BLR Fiscal Impacts')"
            " or contains(.,'Other Fiscal Impacts')]]"
            "/../../../div/div[contains(@class, 'row tableRow')]"
        )
        for row in FI_path:
            div = list(row)
            FI_number = div[0].text_content().replace("FI Number:", "").strip()
            for a in div[3]:
                if isinstance(a, lxml.html.HtmlComment):
                    continue
                FI_url = a.attrib["href"].strip()

            FI_date = div[2].text_content().replace("Date Issued:", "").strip()
            date = TIMEZONE.localize(datetime.datetime.strptime(FI_date, "%m/%d/%Y"))
            date = "{:%Y-%m-%d}".format(date)
            bill.add_document_link(
                note=FI_number,
                url=FI_url,
                classification="fiscal-note",
                date=date,
                media_type="application/pdf",
            )

        study_path = page.xpath(
            "//h3[text()[contains(.,'Actuarial Cost Studies')]]"
            "/../../../div/following::div[contains(@class, 'row tableRow')"
            " and descendant::div[contains(span, 'Study Number')]]"
        )
        for row in study_path:
            div = list(row)
            study_number = div[0].text_content().replace("Study Number:", "").strip()
            for a in div[2]:
                study_url = a.attrib["href"].strip()
            study_date = div[1].text_content().replace("Date Issued:", "").strip()
            date = TIMEZONE.localize(
                datetime.datetime.strptime(study_date, "%m/%d/%Y %I:%M:%S %p")
            )
            date = "{:%Y-%m-%d}".format(date)
            bill.add_document_link(
                note=study_number,
                url=study_url,
                classification="fiscal-note",
                date=date,
                media_type="application/pdf",
            )

        for link in page.xpath(
            "//*[@id='tableDataWrapper']/div/div[4]/a[contains(@href, '/Bills/Votes?id=')]"
        ):
            date = link.xpath("normalize-space(string(../../div[2]))")
            date = TIMEZONE.localize(
                datetime.datetime.strptime(date, "%m/%d/%Y %I:%M:%S %p")
            )

            motion = link.xpath("string(../../div[3])")
            yield from self.scrape_vote(bill, date, motion, link.attrib["href"])

    def scrape_vote(self, bill, date, motion, url):
        page = self.get(url).text
        if "not yet official" in page or "No data found for the vote" in page:
            # Sometimes they link to vote pages before they go live
            pass

        else:
            page = lxml.html.fromstring(page)

            if "Senate" in url:
                actor = "upper"
            else:
                actor = "lower"

            votevals = ["yes", "no", "not voting", "other"]
            yes_count = int(
                page.xpath(
                    "substring-after(//*[@id='bodyContent']/div/div/div/b[contains(text(), 'Yeas')], ': ')"
                )
            )
            no_count = int(
                page.xpath(
                    "substring-after(//*[@id='bodyContent']/div/div/div/b[contains(text(), 'Nays')], ': ')"
                )
            )
            not_voting_count = int(
                page.xpath(
                    "substring-after(//*[@id='bodyContent']/div/div/div/b[contains(text(), 'Non Voting')], ': ')"
                )
            )
            other_count = int(
                page.xpath(
                    "substring-after(//*[@id='bodyContent']/div/div/div/b[contains(text(), 'Present')], ': ')"
                )
            )
            passed = yes_count > no_count + not_voting_count + other_count
            # OPEN-1632: passage is decided later from the bill history (label_votes); the old test
            # `"override" and "veto" in motion` was true for any motion containing "veto"
            m = motion.casefold()
            vote_type = ["veto-override"] if "override" in m and "veto" in m else []
            vote = VoteEvent(
                start_date=date,
                motion_text=motion,
                result="pass" if passed else "fail",
                classification=vote_type,
                chamber=actor,
                bill=bill,
            )
            try:
                excused_count = int(
                    page.xpath(
                        "substring-after(//*[@id='bodyContent']/div/div/div/b[contains(text(), 'Excused')], ': ')"
                    )
                )
                vote.set_count("excused", excused_count)
                votevals.append("excused")
            except (ValueError, IndexError):
                pass
            vote.set_count("yes", yes_count)
            vote.set_count("no", no_count)
            vote.set_count("not voting", not_voting_count)
            vote.set_count("other", other_count)
            vote.add_source(url)

            xpath = '//*[@id="bodyContent"]/div/div/div[(contains(@class, "voteList"))]'

            divs = page.xpath(xpath)

            for voteval, div in zip(votevals, divs):
                for a in div.xpath(".//a"):
                    name_path = a.attrib["href"].strip()
                    first_split = name_path.split("=")[1]
                    second_split = first_split.split("&")[0]
                    name = second_split.replace("+", " ")
                    if not name:
                        continue
                    else:
                        vote.vote(voteval, name)
            yield vote

    def scrape_chamber(self, url, bill_id=""):
        """The chamber named by a sponsor's member page (its h1 reads "Senator ..." or
        "Representative ..."). OPEN-1762: a member page that fails to load or has no h1 must not
        stop the scrape (the 2026S1 run died on one): the sponsor is kept with the empty chamber
        that get_chamber already gives an unknown title, and a warning names the bill and the link.
        The result, empty or not, is cached so the page is asked once per run."""
        if url in self.sponsors_chamber_cache:
            return self.sponsors_chamber_cache[url]

        chamber = ""
        try:
            page = lxml.html.fromstring(self.get(url).text)
            headings = page.xpath("//h1")
        except Exception as exc:  # an HTTP 4xx/5xx, or a body that is not a page at all
            self.warning(
                f"{bill_id}: member page {url} failed ({exc}): chamber left empty"
            )
        else:
            if headings:
                chamber = self.get_chamber(headings[0].text_content().strip())
            else:
                self.warning(
                    f"{bill_id}: member page {url} has no h1: chamber left empty"
                )
        self.sponsors_chamber_cache[url] = chamber

        return chamber

    # the data is utf-16, with null bytes for empty cells.
    def decode_ar_utf16(self, data) -> str:
        data = data.decode("utf-16", errors="ignore")
        data = data.replace("\x00", "")

        return data

    def get_utf_16_ftp_content(self, filename):
        path = urllib.parse.quote_plus(f"/SessionInformation/{filename}")
        url = f"https://arkleg.state.ar.us/Home/FTPDocument?path={path}"
        return self.decode_ar_utf16(self.get(url).content)
