import re
import datetime

import lxml.html

from classify_motion import classify_motion
from openstates.exceptions import EmptyScrape
from openstates.scrape import Scraper, Bill, VoteEvent
from . import actions

SPONSOR_CHAMBER_MAP = {
    "REPRESENTATIVE": "lower",
    "SENATOR": "upper",
}

# OPEN-986: the House and Senate journal pages the action lines link to name the voters. Each roll call is one bold
# header, "YEAS: 23 NAYS: 17 EXCUSED: 0 ABSENT: 0", then running text "Yeas: Name, Name, ..." and "Nays: ..." (and
# "Excused:" / "Absent:" when there are any): member LAST NAMES only, comma separated, wrapping across lines, and the
# journal's narrative follows the last name with no separating tag. A page can hold several roll calls.
ROLL_CALL_HEADER = re.compile(
    r"YEAS:\s*(\d+)\s+NAYS:\s*(\d+)\s+EXCUSED:\s*(\d+)\s+ABSENT:\s*(\d+)"
)
TOTAL_LABEL = re.compile(r"(?<![A-Za-z])TOTALS?:?\s*$")
ROLL_CALL_LABELS = (
    ("Yeas", "yes"),
    ("Nays", "no"),
    ("Excused", "excused"),
    ("Absent", "absent"),
)
# the first word of the text after the last name of a roll call is narrative, not part of the name; a particle
# ("St. Clair", "Van Dyke") is part of the name
LAST_NAME = re.compile(
    r"^(?:(?:St\.|Van|Von|De|Del|Di|Da|La|Le)\s+)?[A-Z][A-Za-z'\u2019.\-]*"
)
# A page break inside a list (OPEN-986 follow-up, the 100-bill sample): the journal prints the page header "2025-03-10  House Journal  Page 0319"
# in the middle of the running text, between two names or inside one ("St." and "Clair"). It is not part of any name.
ANCHOR_MARK = "\u2063"  # an invisible separator that cannot occur in the journal's text
# the header may have a named anchor inside it (`House Journal <a name='1017'></a>Page 1017`), which shows up as a mark
JOURNAL_PAGE_HEADER = re.compile(
    r"\d{4}-\d{2}-\d{2}[\s\u2063]+(?:House|Senate)[\s\u2063]+Journal[\s\u2063]+Page[\s\u2063]+\d+"
)


def _flatten(html):
    """(text, [(anchor name, offset in text)]) of a journal page: its text on one line with the page headers taken out, and where each named
    anchor (`<a name=AM1></a>`) sits in it. The anchors stay in the text as marks through the header removal and the whitespace collapse, and
    their offsets are read from the finished string, so nothing that is removed or collapsed can move them."""
    root = lxml.html.fromstring(html)
    names = []
    for element in root.iter("a"):
        name = element.get("name") or element.get("id")
        if name:
            names.append(name)
            # the mark goes at the start of the anchor, where it opens
            element.text = ANCHOR_MARK + (element.text or "")
    # the marks come out of text_content() in document order, so the n-th mark is the n-th name (an anchor with no text of its own too)
    marked = root.text_content()
    # a header is taken out, replaced by one space; an anchor inside it is kept (as a mark) so the count of marks stays that of the names
    marked = JOURNAL_PAGE_HEADER.sub(
        lambda m: " " + ANCHOR_MARK * m.group(0).count(ANCHOR_MARK) + " ", marked
    )
    marked = " ".join(marked.split())
    text, anchors = [], []
    for char in marked:
        if char == ANCHOR_MARK:
            anchors.append((names[len(anchors)], len(text)))
        elif char == " " and (not text or text[-1] == " "):
            continue  # a mark that sat between two spaces must not leave two
        else:
            text.append(char)
    return "".join(text), anchors


# OPEN-1337: a journal can record the other chamber's roll call, e.g. the Senate journal's "(S) HOUSE VOTE Y18 N22" for
# a concurrent resolution the House voted on. The action's leading (S)/(H) names the journal, so the chamber that voted
# is taken from this wording when the action has it.
VOTING_CHAMBER_WORDING = re.compile(r"\b(HOUSE|SENATE) VOTE\b")


# OPEN-1684: a veto is overridden (or sustained) by the two chambers voting together in joint session, so the vote's body is
# the whole legislature. Core looks a voter up only among the members of the vote's chamber (OPEN-608: a "legislature" vote takes
# any chamber), so filed under the (S) or (H) journal the 60 names matched only that chamber's 20 or 40 members.
JOINT_VETO_WORDING = re.compile(r"\bGOVERNOR VETO (SUSTAINED|OVERRIDDEN)\b")


def voting_chamber(action, act_chamber):
    """The chamber that cast the vote: "legislature" for a joint-session veto vote, else the action's own "HOUSE VOTE" /
    "SENATE VOTE" wording, else `act_chamber` (the (S)/(H) prefix)."""
    if JOINT_VETO_WORDING.search(action):
        return "legislature"
    match = VOTING_CHAMBER_WORDING.search(action)
    if match:
        return "lower" if match.group(1) == "HOUSE" else "upper"
    return act_chamber


def parse_journal_roll_calls(html):
    """Every roll call on a journal page, in page order: {"counts": {yes, no, excused, absent}, "voters": {option:
    [last name, ...]} or None, "anchors": [names of the page's named anchors whose first roll call after them is this one]}.
    `voters` is None when the names found do not add up to the header's numbers (a reader that guessed would put wrong names on a
    legislator's record), so the caller keeps the counts only."""
    text, anchors = _flatten(html)
    headers = list(ROLL_CALL_HEADER.finditer(text))
    calls = []
    for i, header in enumerate(headers):
        counts = dict(
            zip(("yes", "no", "excused", "absent"), (int(n) for n in header.groups()))
        )
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        previous_end = headers[i - 1].end() if i else 0
        calls.append(
            {
                "counts": counts,
                "chamber": _roll_call_chamber(text[previous_end : header.start()]),
                "voters": _read_roll_call_names(text[header.end() : end], counts),
                "anchors": [],
                "total": bool(
                    TOTAL_LABEL.search(
                        text[max(0, header.start() - 12) : header.start()]
                    )
                ),
            }
        )
    # OPEN-1684: a joint-session veto vote is printed as the two chambers' roll calls, each with its own names, then a
    # "TOTAL(S): YEAS: 46 NAYS: 14 ..." line that has no names of its own. That line is the one the action's tally
    # (Y46 N14) matches, so its names are the two chamber calls' names together.
    for i, call in enumerate(calls):
        if call["total"] and call["voters"] is None and i >= 2:
            call["voters"] = _merge_chamber_roll_calls(
                calls[i - 2], calls[i - 1], call["counts"]
            )
    for name, offset in anchors:
        for call, header in zip(calls, headers):
            if header.start() >= offset:  # the first roll call at or after the anchor
                call["anchors"].append(name)
                break
    return calls


CHAMBER_MARK = re.compile(r"roll of the (Senate|House)|\b(SENATE|HOUSE)\b")


def _roll_call_chamber(before):
    """ "upper" or "lower": the chamber the text just before a roll call's header names ("The roll of the House was taken ..." or the
    header's own "HOUSE" / "SENATE" word), the last one when there are several; None when it names none."""
    marks = CHAMBER_MARK.findall(before)
    if not marks:
        return None
    return "lower" if (marks[-1][0] or marks[-1][1]).lower() == "house" else "upper"


def _merge_garbled_total(calls, wanted):
    """OPEN-1684: SB 21's veto vote is a real joint-session roll call whose closing total line is garbled on the legislature's own page
    ("TOTALS: 39 YEAS: 21 NAYS: EXCUSED: 0 ABSENT: 0"), so no TOTAL call exists. The names are then the two chamber calls', when two
    consecutive calls, one Senate and one House, add up to the action's numbers in every option (_merge_chamber_roll_calls checks that
    and that both were read): never a guess. None otherwise."""
    for first, second in zip(calls, calls[1:]):
        if {first["chamber"], second["chamber"]} == {"upper", "lower"}:
            merged = _merge_chamber_roll_calls(first, second, wanted)
            if merged is not None:
                return merged
    return None


def _merge_chamber_roll_calls(first, second, total_counts):
    """The names of a joint-session roll call: the two chamber calls just before its TOTAL line, together. None (the vote then keeps
    its counts only) unless both chamber calls were read, their counts add up to the TOTAL's in every option (each chamber call's names already match its own
    header): never a guess."""
    if (
        first["voters"] is None
        or second["voters"] is None
        or first["total"]
        or second["total"]
    ):
        return None
    merged = {}
    for option in ("yes", "no", "excused", "absent"):
        if first["counts"][option] + second["counts"][option] != total_counts[option]:
            return None
        names = first["voters"].get(option, []) + second["voters"].get(option, [])
        if names or option in first["voters"] or option in second["voters"]:
            merged[option] = names
    return merged


def _read_roll_call_names(segment, counts):
    """The names after one header, or None when they do not match its numbers. The list of the last non-empty
    option runs straight into the journal's narrative, so only the first `count` entries are taken and the last
    is cut to its leading name."""
    found = []  # (option, start of its label, end of its label)
    position = 0
    for label, option in ROLL_CALL_LABELS:
        at = segment.find(label + ":", position)
        if at < 0:
            if counts[option]:
                return None  # a list the header says is not empty is missing
            continue
        found.append((option, at, at + len(label) + 1))
        position = at + len(label) + 1
    last_with_names = max(
        (i for i, (option, _, _) in enumerate(found) if counts[option]), default=None
    )
    voters = {}
    for i, (option, _, name_start) in enumerate(found):
        stop = found[i + 1][1] if i + 1 < len(found) else len(segment)
        entries = [e.strip() for e in segment[name_start:stop].split(",") if e.strip()]
        wanted = counts[option]
        if i == last_with_names:
            entries = entries[:wanted]
            if entries:
                match = LAST_NAME.match(entries[-1])
                entries[-1] = match.group(0) if match else ""
        elif i > (last_with_names if last_with_names is not None else -1):
            entries = []  # only narrative follows the last list that has names
        if len(entries) != wanted or not all(entries):
            return None
        voters[option] = entries
    return voters


class AKBillScraper(Scraper):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # journal page URL -> its roll calls, read once however many votes link to it
        self._journal_pages = {}

    # OPEN-1188: the runners append start=<watermark> on every run after the first. The bill list this scraper already
    # reads gives each bill's Status Date (a day, MM/DD/YYYY), so a run given start= reads only the bills whose status
    # date is on or after the day before start= (the day before, because start= is UTC and the list's days are not).
    # OPEN-1346: bill_no can be set to one bill or a comma-separated list to target just those, as `SSCR 1` or `SSCR1`,
    # e.g. os-update ak --scrape bills session=34 bill_no=SSCR1. The bill list page is fetched either way (it is the only
    # place the bill links are), so a non-matching row is only skipped before scrape_bill()'s per-bill fetches. A
    # bill_no= request reads exactly the bills asked for, so it ignores start= (as MI's does).
    def scrape(self, chamber=None, session=None, start=None, bill_no=None):
        bill_nos = None
        if (
            bill_no
        ):  # omitted or "" is a plain run; any other text is a filter, even if it names nothing
            bill_nos = {
                re.sub(r"\s", "", b).upper() for b in bill_no.split(",") if b.strip()
            }
        cutoff = None if bill_nos is not None else self.start_cutoff(start)
        bill_types = {
            "B": "bill",
            "R": "resolution",
            "JR": "joint resolution",
            "J": "bill",  # joint bill
            "CR": "concurrent resolution",
            "SC": "concurrent resolution",
            "SCR": "concurrent resolution",
        }

        bill_list_url = f"https://www.akleg.gov/basis/Bill/Range/{session}"
        doc = lxml.html.fromstring(self.get(bill_list_url).text)
        doc.make_links_absolute(bill_list_url)

        conference_committee_list_url = (
            f"https://www.akleg.gov/basis/Committee/List/{session}#tabCom5"
        )
        conference_committee_doc = lxml.html.fromstring(
            self.get(conference_committee_list_url).text
        )
        conference_committee_bills_list = []
        for link in conference_committee_doc.xpath(
            '//a[contains(@href, "/basis/Committee/Details/")]'
        ):
            name = link.text_content()
            if "CONFERENCE COMMITTEE" in str(name):
                bill_id = re.sub(
                    r"^.*\((.*?)\)[^\(]*$", r"\g<1>", name
                )  # Search for the content between the last set of brackets
                conference_committee_bills_list.append(bill_id)

        listed = selected = 0
        matched_bill_nos = set()
        for bill_link in doc.xpath("//tr//td[1]//nobr[1]//a[1]"):
            listed += 1
            if bill_nos is not None:
                bill_no_key = re.sub(r"\s", "", bill_link.text).upper()
                if bill_no_key not in bill_nos:
                    continue
                matched_bill_nos.add(bill_no_key)
            if cutoff and not self.changed_since(bill_link, cutoff):
                continue
            selected += 1
            bill_abbr = bill_link.text
            if " " in bill_abbr:
                bill_abbr = bill_abbr.split(" ")[0]
            elif "HCR" in bill_abbr or "SCR" in bill_abbr:
                bill_abbr = bill_abbr[:3]
            else:
                bill_abbr = bill_abbr[:2]
            bill_id = bill_link.text.replace(" ", "")
            bill_type = bill_types[bill_abbr[1:]]
            bill_url = bill_link.get("href").replace(" ", "")
            if bill_abbr in ["SB", "SR", "SCR", "SJR"]:
                chamber = "upper"
            else:
                chamber = "lower"

            if bill_id in conference_committee_bills_list:
                conference_committee = True
            else:
                conference_committee = False

            yield from self.scrape_bill(
                chamber, session, bill_id, bill_type, bill_url, conference_committee
            )

        # a requested bill_no matching nothing is logged, not raised and not widened to the whole session
        if bill_nos is not None:
            if not bill_nos:
                self.warning(f"Requested bill_no {bill_no!r} names no bill")
            for missing in sorted(bill_nos - matched_bill_nos):
                self.warning(
                    f"Requested bill_no '{missing}' not found in session {session}"
                )

        # nothing changed since the watermark is a real answer, not a broken scrape
        if cutoff and listed and not selected:
            self.info("AK OPEN-1188: no bill has a status date since %s", cutoff)
            raise EmptyScrape

    def start_cutoff(self, start):
        """The first day whose bills an incremental run reads, or None (a full walk) without start= or when it
        is not a date."""
        if not start:
            return None
        try:
            return datetime.datetime.strptime(
                start[:19], "%Y-%m-%dT%H:%M:%S"
            ).date() - datetime.timedelta(days=1)
        except ValueError:
            self.warning("AK OPEN-1188: invalid start=%r, doing a full walk", start)
            return None

    @staticmethod
    def changed_since(bill_link, cutoff):
        """False only for a bill whose row's Status Date is a day before `cutoff`; a row with no (or an
        unreadable) date is read, as a bill we cannot place in time must not be skipped."""
        cells = bill_link.xpath("ancestor::tr[1]/td[contains(@class, 'col05')]")
        try:
            day = datetime.datetime.strptime(
                cells[0].text_content().strip(), "%m/%d/%Y"
            ).date()
        except (IndexError, ValueError):
            return True
        return day >= cutoff

    def scrape_bill(
        self, chamber, session, bill_id, bill_type, url, conference_committee
    ):
        doc = lxml.html.fromstring(self.get(url).text)
        doc.make_links_absolute(url)

        title = doc.xpath('//span[text()="Title"]')[0].getparent()
        short_title = doc.xpath('//span[text()="Short Title "]')[0].getparent()

        if len(title) > 1 and title[1].text:
            title = title[1].text.strip().strip('"')
        elif len(short_title) > 1 and short_title[1].text:
            self.warning("Falling back to short title on {}".format(url))
            title = short_title[1].text.strip().strip('"')
        else:
            self.warning("skipping bill {}, no Title".format(url))
            return

        bill = Bill(
            bill_id,
            title=title,
            chamber=chamber,
            classification=bill_type,
            legislative_session=session,
        )
        bill.add_source(url)

        # Get sponsors
        spons_str = "".join(
            doc.xpath('//span[contains(text(), "Sponsor(S)")]/../strong//text()')
        ).strip()
        # Checks if there is a Sponsor string before matching
        if spons_str:
            sponsors_matches = re.finditer(
                r"(?P<sponsor_type>REPRESENTATIVE|SENATOR)S?\s+(?P<sponsors>.*)",
                spons_str,
            )

            sponsors_cnt = 0

            for sponsors_match in sponsors_matches:
                sponsors_cnt += 1
                sponsors_data = sponsors_match.groupdict()

                sponsor_type = sponsors_data["sponsor_type"]
                sponsors = sponsors_data["sponsors"].split(",")

                sponsor_chamber = SPONSOR_CHAMBER_MAP.get(sponsor_type, "")

                for sponsor in sponsors:
                    primary = sponsor == sponsor.upper()
                    sponsor = sponsor.upper().split("BY REQUEST")[0].title().strip()
                    # occasional AK site error prints some code here
                    if "Model.Sponsors." in sponsor:
                        continue
                    if sponsor:
                        bill.add_sponsorship(
                            sponsor,
                            chamber=sponsor_chamber,
                            entity_type="person",
                            classification="primary" if primary else "cosponsor",
                            primary=primary,
                        )

            if sponsors_cnt == 0:
                # Committee sponsorship
                spons_str = spons_str.upper().split("BY REQUEST")[0].title().strip()

                if spons_str:
                    sponsor_chamber = ""
                    if "Senate" in spons_str:
                        sponsor_chamber = "upper"
                    elif "House" in spons_str:
                        sponsor_chamber = "lower"

                    bill.add_sponsorship(
                        spons_str,
                        chamber=sponsor_chamber,
                        entity_type="organization",
                        classification="primary",
                        primary=True,
                    )

        # Get actions
        actions._current_comm = None
        act_rows = doc.xpath("//div[@id='tab6_4']//tr")[1:]
        for row in act_rows:
            date, journal, action = row.xpath("td")
            action = action.text_content().strip()
            raw_chamber = action[0:3]
            journal_entry_number = journal.text_content()
            act_date = datetime.datetime.strptime(
                date.text_content().strip(), "%m/%d/%Y"
            )
            if raw_chamber == "(H)":
                act_chamber = "lower"
            elif raw_chamber == "(S)":
                act_chamber = "upper"

            # Votes
            if re.search(r"Y(\d+)", action):
                vote_href = journal.xpath(".//a/@href")
                if vote_href:
                    vote_href = vote_href[0].replace(" ", "")
                    yield from self.parse_vote(
                        bill,
                        journal_entry_number,
                        action,
                        act_chamber,
                        act_date,
                        vote_href,
                    )

            action, atype = actions.clean_action(action)

            match = re.search(r"^Prefile released (\d+/\d+/\d+)$", action)
            if match:
                action = "Prefile released"
                act_date = datetime.datetime.strptime(match.group(1), "%m/%d/%y")

            bill.add_action(
                action,
                chamber=act_chamber,
                date=act_date.strftime("%Y-%m-%d"),
                classification=atype,
            )

        # Get subjects
        for subj in doc.xpath('//a[contains(@href, "subject")]/text()'):
            bill.add_subject(subj.strip())

        for version_row in doc.xpath("//tr[td[@data-label='Version']]"):
            html_url = version_row.xpath("td[@data-label='Version']/span/a/@href")[0]
            version_name = version_row.xpath("td[@data-label='Amended Name']")[
                0
            ].text_content()
            bill.add_version_link(version_name, html_url, media_type="text/html")

            if version_row.xpath("td[@data-label='PDF']/span/a/@href"):
                pdf_url = version_row.xpath("td[@data-label='PDF']/span/a/@href")[0]
                bill.add_version_link(
                    version_name, pdf_url, media_type="application/pdf"
                )

        # Get documents - to do
        doc_list_url = (
            f"https://www.akleg.gov/basis/Bill/Detail/{session}?Root={bill_id}#tab5_4"
        )
        doc_list = lxml.html.fromstring(self.get(doc_list_url).text)
        doc_list.make_links_absolute(doc_list_url)
        bill.add_source(doc_list_url)
        seen = set()
        for href in doc_list.xpath('//a[contains(@href, "get_documents")][@onclick]'):
            h_name = str(href.text_content()).replace(".pdf", "")
            doc_link_url = href.attrib["href"]
            if h_name.strip() and doc_link_url not in seen:
                bill.add_document_link(note=h_name, url=doc_link_url, media_type="pdf")
                seen.add(doc_link_url)

        if conference_committee:
            conferees_house_doc_link_url = "https://www.akleg.gov/basis/Committee/Details/{0}?code=H{1}#tab1_7".format(
                session, bill_id
            )
            bill.add_document_link(
                note="Conference Committee Members (House)",
                url=conferees_house_doc_link_url,
                media_type="text/html",
            )
            conferees_senate_doc_link_url = "https://www.akleg.gov/basis/Committee/Details/{0}?code=S{1}#tab1_7".format(
                session, bill_id
            )
            bill.add_document_link(
                note="Conference Committee Members (Senate)",
                url=conferees_senate_doc_link_url,
                media_type="text/html",
            )

        yield bill

    def parse_vote(
        self, bill, journal_entry_number, action, act_chamber, act_date, url
    ):
        yes = no = excused = absent = 0
        result = ""
        vote_counts = action.split()
        for vote_count in vote_counts:
            if re.match(r"[\D][\d]", vote_count):
                if "Y" in vote_count:
                    yes = int(vote_count[1:])
                elif "N" in vote_count:
                    no = int(vote_count[1:])
                elif "E" in vote_count:
                    excused += int(vote_count[1:])
                elif "A" in vote_count:
                    absent += int(vote_count[1:])
        other = excused + absent

        # OPEN-1684: a joint-session veto vote is on the override, so "VETO SUSTAINED" is an override that failed (the
        # veto stood) even though more members voted yes than no (Y33 N27: two thirds of the 60 members is 40)
        if re.search(r"\bGOVERNOR VETO SUSTAINED\b", action):
            result = "fail"
        elif re.search(r"\bGOVERNOR VETO OVERRIDDEN\b", action):
            result = "pass"
        elif "PASSED" in action:
            result = "pass"
        elif "FAILED" in action:
            result = "fail"
        else:
            result = "pass" if yes > no else "fail"

        vote = VoteEvent(
            bill=bill,
            start_date=act_date.strftime("%Y-%m-%d"),
            chamber=voting_chamber(action, act_chamber),
            motion_text=action + " #" + journal_entry_number,
            result=result,
            classification=classify_motion("ak", action),
        )

        vote.set_count("yes", yes)
        vote.set_count("no", no)
        vote.set_count("other", other)
        vote.add_source(url)

        # OPEN-986: the journal page the action links to names the voters (last names only)
        # Excused and absent members are recorded as "other", the one option the counts above use, so the named
        # voters add up to the counts per option.
        voters = self.journal_voters(url, yes, no, excused, absent)
        if voters:
            for option, names in voters.items():
                for name in names:
                    vote.vote(option if option in ("yes", "no") else "other", name)

        yield vote

    def journal_voters(self, url, yes, no, excused, absent):
        """{option: [last name, ...]} for the roll call on the journal page `url` whose numbers are this
        action's, or None (the vote then keeps its counts only). Never raises: a page that cannot be read, has no
        matching roll call, or whose names do not add up to its header is a warning, not a failed bill."""
        page_url, _, fragment = url.partition(
            "#"
        )  # one GET per page however many actions point at it
        try:
            if page_url not in self._journal_pages:
                self._journal_pages[page_url] = parse_journal_roll_calls(
                    self.get(page_url).text
                )
            calls = self._journal_pages[page_url]
        except Exception as e:  # a refused page (Cloudflare 52x), a timeout, markup lxml cannot read
            self.warning("no journal page for the vote at %s: %s", url, e)
            return None
        wanted = {"yes": yes, "no": no, "excused": excused, "absent": absent}
        matching = [call for call in calls if call["counts"] == wanted]
        # A named anchor in the action's address ("#AM1": an amendment, offered at the anchor and voted on at the roll call after it) says
        # which roll call it is, even when other roll calls on the page have the same tally. A number ("#1046") is the page's own anchor,
        # which says nothing about which roll call: not used.
        anchored = [
            c
            for c in calls
            if fragment and not fragment.isdigit() and fragment in c["anchors"]
        ]
        if len(anchored) == 1:
            matching = [c for c in anchored if c["counts"] == wanted]
        if not matching:
            merged = _merge_garbled_total(calls, wanted)
            if merged is not None:
                return merged
            self.warning(
                "no roll call with the numbers %s on the journal page %s", wanted, url
            )
            return None
        # Two roll calls with the same tally on one page cannot be told apart from the page, so the names of one
        # would be a guess: unless both name the same voters, the vote keeps its counts only.
        if any(call["voters"] != matching[0]["voters"] for call in matching):
            self.warning(
                "%s roll calls with the numbers %s on the journal page %s: not told apart",
                len(matching),
                wanted,
                url,
            )
            return None
        if matching[0]["voters"] is None:
            self.warning(
                "journal roll call at %s: names do not match the header %s", url, wanted
            )
        return matching[0]["voters"]
