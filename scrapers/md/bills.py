import re
import datetime
import pytz

import lxml.html
from openstates.scrape import Scraper, Bill, VoteEvent
from openstates.utils import convert_pdf

from .votes import (
    amendment_motion,
    final_vote_only,
    rollcall_number_extras,
    vote_classification,
)

# http://mgaleg.maryland.gov/mgawebsite/Legislation/Details/hb0060?ys=2019RS&search=True
# # passed all

# search for tax
# http://mgaleg.maryland.gov/mgawebsite/Search/FullText?category=legislation-documents-legislation-bills-and-resolutions&dropXSL=no&isadvanced=&rpp=500&pr=mgasearch&query=tax&order=r&af1like=2019rs&notq=#full-text-search-results-complete

classifiers = {
    r"Committee Amendment .+? Adopted": "amendment-passage",
    r"Favorable": "committee-passage-favorable",
    r"First Reading": "referral-committee",
    r"Floor (Committee )?Amendment\s?\(.+?\)$": "amendment-introduction",
    r"Floor Amendment .+? Rejected": "amendment-failure",
    r"Floor (Committee )?Amendment.+?Adopted": "amendment-passage",
    r"Floor Amendment.+? Withdrawn": "amendment-withdrawal",
    r"Pre\-filed": "introduction",
    r"Withdrawn": "withdrawal",
    r"Re\-(referred|assigned)": "referral-committee",
    r"Recommit to Committee": "referral-committee",
    r"Referred": "referral-committee",
    r"Third Reading Passed": "passage",
    r"Third Reading Failed": "failure",
    r"Unfavorable": "committee-passage-unfavorable",
    r"Vetoed": "executive-veto",
    r"Gubernatorial Veto Override": "veto-override-passage",
    r"Veto overridden": "veto-override-passage",
    r"Overridden": "veto-override-passage",
    r"Approved by the Governor": "executive-signature",
    r"Enacted under Article II": "became-law",
    r"Became law": "became-law",
}

vote_classifiers = {r"third": "passage", r"fla|amend|amd": "amendment"}


def _classify_action(action):
    if not action:
        return None

    ctty = None

    for regex, type in classifiers.items():
        if re.match(regex, action):
            if "referral-committee" in type:
                ctty = re.sub(regex, "", action).strip()
            return (type, ctty)
    return (None, ctty)


def _action_column(page):
    """1-based column of the history table's "Action" header, or None when it cannot be read.

    OPEN-1654 (upstream openstates-scrapers #6144): the site moved the action text from the 4th column to the
    3rd. Reading the column the header names handles both layouts."""
    for i, th in enumerate(
        page.xpath('//table[@id="detailsHistory"]/thead/tr/th'), start=1
    ):
        if th.text_content().strip().lower() == "action":
            return i
    return None


def _action_cell(row, column):
    """The cell holding the action text (or the bill-text link) of one history row.

    With no readable header: the 4th cell as before, or the 3rd when the 4th is absent or blank."""
    if column is not None:
        cells = row.xpath(f"td[{column}]")
        return cells[0] if cells else None
    for n in (4, 3):
        cells = row.xpath(f"td[{n}]")
        if cells and cells[0].text_content().strip():
            return cells[0]
    return None


# OPEN-814: the Department of Legislative Services' analyses of a bill that its history table also lists as
# "Text - <name>". The bill page lists the Racial Equity Impact Note under "Analysis" beside the Fiscal and
# Policy Note (Pubs/BudgetFiscal/<session>-<bill>-REIN.pdf); it is an analysis of the bill, not a text of it,
# so it is a document, not a version.
ANALYSES = {"Racial Equity Impact Note"}

# OPEN-813: a bill's printed texts are listed in its history table as "Text - <reader> - <bill title>"
# ("Text - First - Motor Vehicles - Police Stops - ..."). The name was the reader plus the whole title, which
# no version rule reads ("First - ..." and "Third - ..." had no stage), and words in a title ("Governor",
# "Veto", "Chapter") gave others a wrong one. Each text is now named by its reader alone, as the General
# Assembly defines them (Legislative Lingo, mgaleg.maryland.gov/pubs-current/current-legislative-lingo.pdf,
# read 2026-11-24):
#   First Reader: "A bill as printed for the first time with its assigned bill number" (<bill>f.pdf).
#   Third Reader: "A bill that is printed after second reading in the chamber of origin, including adopted
#   amendments" (<bill>t.pdf), the text the chamber of origin votes on at third reading. The bill is not
#   reprinted for second reading, and the second chamber's amendments make the Enrolled bill instead.
#   Enrolled: "A bill is an enrolled bill if it was amended in the opposite chamber" (<bill>e.pdf).
#   Chapter: the law as signed, numbered by the Secretary of State (Chapters_noln/CH_<n>_<bill>.pdf), or an
#   adopted joint resolution's resolution number (Chapters_noln/JR_<n>_<bill>.pdf).
READER_NAMES = {
    "First": "Introduced (First Reader)",
    "Third": "Engrossed (Third Reader)",
    "Enrolled": "Enrolled",
}
CHAPTER_FILE = re.compile(r"/Chapters_noln/(CH|JR)_(\d+)_", re.IGNORECASE)


def version_name(link_text, url):
    """The version name of a "Text - <reader> - <bill title>" link in a bill's history table.

    "Introduced (First Reader)", "Engrossed (Third Reader)", "Enrolled", "Chapter <n>" or, for a joint
    resolution, "Chapter (Joint Resolution <n>)"; any other reader keeps its own name, without the title.
    """
    parts = [part.strip() for part in link_text.split(" - ")]
    reader = parts[1] if len(parts) > 1 else parts[0]
    if reader == "Chapter":
        number = CHAPTER_FILE.search(url or "")
        if number is None:
            return "Chapter"
        if number[1].upper() == "JR":
            return f"Chapter (Joint Resolution {number[2]})"
        return f"Chapter {number[2]}"
    return READER_NAMES.get(reader, reader)


class MDBillScraper(Scraper):
    _TZ = pytz.timezone("US/Eastern")
    BASE_URL = "http://mgaleg.maryland.gov/mgawebsite/"
    CHAMBERS = {"upper": "senate", "lower": "house"}

    SESSION_IDS = {"2020": "2020rs"}

    def parse_bill_votes(self, doc, bill):
        elems = doc.xpath("//a")

        # MD has a habit of listing votes twice
        seen_votes = set()
        votes = []

        for elem in elems:
            href = elem.get("href")
            if (
                href
                and "votes" in href
                and href.endswith("htm")
                and href not in seen_votes
            ):
                seen_votes.add(href)
                vote = self.parse_vote_page(href, bill)
                vote.add_source(href)
                votes.append(vote)
        yield from final_vote_only(votes)

    def parse_bill_votes_new(self, doc, bill):
        elems = doc.xpath("//table[@class='billdocs']//a")
        # MD has a habit of listing votes twice
        seen_votes = set()
        votes = []

        for elem in elems:
            href = elem.get("href")
            if (
                href
                and "votes" in href
                and href.endswith("pdf")
                and ("Senate" in href or "House" in href)
                and href not in seen_votes
            ):
                seen_votes.add(href)
                vote = self.parse_vote_pdf(href, bill)
                vote.add_source(href)
                votes.append(vote)
        yield from final_vote_only(votes)

    def parse_vote_pdf(self, vote_url, bill):

        filename, response = self.urlretrieve(vote_url)

        text = convert_pdf(filename, type="text").decode()
        lines = text.splitlines()

        if "Senate" in vote_url:
            chamber = "upper"
        else:
            chamber = "lower"

        date_string = lines[0].split("Calendar Date:")[1].strip()
        date = datetime.datetime.strptime(date_string, "%b %d, %Y %I:%M (%p)")

        page_index = None
        for index, line in enumerate(lines):
            if "Yeas" in line and "Nays" in line:
                page_index = index
                break

        vote_counts = 5 * [0]
        vote_types = ["yes", "no", "not voting", "excused", "absent"]

        if page_index:

            counts = re.split(r"\s{2,}", lines[page_index].strip())

            for index, count in enumerate(counts):
                number, string = count.split(" ", 1)
                number = int(number)
                vote_counts[index] = number
        else:
            raise ValueError("Vote Counts Not found at %s" % vote_url)

        passed = vote_counts[0] > vote_counts[1]

        # Consent calendar votes address multiple bills in one VoteEvent
        # eg, http://mgaleg.maryland.gov/2018RS/votes/Senate/0478.pdf
        is_consent_calendar = any(
            ["Consent Calendar" in line for line in lines[:page_index]]
        )
        consent_calendar_bills = None
        motion = ""
        if is_consent_calendar:
            motion = re.split(r"\s{2,}", lines[page_index - 4].strip())[0]
            consent_calendar_bills = re.split(r"\s{2,}", lines[page_index - 1].strip())
            assert (
                consent_calendar_bills
            ), "Could not find bills for consent calendar vote"

        motion_keywords = [
            "favorable",
            "reading",
            "amendment",
            "motion",
            "introduced",
            "bill pass",
            "committee",
        ]
        motion_lines = [
            3,
            2,
            4,
            5,
        ]  # Relative LineNumbers to be checked for existence of motion

        for i in motion_lines:
            if any(
                motion_keyword in motion.lower() for motion_keyword in motion_keywords
            ):
                break
            motion = re.split(r"\s{2,}", lines[page_index - i].strip())[0]
        else:
            if not any(
                motion_keyword in motion.lower() for motion_keyword in motion_keywords
            ):
                # This condition covers for the bad formatting in SB 1260
                motion = lines[page_index - 3]
            if not any(
                motion_keyword in motion.lower() for motion_keyword in motion_keywords
            ):
                # Check this one for SB 747
                motion = "No motion given"
                self.warning("No motion given")

        # OPEN-954: a floor amendment's name printed above the third reading question
        above = [line.strip() for line in lines[:page_index] if line.strip()][-2:]
        if len(above) == 2 and above[1].startswith(motion.strip()):
            motion = amendment_motion(above[0], motion)

        vote = VoteEvent(
            bill=bill,
            chamber=chamber,
            start_date=date.strftime("%Y-%m-%d"),
            motion_text=motion,
            classification=vote_classification(motion),
            result="pass" if passed else "fail",
        )
        vote.extras.update(rollcall_number_extras(chamber, vote_url))

        # Include bill ID to avoid duplication for consent calendars
        vote.dedupe_key = "{}#{}".format(vote_url, bill.identifier)

        for index, vote_type in enumerate(vote_types):
            vote.set_count(vote_type, vote_counts[index])
        page_index = page_index + 2

        # Keywords for identifying where names are located in the pdf
        show_stoppers = [
            "Voting Nay",
            "Not Voting",
            "COPY",
            "Excused",
            "indicates vote change",
            "Indicates Vote Change",
        ]
        vote_index = 0

        # For matching number of names extracted with vote counts(extracted independently)
        vote_name_counts = 5 * [0]

        while page_index < len(lines):

            current_line = lines[page_index].strip()

            if not current_line or "Voting Yea" in current_line:
                page_index += 1
                continue

            if any(show_stopper in current_line for show_stopper in show_stoppers):
                page_index += 1
                vote_index = vote_index + 1
                continue

            names = re.split(r"\s{2,}", current_line)

            vote_name_counts[vote_index] += len(names)

            for name in names:
                vote.vote(vote_types[vote_index], name)
            page_index += 1

        if vote_counts != vote_name_counts:
            raise ValueError("Votes Count and Number of Names don't match")

        return vote

    def parse_vote_page(self, vote_url, bill):
        vote_html = self.get(vote_url).text
        doc = lxml.html.fromstring(vote_html)
        # chamber
        if "senate" in vote_url:
            chamber = "upper"
        else:
            chamber = "lower"

        # date in the following format: Mar 23, 2009
        date = doc.xpath('//td[starts-with(text(), "Legislative")]')[0].text
        date = date.replace("\xa0", " ")
        date = datetime.datetime.strptime(date[18:], "%b %d, %Y")

        # motion
        motion = "".join(x.text_content() for x in doc.xpath('//td[@colspan="23"]'))
        if motion == "":
            motion = "No motion given"  # XXX: Double check this. See SJ 3.
        motion = motion.replace("\xa0", " ")

        # totals
        tot_class = doc.xpath('//td[contains(text(), "Yeas")]')[0].get("class")
        totals = doc.xpath('//td[@class="%s"]/text()' % tot_class)[1:]
        yes_count = int(totals[0].split()[-1])
        no_count = int(totals[1].split()[-1])
        other_count = int(totals[2].split()[-1])
        other_count += int(totals[3].split()[-1])
        other_count += int(totals[4].split()[-1])
        passed = yes_count > no_count

        vote = VoteEvent(
            bill=bill,
            chamber=chamber,
            start_date=date.strftime("%Y-%m-%d"),
            motion_text=motion,
            classification=vote_classification(motion),
            result="pass" if passed else "fail",
        )
        vote.dedupe_key = vote_url  # contains sequence number
        vote.set_count("yes", yes_count)
        vote.set_count("no", no_count)
        vote.set_count("other", other_count)

        # go through, find Voting Yea/Voting Nay/etc. and next tds are voters
        func = None
        for td in doc.xpath("//td/text()"):
            td = td.replace("\xa0", " ")
            if td.startswith("Voting Yea"):
                func = vote.yes
            elif td.startswith("Voting Nay"):
                func = vote.no
            elif td.startswith("Not Voting"):
                func = vote.other
            elif td.startswith("Excused"):
                func = vote.other
            elif func:
                td = td.rstrip("*")
                func(td)

        return vote

    def scrape_bill_actions(self, bill, page):
        chamber_map = {"Senate": "upper", "House": "lower", "Post Passage": "executive"}
        column = _action_column(page)
        for row in page.xpath('//table[@id="detailsHistory"]/tbody/tr'):
            cell = _action_cell(row, column)
            if cell is None:
                continue
            # actions have something in the first column
            potential_chamber = row.xpath("td[1]/text()")
            if len(potential_chamber) > 0 and potential_chamber[0].strip():
                action_text = cell.text_content().strip()
                # a row with no action description cannot be stored (upstream #6144); skip it before its
                # chamber and date are read, so a blank row with an odd date cannot stop the bill
                if not action_text:
                    continue
                chamber = chamber_map[potential_chamber[0].strip()]
                action_date = row.xpath("td[2]/text()")[0].strip()
                # self._TZ.localize(
                action_date = datetime.datetime.strptime(action_date, "%m/%d/%Y")
                atype, committee = _classify_action(action_text)
                related = (
                    [{"type": "committee", "name": committee}]
                    if committee is not None
                    else []
                )
                bill.add_action(
                    action_text,
                    action_date.strftime("%Y-%m-%d"),
                    chamber=chamber,
                    classification=atype,
                    related_entities=related,
                )
            elif cell.xpath("a"):
                link = cell.xpath("a")[0]
                link_text = link.text_content().strip()
                if link_text.startswith("Text"):
                    name = version_name(link_text, link.get("href"))
                    add_link = (
                        bill.add_document_link
                        if name in ANALYSES
                        else bill.add_version_link
                    )
                    add_link(
                        name,
                        link.get("href"),
                        media_type="application/pdf",
                        on_duplicate="ignore",
                    )

        # OPEN-1014: the site lists a hearing notice dated before the first reading it follows (69 of 2,677
        # stored bills step backwards), so the bill's actions are stored oldest first; the sort is stable, so a
        # day keeps the page's order (Iowa OPEN-894, Maine OPEN-839, Hawaii OPEN-823, Wyoming OPEN-780)
        bill.actions.sort(key=lambda a: str(a["date"]))

    def scrape_bill_subjects(self, bill, page):
        # TODO: this xpath gets both 'subjects' and 'file codes'
        # they both link to subjects on the site and seem to fit the definition of subject
        for row in page.xpath(
            '//a[contains(@href, "/Legislation/SubjectIndex/annotac")]/text()'
        ):
            bill.add_subject(row[0])

    def scrape_bill_sponsors(self, bill, page):
        sponsors_title = "".join(
            page.xpath(
                '//dt[contains(text(), "Sponsored by")]/following-sibling::dd[1]/text()'
            )
        )
        if "Delegate" in sponsors_title:
            chamber = "lower"
        elif "Senator" in sponsors_title:
            chamber = "upper"
        else:
            chamber = None

        sponsors = page.xpath(
            '//dt[contains(text(), "Sponsored by")]/following-sibling::dd[1]/a'
        )
        sponsor_type = "primary"

        for sponsor in sponsors:
            sponsor = sponsor.text.strip()
            entity_type = "organization" if "Committee" in sponsor else "person"
            if not sponsor:
                continue
            if sponsor == "Departmental":
                # there seems to be meta information about the requestor, but that
                # doesn't really fit our definition of sponsor.  once we get to this
                # sponsor the list is done
                # (e.g. http://mgaleg.maryland.gov/mgawebsite/Legislation/Details/sb0125?ys=2021RS)
                break
            if chamber:
                bill.add_sponsorship(
                    sponsor,
                    sponsor_type,
                    primary=sponsor_type == "primary",
                    entity_type=entity_type,
                    chamber=chamber,
                )
            else:
                bill.add_sponsorship(
                    sponsor,
                    sponsor_type,
                    primary=sponsor_type == "primary",
                    entity_type=entity_type,
                )

    def scrape_bill(self, chamber, session, url):
        html = self.get(url).content
        page = lxml.html.fromstring(html)
        page.make_links_absolute(self.BASE_URL)

        if page.xpath('//h2[@style="font-size:1.3rem;"]/a[1]/text()'):
            bill_id = page.xpath('//h2[@style="font-size:1.3rem;"]/a[1]/text()')[
                0
            ].strip()
        elif page.xpath('//h2[@style="font-size:1.3rem;"]/text()'):
            bill_id = page.xpath('//h2[@style="font-size:1.3rem;"]/text()')[0].strip()
        else:
            self.warning("No bill id for {}".format(url))
            return
        title = page.xpath(
            '//dt[contains(text(), "Title")]/following-sibling::dd[1]/text()'
        )[0].strip()

        if "OIS Test" in title:
            self.warning(f"Ignoring test bill {bill_id} - {title}")
            return

        if "B" in bill_id:
            _type = ["bill"]
        elif "J" in bill_id:
            _type = ["joint resolution"]
        elif "HS" in bill_id or "SS" in bill_id:
            _type = ["resolution"]
        else:
            raise ValueError("unknown bill type " + bill_id)

        bill = Bill(
            bill_id,
            legislative_session=session,
            chamber=chamber,
            title=title,
            classification=_type,
        )
        bill.add_source(url)

        self.scrape_bill_subjects(bill, page)
        self.scrape_bill_sponsors(bill, page)
        self.scrape_bill_actions(bill, page)

        # fiscal note (the first analysis), and the analyses in ANALYSES (OPEN-814)
        analyses = page.xpath(
            '//dt[contains(text(), "Analysis")]/following-sibling::dd[1]/a'
        )
        for index, analysis in enumerate(analyses):
            if index and analysis.text_content().strip() not in ANALYSES:
                continue
            bill.add_document_link(
                analysis.text_content(),
                analysis.get("href"),
                media_type="application/pdf",
                on_duplicate="ignore",
            )

        # effective date, where available
        if page.xpath('//div[contains(text(), "Effective Date(s)")]'):
            eff_date = page.xpath(
                '//div[contains(text(), "Effective Date(s)")]/text()'
            )[0].strip()
            eff_date = eff_date.replace("Effective Date(s):", "").strip()
            # this can contain multiple dates, eg "July 1, 2020, July 1, 2022"
            bill.extras["date_effective"] = eff_date

        # companion bills
        companion_link = page.xpath("//div[contains(.,'Cross-filed')]/a")
        if companion_link:
            # get the bill from the text of the link
            bill.add_related_bill(
                companion_link[0].xpath("text()")[0],
                legislative_session=session,
                relation_type="companion",
            )

        # previous session version of the bill
        prev_div = page.xpath("//div[contains(text(),'Introduced in a prior session')]")
        if prev_div:
            # Get the session from the text following "Session:"
            prev_div = prev_div[0]
            prev_div_text = prev_div.xpath("text()")[1]
            prev_session = re.search(r"Session\:\s(.*)", prev_div_text).group(1)
            # Get the bill from the text of the link
            prev_bill = prev_div.xpath("a/text()")[0]
            bill.add_related_bill(
                prev_bill,
                legislative_session=prev_session,
                relation_type="prior-session",
            )

        # yield from self.parse_bill_votes_new(doc, bill)
        yield bill

    def remove_leading_dash(self, string):
        string = string[3:] if string.startswith(" - ") else string
        return string.strip()

    def scrape(self, chamber=None, session=None):
        chambers = [chamber] if chamber is not None else ["upper", "lower"]
        for chamber in chambers:
            yield from self.scrape_chamber(chamber, session)

    def scrape_chamber(self, chamber, session):
        session_slug = session if "s" in session else session + "RS"

        list_url = (
            "http://mgaleg.maryland.gov/mgawebsite/Legislation/Index/{}?ys={}".format(
                self.CHAMBERS[chamber], session_slug
            )
        )

        list_html = self.get(list_url).content
        page = lxml.html.fromstring(list_html)
        page.make_links_absolute(self.BASE_URL)

        # despite only showing one page to the browser,
        # all the bills are conveniently in the markup
        for row in page.xpath('//table[@id="billIndex"]/tbody/tr'):
            url = row.xpath("td[1]/a[1]/@href")[0]
            yield from self.scrape_bill(chamber, session, url)
