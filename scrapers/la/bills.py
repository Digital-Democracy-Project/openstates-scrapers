import datetime as dt
import lxml.html
import tempfile
import os
import re
from collections import defaultdict
from openstates.scrape import Scraper, Bill, VoteEvent
from openstates.utils import convert_pdf
from openstates.exceptions import EmptyScrape
from classify_motion import classify_motion
from utils import LXMLMixin

# from . import actions
from .actions import Categorizer
from .voter_names import add_voter


# OPEN-795 (PLAN-companion-lineage §5.3.1, Ramon 2026-11-23 "Store all three"): a committee substitute's two history lines.
# The original says where it went ("Becomes HB 1257.", "Title of substitute read and adopted; becomes Senate Bill No. 426.");
# the substitute names the bill it replaces ("... substitute for HB No. 123 reported by ...", "Substitute for Senate Bill
# No. 168."). "Becomes Act No. 5" is a law number, not a bill. A substitute replaces its bill: never a companion (D2).
_SUBSTITUTE_TYPES = {
    ("house", "bill"): "HB",
    ("senate", "bill"): "SB",
    ("house", "resolution"): "HR",
    ("senate", "resolution"): "SR",
    ("house", "concurrent resolution"): "HCR",
    ("senate", "concurrent resolution"): "SCR",
    ("house", "joint resolution"): "HJR",
    ("senate", "joint resolution"): "SJR",
}
_SUBSTITUTE_BILL = (
    r"(?:(HB|SB|HR|SR|HCR|SCR|HJR|SJR)\s*(?:No\.\s*)?(\d+)"
    r"|(House|Senate)\s+(Bill|Resolution|Concurrent Resolution|Joint Resolution)\s+No\.\s*(\d+))\b"
)
_SUBSTITUTIONS = (
    (re.compile(r"\bbecomes\s+" + _SUBSTITUTE_BILL, re.I), "replaced-by", "Becomes"),
    (
        re.compile(r"\bsubstitute\s+for\s+" + _SUBSTITUTE_BILL, re.I),
        "replaces",
        "substitute for",
    ),
)


def substitution_links(text):
    """[(bill identifier, relation_type, label)] named in one history line: the bill this one became (`replaced-by`,
    "Becomes") or the bill it is a substitute for (`replaces`, "substitute for")."""
    links = []
    for pattern, relation_type, label in _SUBSTITUTIONS:
        for m in pattern.finditer(text):
            if m.group(1):
                identifier = "{} {}".format(m.group(1).upper(), m.group(2))
            else:
                identifier = "{} {}".format(
                    _SUBSTITUTE_TYPES[(m.group(3).lower(), m.group(4).lower())],
                    m.group(5),
                )
            links.append((identifier, relation_type, label))
    return links


# OPEN-1120: Senate simple resolutions (SR) pass by a majority of those voting (Senate Rule 12.10(C)); bills and
# concurrent resolutions need a majority of the members elected (see scrape_vote). The scraper's identifier is the page's own spelling with no space ("SR93"); the space is the importer's later spelling ("SR 93"), so both match.
SIMPLE_RESOLUTION_RE = r"^SR\s*\d"


# OPEN-1120: the House clerk's history line for a simple House resolution's roll call states the outcome
# ("Read by title, roll called, yeas 52, nays 22. The resolution was adopted."). No rule text says how an HR is
# adopted, so its result is that stated outcome, not a computed rule.
HOUSE_RESOLUTION_RE = r"^HR\s*\d"
STATED_OUTCOME_RE = r"roll called[^.]*\.\s*The resolution was (adopted|rejected)\b"

# OPEN-1508: the Senate clerk's history line for a bill's passage vote ("Rules suspended.  Read by title, passed by
# a vote of 31 yeas and 0 nays, and sent to the House."). A Senate roll call whose title is only "SB 243 BY
# KLEINPETER (#67)" says nothing about what it decided, so it is passage only when this line, on the same chamber
# and day, states the same yeas and nays (config/motion_classification.yaml, la bill_action).
STATED_PASSAGE_RE = r"passed by a vote of (\d+) yeas and (\d+) nays"
# OPEN-1508, the House's wording of the same passage vote ("Read third time by title, amended, roll called on final
# passage, yeas 100, nays 1. The bill, having received two-thirds vote ..., was finally passed ..."): a House roll
# call titled only "HB 782 BY BRASS (#340)" is that bill's passage vote when such a line states the same tally.
# Whether it passed or failed is OPEN-1510's (STATED_VERDICT_RE); here the line only says which vote is the final one.
STATED_HOUSE_PASSAGE_RE = r"roll called on final passage, yeas (\d+), nays (\d+)"

# OPEN-1510: the House clerk's history line for a bill's passage roll call states the legislature's own verdict
# ("... roll called on final passage, yeas 68, nays 29. The bill, not having received two-thirds vote of the elected
# members, failed to pass."). The roll call PDF carries no verdict, so the stored result follows this line when
# the same chamber and day state the same yeas and nays; with no such line the computed rule in scrape_vote stays.
STATED_VERDICT_RE = r"roll called on final passage, yeas (\d+), nays (\d+)\.[^.]*?\b(failed to pass|finally passed)\b"


class LABillScraper(Scraper, LXMLMixin):
    categorizer = Categorizer()

    _chambers = {"S": "upper", "H": "lower", "J": "legislature"}

    _bill_types = {
        "B": "bill",
        "R": "resolution",
        "CR": "concurrent resolution",
        "SR": "study request",
        "CSR": "concurrent study request",
    }

    _session_ids = {
        "2017 1st Extraordinary Session": "171ES",
        "2017 2nd Extraordinary Session": "172ES",
        "2017": "17RS",
        "2018 1st Extraordinary Session": "181ES",
        "2018": "18RS",
        "2018 2nd Extraordinary Session": "182ES",
        "2018 3rd Extraordinary Session": "183ES",
        "2019": "19RS",
        "2020": "20RS",
        "2020s1": "201ES",
        "2020s2": "202ES",
        "2021": "21RS",
        "2022": "22RS",
        "2022s1": "221ES",
        "2022s2": "222ES",
        "2023": "23RS",
        "2023s1": "231ES",
        "2024": "24RS",
        "2024s1": "241ES",
        "2024s2": "242ES",
        "2024s3": "243ES",  # this is a guess, actual session bills list page not up yet
        "2025": "25RS",
        "2026": "26RS",
    }

    _start_year = ""
    unreadable_vote_pdfs = 0  # OPEN-1819: vote PDFs skipped in this run

    def pdf_to_lxml(self, filename, type="html"):
        text = convert_pdf(filename, type)
        return lxml.html.fromstring(text)

    def _get_bill_abbreviations(self, session_id):
        page = self.lxmlize(
            "https://www.legis.la.gov/legis/BillSearch.aspx?"
            "sid={}".format(session_id)
        )

        if page.xpath("//span[contains(@id,'PageContent_labelNoBills')]"):
            raise EmptyScrape
            return

        select_options = page.xpath('//select[contains(@id, "InstTypes")]/option')

        bill_abbreviations = {"upper": [], "lower": []}

        for option in select_options:
            type_text = option.text
            if type_text.startswith("S"):
                bill_abbreviations["upper"].append(type_text)
            elif type_text.startswith("H"):
                bill_abbreviations["lower"].append(type_text)

        return bill_abbreviations

    def do_post_back(self, page, event_target, event_argument):
        form = page.xpath("//form[@id='aspnetForm']")[0]
        block = {
            name: value
            for name, value in [(obj.name, obj.value) for obj in form.xpath(".//input")]
        }
        block["__EVENTTARGET"] = event_target
        block["__EVENTARGUMENT"] = event_argument
        if form.method == "GET":
            ret = lxml.html.fromstring(self.get(form.action, data=block).text)
        elif form.method == "POST":
            ret = lxml.html.fromstring(self.post(form.action, data=block).text)
        else:
            raise AssertionError(
                "Unrecognized request type found: {}".format(form.method)
            )

        ret.make_links_absolute(form.action)
        return ret

    def bill_pages(self, url):
        response = self.get(url, allow_redirects=False)
        page = lxml.html.fromstring(response.text)
        page.make_links_absolute(url)
        yield page

        while True:
            hrefs = page.xpath("//a[text()=' > ']")
            if hrefs == [] or "disabled" in hrefs[0].attrib:
                return

            href = hrefs[0].attrib["href"]
            tokens = re.match(r".*\(\'(?P<token>.*)\',\'.*", href).groupdict()

            page = self.do_post_back(page, tokens["token"], "")
            if page is not None:
                yield page

    def scrape_bare_page(self, url):
        try:
            page = self.lxmlize(url)
            return page.xpath("//a")
        except lxml.etree.ParserError:
            return []

    def scrape(self, chamber=None, session=None, start=None):
        # OPEN-500: the runners append start=<watermark> on every run after the first. LA has
        # no cheaper change signal, so accept it and ignore it: every run is a full walk (as MA
        # does, OPEN-128).
        if start:
            self.info("LA OPEN-500: ignoring start=%s and doing a full walk", start)

        session_id = None
        # LA doesn't provide the year in action dates,
        # so assume it's the year of the active session
        for i in self.jurisdiction.legislative_sessions:
            if i["identifier"] == session:
                self.start_year = i["start_date"][0:4]
                if "extras" in i and "session_id" in i["extras"]:
                    session_id = i["extras"]["session_id"]

        chambers = [chamber] if chamber else ["upper", "lower"]

        if not session_id:
            session_id = self._session_ids[session]
        # Scan bill abbreviation list if necessary.
        self._bill_abbreviations = self._get_bill_abbreviations(session_id)

        # If you want to test scrape a specific bill.
        # yield from self.scrape_bill_page(
        #     "lower", session, "https://www.legis.la.gov/Legis/BillInfo.aspx?i=250628", "HB"
        # )

        self.unreadable_vote_pdfs = 0
        # there are duplicates we need to skip
        seen_bill_urls = set()
        for chamber in chambers:
            for bill_abbreviation in self._bill_abbreviations[chamber]:
                bill_list_url = "https://www.legis.la.gov/Legis/BillSearchListQ.aspx?s={}&r={}1*".format(
                    session_id, bill_abbreviation
                )
                bills_found = False
                for bill_page in self.bill_pages(bill_list_url):
                    for bill in bill_page.xpath(
                        "//a[contains(@href, 'BillInfo.aspx') and text()='more...']"
                    ):
                        bill_url = bill.attrib["href"]
                        if bill_url in seen_bill_urls:
                            continue
                        seen_bill_urls.add(bill_url)
                        bills_found = True
                        yield from self.scrape_bill_page(
                            chamber, session, bill_url, bill_abbreviation
                        )
                if not bills_found:
                    # If a session only has one legislative item of a given type
                    # (eg, some special sessions only have one `HB`), the bill list
                    # will redirect to its single bill's page
                    yield from self.scrape_bill_page(
                        chamber, session, bill_list_url, bill_abbreviation
                    )
        self.info("LA: %d vote PDFs skipped as unreadable", self.unreadable_vote_pdfs)

    def get_one_xpath(self, page, xpath):
        ret = page.xpath(xpath)
        if len(ret) != 1:
            raise Exception
        return ret[0]

    def stated_outcomes(self, page):
        """{date: "adopted" | "rejected"} from the bill page's history: the days with exactly one roll-call line that
        states the resolution's outcome (OPEN-1120)."""
        found = defaultdict(set)
        for action in page.xpath("//table[.//th[contains(text(),'Journal')]]//tr")[1:]:
            cells = [x.text for x in action.xpath(".//td")]
            if len(cells) < 4 or not cells[0] or not cells[3]:
                continue
            said = re.search(STATED_OUTCOME_RE, cells[3])
            if said:
                day = dt.datetime.strptime(
                    "{}/{}".format(cells[0], self.start_year), "%m/%d/%Y"
                )
                found[day.strftime("%Y-%m-%d")].add(said.group(1))
        return {day: o.pop() for day, o in found.items() if len(o) == 1}

    def stated_passage_votes(self, page):
        """{(chamber, date): {(yeas, nays): stated text}} from the bill page's history: the passage votes the
        clerk's lines state (OPEN-1508)."""
        found = defaultdict(dict)
        for action in page.xpath("//table[.//th[contains(text(),'Journal')]]//tr")[1:]:
            cells = [x.text for x in action.xpath(".//td")]
            if len(cells) < 4 or not cells[0] or not cells[1] or not cells[3]:
                continue
            said = re.search(STATED_PASSAGE_RE, cells[3]) or re.search(
                STATED_HOUSE_PASSAGE_RE, cells[3]
            )
            chamber = self._chambers.get(cells[1])
            if said and chamber:
                day = dt.datetime.strptime(
                    "{}/{}".format(cells[0], self.start_year), "%m/%d/%Y"
                )
                found[(chamber, day.strftime("%Y-%m-%d"))][
                    (int(said.group(1)), int(said.group(2)))
                ] = said.group(0)
        return dict(found)

    def stated_verdicts(self, page):
        """{(chamber, date): {(yeas, nays): "pass" | "fail"}} from the bill page's history: the verdicts the
        clerk's lines state for a passage roll call (OPEN-1510)."""
        found = defaultdict(dict)
        for action in page.xpath("//table[.//th[contains(text(),'Journal')]]//tr")[1:]:
            cells = [x.text for x in action.xpath(".//td")]
            if len(cells) < 4 or not cells[0] or not cells[1] or not cells[3]:
                continue
            said = re.search(STATED_VERDICT_RE, cells[3], re.I)
            chamber = self._chambers.get(cells[1])
            if said and chamber:
                day = dt.datetime.strptime(
                    "{}/{}".format(cells[0], self.start_year), "%m/%d/%Y"
                )
                verdict = (
                    "fail" if said.group(3).lower() == "failed to pass" else "pass"
                )
                key = (int(said.group(1)), int(said.group(2)))
                day_key = (chamber, day.strftime("%Y-%m-%d"))
                # two lines with the same tally and different verdicts say nothing sure: no verdict (old rule)
                if found[day_key].get(key, verdict) != verdict:
                    verdict = None
                found[day_key][key] = verdict
        return {k: {t: v for t, v in d.items() if v} for k, d in found.items()}

    def scrape_votes(
        self, bill, url, outcomes=None, stated_passage=None, verdicts=None
    ):
        text = self.get(url).text
        page = lxml.html.fromstring(text)
        page.make_links_absolute(url)

        for a in page.xpath("//a[contains(@href, 'ViewDocument.aspx')]"):
            yield from self.scrape_vote(
                bill, a.text, a.attrib["href"], outcomes, stated_passage, verdicts
            )

    def scrape_vote(
        self, bill, name, url, outcomes=None, stated_passage=None, verdicts=None
    ):
        match = re.match("^(Senate|House) Vote on [^,]*,(.*)$", name)

        if not match:
            return

        chamber = {"Senate": "upper", "House": "lower"}[match.group(1)]
        motion = match.group(2).strip()

        # OPEN-480: rules live in config/motion_classification.yaml (la block);
        # the two classifications this scraper always set stay as they were.
        type = classify_motion("la", motion)
        if not type:
            if motion.startswith("AMENDMENT"):
                type = "amendment"
            elif "ON 3RD READING" in motion:
                type = "reading-3"

        fd, temp_path = tempfile.mkstemp()
        self.urlretrieve(url, temp_path)

        try:
            html = self.pdf_to_lxml(temp_path)
        except lxml.etree.ParserError:
            # OPEN-1819: an unreadable or truncated PDF converts to empty text and
            # lxml raises "Document is empty"; skip this one vote, as for a date error
            self.warning("BAD VOTE: unreadable PDF %s", url)
            self.unreadable_vote_pdfs += 1
            return
        finally:
            os.close(fd)
            os.remove(temp_path)

        vote_type = None
        body = html.xpath("string(/html/body)")

        date_match = re.search(r"Date: (\d{1,2}/\d{1,2}/\d{4})", body)
        try:
            date = date_match.group(1)
        except AttributeError:
            self.warning("BAD VOTE: date error")
            return

        start_date = dt.datetime.strptime(date, "%m/%d/%Y")
        d = defaultdict(list)
        for line in body.replace("\xa0", "\n").split("\n"):
            line = line.replace("&nbsp;", "").strip()
            # Skip blank lines and "Total --"
            if not line or "Total --" in line:
                continue

            if line in ("YEAS", "NAYS", "ABSENT"):
                vote_type = {"YEAS": "yes", "NAYS": "no", "ABSENT": "other"}[line]
            elif line in ("Total", "--"):
                vote_type = None
            elif vote_type:
                if vote_type == "yes":
                    d["yes"].append(line)
                elif vote_type == "no":
                    d["no"].append(line)
                elif vote_type == "other":
                    d["other"].append(line)

        yes_count = len(d["yes"])
        no_count = len(d["no"])
        other_count = len(d["other"])
        # The PDFs oddly don't say whether a vote passed or failed.
        # Bills and concurrent resolutions: yeas must exceed everyone else (nays and absent), a majority
        # of the members. OPEN-1120: Senate simple resolutions (SR) pass by a majority of
        # those voting, so absent members do not count against them (HR 383, 52-22 with 31 absent,
        # was stored as failed).
        if re.match(SIMPLE_RESOLUTION_RE, bill.identifier):
            passed = yes_count > no_count
        else:
            passed = yes_count > (no_count + other_count)
        # OPEN-1120: a simple House resolution's roll call takes the clerk's stated outcome for that day
        stated = (outcomes or {}).get(start_date.strftime("%Y-%m-%d"))
        if (
            stated
            and re.match(HOUSE_RESOLUTION_RE, bill.identifier)
            and "passage" in (type or [])
        ):
            passed = stated == "adopted"

        # OPEN-1508: a "<bill> BY <author>" title is passage when the history states a passage vote of this
        # chamber and day with these yeas and nays; the stated line goes to the label rule as the bill action
        if not type:
            stated_line = (
                (stated_passage or {})
                .get((chamber, start_date.strftime("%Y-%m-%d")), {})
                .get((yes_count, no_count))
            )
            if stated_line:
                type = classify_motion("la", motion, stated_line)

        # OPEN-1510: a passage roll call takes the verdict the history states for this chamber, day and tally
        verdict = (
            (verdicts or {})
            .get((chamber, start_date.strftime("%Y-%m-%d")), {})
            .get((yes_count, no_count))
        )
        if verdict and "passage" in (type or []):
            passed = verdict == "pass"

        vote = VoteEvent(
            chamber=chamber,
            start_date=start_date.strftime("%Y-%m-%d"),
            motion_text=motion,
            result="pass" if passed else "fail",
            classification=type,
            bill=bill,
        )
        vote.set_count("yes", yes_count)
        vote.set_count("no", no_count)
        vote.set_count("other", other_count)
        session = bill.legislative_session
        # (manifest field, session) pairs already warned about in this run, one warning each
        warned = self.__dict__.setdefault("_warned_officers", set())
        for key, values in d.items():
            for item in values:
                # "Mr. Speaker" / "Mr. President" is the session's presiding officer,
                # from the manifest (OPEN-764, voter_names.py)
                unnamed = add_voter(vote, key, item, chamber, session)
                if unnamed and (unnamed, session) not in warned:
                    warned.add((unnamed, session))
                    self.warning(
                        "OPEN-764: manifest la.votes.%s has no %s; %r left as printed",
                        unnamed,
                        session,
                        item,
                    )
        # OPEN-685: Louisiana gives a vote its day only. The link text ends with the roll call's
        # number, "FINAL PASSAGE (#1400)", which rises in the order the votes were taken (SB 487's
        # House: #1393 at 3:37 PM, then #1400 at 4:01 PM, the same day). The broker reads this key
        # into Motion.rollcall_num to order two same-day votes in one chamber (as OPEN-628 did).
        number = re.search(r"\(#(\d+)\)\s*$", motion)
        if number:
            vote.extras[
                "senate-rollcall-num" if chamber == "upper" else "house-rollcall-num"
            ] = number.group(1)
        # OPEN-966: every Louisiana vote is its own document, ViewDocument.aspx?d=<id>, and the id is
        # one counter across sessions, chambers and bills. That address is the vote's key. Without one
        # the importer matches on motion text + date + chamber (core vote_events.py).
        vote.dedupe_key = url
        vote.add_source(url)
        yield vote

    def scrape_bill_page(self, chamber, session, bill_url, bill_abbreviation):
        page = self.lxmlize(bill_url)
        author = self.get_one_xpath(page, "//a[@id='ctl00_PageBody_LinkAuthor']/text()")

        def sbp(x):
            return self.scrape_bare_page(
                page.xpath("//a[contains(text(), '%s')]" % (x))[0].attrib["href"]
            )

        def menu_links(label):
            # The bill page's documents menu has the same links as the
            # BillDocs.aspx subpages, but at most 20 per category (then a link
            # to the subpage), and with commas stripped from document names
            # (author names keep theirs).
            for td in page.xpath(
                "//td[starts-with(@id, 'ctl00_PageBody_MenuDocumentsn')]"
            ):
                if td.text_content().strip() == label:
                    return page.xpath("//div[@id='%sItems']//a" % td.get("id"))
            return []

        author_links = menu_links("Authors")
        if any("BillDocs.aspx" in a.get("href", "") for a in author_links):
            author_links = sbp("Authors")
        authors = [re.sub(r" \(primary\)$", "", x.text) for x in author_links]

        try:
            digests = sbp("Digests")
        except IndexError:
            digests = []

        try:
            versions = sbp("Text")
        except IndexError:
            versions = []

        try:
            amendments = sbp("Amendments")
        except IndexError:
            amendments = []

        title = page.xpath("//span[@id='ctl00_PageBody_LabelShortTitle']/text()")[0]
        title = title.replace("\u00a0\u00a0", " ")

        bill_id = page.xpath("//span[@id='ctl00_PageBody_LabelBillID']/text()")[0]

        bill_type = self._bill_types[bill_abbreviation[1:]]
        bill = Bill(
            bill_id,
            legislative_session=session,
            chamber=chamber,
            title=title,
            classification=bill_type,
        )
        bill.add_source(bill_url)

        authors.remove(author)
        bill.add_sponsorship(
            author, classification="primary", entity_type="person", primary=True
        )
        for author in authors:
            bill.add_sponsorship(
                author, classification="cosponsor", entity_type="person", primary=False
            )

        # OPEN-902: a link on a documents subpage can come without an href. Skip it and say so
        # (never guess a URL); one bad link used to raise KeyError and fail the whole run.
        for digest in digests:
            if "href" not in digest.attrib:
                self.warning(
                    "LA OPEN-902: skipping digest link with no href on %s (%s): %r",
                    bill.identifier,
                    bill_url,
                    digest.text,
                )
                continue
            bill.add_document_link(
                note=digest.text,
                url=digest.attrib["href"],
                media_type="application/pdf",
            )

        for version in versions:
            if "href" not in version.attrib:
                self.warning(
                    "LA OPEN-902: skipping text link with no href on %s (%s): %r",
                    bill.identifier,
                    bill_url,
                    version.text,
                )
                continue
            bill.add_version_link(
                note=version.text,
                url=version.attrib["href"],
                media_type="application/pdf",
            )

        for amendment in amendments:
            if "href" in amendment.attrib:
                bill.add_version_link(
                    note=amendment.text,
                    url=amendment.attrib["href"],
                    media_type="application/pdf",
                )

        # Vote names keep their commas only on the votes subpage, so fetch it,
        # but only when the menu lists floor votes (or more than it shows)
        if any(
            re.search("ViewDocument|BillDocs", a.get("href", ""))
            for a in menu_links("Votes")
        ):
            votes_link = page.xpath("//a[text() = 'Votes']")[0]
            yield from self.scrape_votes(
                bill,
                votes_link.attrib["href"],
                self.stated_outcomes(page),
                self.stated_passage_votes(page),
                self.stated_verdicts(page),
            )

        self.scrape_actions(bill, page)

        yield bill

    def scrape_actions(self, bill, page):
        rows = page.xpath("//table[.//th[contains(text(),'Journal')]]//tr")[1:]
        # The site lists a bill's history newest first, a day's actions included; they are read
        # oldest first (a plain reverse, not a date sort), so a day ends on its last action and
        # that becomes the latest action (OPEN-534, as OPEN-528 for Alabama)
        for action in reversed(rows):
            date, chamber, _page, text, *_ = [x.text for x in action.xpath(".//td")]
            # Session is April -> June. Prefiles look like they're in
            # January at earliest.
            date += "/{}".format(self.start_year)
            date = dt.datetime.strptime(date, "%m/%d/%Y")
            chamber = self._chambers[chamber]

            attrs = self.categorizer.categorize(text)

            bill.add_action(
                description=text,
                date=date.strftime("%Y-%m-%d"),
                chamber=chamber,
                classification=attrs["classification"],
            )

            # OPEN-795: a substitution names the other bill; stored once per bill, never as companion
            for identifier, relation_type, label in substitution_links(text):
                known = {
                    (r["identifier"], r["relation_type"]) for r in bill.related_bills
                }
                if (
                    identifier.replace(" ", "") != bill.identifier.replace(" ", "")
                    and (
                        identifier,
                        relation_type,
                    )
                    not in known
                ):
                    bill.add_related_bill(
                        identifier, bill.legislative_session, relation_type, label=label
                    )
