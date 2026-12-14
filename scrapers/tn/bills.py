import datetime
import lxml.html
import re

from openstates.scrape import Bill, Scraper, VoteEvent
from classify_motion import classify_motion
from .actions import categorize_action

# OPEN-1607 (the owner, 2026-12-11): passage is only ever a bill's roll call (HB, SB) or a constitutional amendment's
# (a joint resolution whose subject is "Constitutional Amendments": 6 in the 114th, all SJR). Every memorial, simple,
# confirmation and other joint resolution stays unlabelled, whatever its motion says (they share the bills' wording).
CONSTITUTIONAL_AMENDMENT_SUBJECT = "constitutional amendments"


def counts_for_passage(bill):
    classification = bill.classification or []
    if "bill" in classification:
        return True
    return is_constitutional_amendment(bill)


# OPEN-1662 (the owner, 2026-12-13, "tally wins", the rule Montana has: scrapers/mt/bills.py vote_result): a vote stored as
# pass needs more yeas than nays. HB 6004's House third consideration (114S1, 54 aye / 44 no, signed as Public Chapter 7)
# has a motion line that ends "Failed", so it was stored as a failed passage vote. A roll call with a tally takes its result
# from the tally, except where the bar is not a simple majority: a constitutional amendment (a joint resolution on that subject) and any
# motion that names a higher bar keep the page's own word. A roll call with no tally (a committee's voice
# recommendation, 0 and 0) keeps the page's word too.
HIGHER_BAR = re.compile(
    r"two[- ]thirds|2/3|three[- ]fifths|3/5|override|constitution", re.IGNORECASE
)


# OPEN-1677: a constitutional amendment's floor votes use wordings the yaml cannot label (a bare "Motion to Concur" is a vote on
# the other chamber's amendment when it is on a bill, so no yaml line may read it). Real govbot 114th texts: the Senate's
# "FLOOR VOTE: Motion to Adopt Third and Final Reading  3/26/2025  Passed" (SJR 1, 551, 618, 624) and "FLOOR VOTE: Motion to
# Adopt as Amended  3/3/2025  Passed" (SJR 9), and the House's "FLOOR VOTE: REGULAR CALENDAR    MOTION TO CONCUR  4/21/2025
# Passed" (all 6). The House's "REGULAR CALENDAR   PREVIOUS QUESTION MOTION TO CONCUR" is not matched (the calendar name must be
# followed straight by the motion, and the motion straight by its date, so a concurrence in a named amendment stays out).
CONSTITUTIONAL_AMENDMENT_FLOOR_VOTE = re.compile(
    r"^floor vote:\s*(?:regular calendar\s+)?"
    r"(?:motion to adopt\s+(?:third and final reading|as amended)|motion to concur)\s+\d+/\d+/\d{4}",
    re.IGNORECASE,
)


def is_constitutional_amendment(bill):
    """A joint resolution whose subject is "Constitutional Amendments" (the same test counts_for_passage uses)."""
    return "joint resolution" in (bill.classification or []) and any(
        (subject or "").strip().lower() == CONSTITUTIONAL_AMENDMENT_SUBJECT
        for subject in bill.subject or []
    )


# OPEN-1666: Tennessee Constitution Article II section 18 (text read on the University of Tennessee MTAS reference copy, a
# state-affiliated page, not on a legislature or courts page): on third and final consideration a bill needs the assent of
# a majority of ALL the members to which each house is entitled. The chambers have 99 and 33 seats (confirmed from the stored
# Tennessee seat counts, 2026-12-13), so 50 and 17. This is stricter than yeas > nays only for a bill's third-consideration
# passage roll call; second consideration, resolutions and every other roll call keep the plain tally rule.
# OPEN-1678: the House words it "PASSAGE ON THIRD CONSIDERATION" and the Senate just "Third Consideration" ("FLOOR VOTE: as
# Amended Third Consideration  4/22/2026  Failed", SB 1585, 16 yes / 14 no), so the phrase is "third consideration".
THIRD_CONSIDERATION_PASSAGE = re.compile(r"third consideration", re.IGNORECASE)
MAJORITY_OF_ALL_MEMBERS = {"lower": 50, "upper": 17}


def vote_result(passed, yes, no, motion, bill, chamber):
    """A roll call's result: the page's word (passed) unless it has a tally and a simple majority decides it. A bill's
    third-consideration passage also needs a majority of all the chamber's members."""
    if yes + no == 0 or HIGHER_BAR.search(motion) or is_constitutional_amendment(bill):
        return "pass" if passed else "fail"
    if (
        "bill" in (bill.classification or [])
        and THIRD_CONSIDERATION_PASSAGE.search(motion)
        and yes < MAJORITY_OF_ALL_MEMBERS.get(chamber, 0)
    ):
        return "fail"
    return "pass" if yes > no else "fail"


def actions_from_table(bill, actions_table):
    """"""
    action_rows = actions_table.cssselect("tr")

    # skip the header row, e.g. "SB0001 Date"
    for ar in action_rows[1:]:
        tds = ar.xpath("td")
        # each row's class says which chamber took the action; rows with no
        # class are governor and chapter actions ("Signed by Governor.",
        # "Comp. became Pub. Ch. 123", "Effective date(s) 7/1/2025"), which
        # don't belong to either chamber
        chamber = {"house": "lower", "senate": "upper"}.get(
            ar.get("class"), "legislature"
        )

        action_taken = tds[0].text

        # sometimes there's an empty action ex:
        # https://wapp.capitol.tn.gov/apps/BillInfo/Default.aspx?BillNumber=HB0243&GA=113
        if action_taken is None or action_taken.strip() == "":
            continue
        strptime = datetime.datetime.strptime
        action_date = strptime(tds[1].text.strip(), "%m/%d/%Y").date()
        action_types, attrs = categorize_action(action_taken)
        # Overwrite any presumtive fields that are inaccurate, usually chamber.
        action = dict(
            action=action_taken,
            date=action_date,
            classification=action_types,
            chamber=chamber,
        )
        action.update(**attrs)

        # Finally, if a vote tally is given, switch the chamber.
        if set(["yes_votes", "no_votes"]) & set(attrs):
            total_votes = int(attrs["yes_votes"]) + int(attrs["no_votes"])
            # TODO: Should this be 33, or does it include other entities in the vote?
            if total_votes > 35:
                action["chamber"] = "lower"
            if total_votes <= 35:
                action["chamber"] = "upper"

        # TODO: Add `committees` scraped from the action using related_entities
        # Can we also make use of `version`?
        bill.add_action(
            action["action"],
            action["date"],
            chamber=action["chamber"],
            classification=action["classification"],
        )


# Map the OpenStates chamber identifier to TN bill prefixes for that chamber
CHAMBER_TO_PREFIXES = {
    # Senate Bill, Senate Joint Resolution, Senate Resolution
    "upper": ["SB", "SJR", "SR"],
    "lower": ["HB", "HJR", "HR"],
}

# Set of all prefixes so we can make sure we're not missing any
PREFIXES = {p for prefixes in CHAMBER_TO_PREFIXES.values() for p in prefixes}

# Bill listing is something like "BillIndex.aspx?StartNum=HB0001&EndNum=HB0100"
# This is meant to always return only one result, the prefix for this bill listing
BILL_LISTING_PREFIX_RE = re.compile(r"startNum=([A-Z]{2,3})")


# The General Assembly a bill index page belongs to: "...&ga=115" in its range links, else the
# "115th General Assembly" header.
GA_LINK_RE = re.compile(r"[?&]ga=(\d+)", re.I)
GA_HEADER_RE = re.compile(r"(\d+)(?:st|nd|rd|th) General Assembly")


# The run of non-breaking spaces that separates the lines of a roll call in a vote panel's text.
VOTE_LINE_SEPARATOR = "\xa0" * 10

# OPEN-1670: a line of a roll call that starts the tally or the name lists; the lines before the first such line are the
# roll call's heading (committee name, motion, date, result word).
TALLY_OR_LIST_LINE = re.compile(
    r"^(?:Ayes|Noes|Present and not voting)\.\.\.|voting (?:aye|no|nay) were:|present and not voting were:",
    re.IGNORECASE,
)

# OPEN-1670: a name list on the page ends with the list's own total, "-- 74." (the 114S1 floor votes: "Mr. Speaker Sexton
# -- 74." is the last Aye name and the 74 ayes; "Towns -- 23." the last No name and the 23 noes), or with the older
# " -". Both are cut off the last name. (v192 cut at the last " -" and so dropped the total; the anchored pattern of
# OPEN-1649 kept it on the name.)
LIST_END = r"(?:\s*--\s*\d+\.?|\s-)?\s*$"

# OPEN-1679: a House or Senate panel holds several roll calls, each headed "<bill> by <sponsor> - <motion>"; this is the split
# between them. The sponsor part took letters, digits and spaces only, so a hyphenated sponsor ("HB0466 by Helton-Haynes -
# HOUSE HEALTH COMMITTEE") never split: a companion bill's committee roll calls stayed inside the floor roll call before them
# (SB 1385, SB 1414, SB 1654: the last "Ayes" line won, 8-0, 6-0, 5-0 stored where the House voted 95-0, 82-4, 94-1) and a
# hyphenated sponsor's own bill kept no House votes at all. The sponsor part now also takes a hyphen or an apostrophe.
SPONSOR_SPLIT = r"(\w+?) by [\w '-]+?\s+-"

# OPEN-1649: on a per-assembly listing the bill links are the BillInfo/Default pages (the listing also
# carries other ga= links, so the plain content-span links are not all bills).
PAST_BILL_LINK_XPATH = (
    '//span[@id="content"]//a[contains(@href, "BillInfo/Default")]/@href'
)


def listing_matches_chamber(listing, chamber):
    """Returns True if the listing url matches the passed chamber

    This parses the URL to pull out the bill prefix (e.g. HB, SB, etc.), and uses some knowledge
    encoded in the constants above to say if it is a valid prefix for the chamber.

    This takes a conservative approach and raises an exception if
    * The match anything other than a single prefix in the URL
    * The matched prefix isn't in our list of known prefixes
    In these cases either the regex is broken or our list of prefixes is incomplete. An exception
    highlights either case for a quick fix.
    """
    (prefix,) = BILL_LISTING_PREFIX_RE.findall(listing)
    if prefix not in CHAMBER_TO_PREFIXES[chamber]:
        if prefix not in PREFIXES:
            raise Exception("Unknown bill prefix: {}".format(prefix))

        return False

    return True


class TNBillScraper(Scraper):
    def scrape(self, session=None, chamber=None):
        chambers = [chamber] if chamber else ["upper", "lower"]

        # If you need to test an individual bill:
        # yield from self.scrape_bill(session, "https://wapp.capitol.tn.gov/apps/BillInfo/Default?BillNumber=SB2624&ga=114")
        # return
        session_details = self.jurisdiction.sessions_by_id[session]
        if session_details["classification"] == "special":
            yield from self.scrape_special(session)
        elif self.is_current_assembly(session):
            index_page = (
                f"https://wapp.capitol.tn.gov/apps/indexes/BillsByIndex/?year={session}"
            )
            index_list_page = lxml.html.fromstring(self.get(index_page).text)
            index_list_page.make_links_absolute(index_page)
            self.check_index_assembly(session, index_list_page)
            for chamber in chambers:
                yield from self.scrape_chamber(chamber, session, index_list_page)
        else:
            yield from self.scrape_past_assembly(session, chambers)

    def is_current_assembly(self, session):
        """True for the newest regular session in the manifest (the one the site's ?year= index serves).

        OPEN-1649: the site's BillsByIndex ignores ?year= and always answers with the current assembly,
        so any older regular session has to be read with the per-assembly form (?ga=).
        """
        regular = [
            int(identifier)
            for identifier, details in self.jurisdiction.sessions_by_id.items()
            if details["classification"] != "special" and str(identifier).isdigit()
        ]
        return not regular or int(session) >= max(regular)

    def scrape_past_assembly(self, session, chambers):
        """OPEN-1649: read an assembly that is no longer the current one, by its own ga= URLs.

        The index is BillsByIndex?ga=<session>, whose range links lead to BillIndex?...&ga=<session>
        listings; every bill page is BillInfo/Default?BillNumber=..&ga=<session>. The session id is
        the one asked for and is never read back from a page. Fails closed: a wrong-assembly index or
        listing raises, a wrong-assembly bill page is skipped and counted, and a run that stores no
        bill raises.
        """
        self.wrong_assembly_skipped = 0
        index_page = (
            f"https://wapp.capitol.tn.gov/apps/Indexes/BillsByIndex?ga={session}"
        )
        index_list_page = lxml.html.fromstring(self.get(index_page).text)
        index_list_page.make_links_absolute(index_page)
        self.check_index_assembly(session, index_list_page)
        bills = 0
        for chamber in chambers:
            for obj in self.scrape_chamber(
                chamber, session, index_list_page, past_assembly=True
            ):
                if isinstance(obj, Bill):
                    bills += 1
                yield obj
        self.logger.info(
            "TN %s: %d bills, %d bill pages skipped for the wrong assembly",
            session,
            bills,
            self.wrong_assembly_skipped,
        )
        if bills == 0:
            raise Exception(
                "Tennessee session {} produced no bills ({} bill pages skipped for the "
                "wrong assembly); failing so an empty run is not taken for success".format(
                    session, self.wrong_assembly_skipped
                )
            )

    def check_index_assembly(self, session, index_list_page):
        """Raise unless the index page is the General Assembly of the session asked for.

        The site ignores ?year= for an assembly that is no longer current (OPEN-1392: year=114
        answered with the 115th's index, ga=115 links), and scrape_bill stores every bill under
        the session it was asked for, so a mismatch would store 115th bills as session 114.
        The number comes from the ga= value of the range links, else the page header.
        """
        assemblies = {
            ga
            for href in index_list_page.xpath(
                '//td[contains(@class,"webindex")]/a/@href'
            )
            for ga in GA_LINK_RE.findall(href)
        }
        if not assemblies:
            assemblies = set(GA_HEADER_RE.findall(index_list_page.text_content()))
        if assemblies != {session}:
            raise Exception(
                "Tennessee index for session {} is the General Assembly {} index; "
                "stopping so no bill is stored under the wrong session".format(
                    session, ", ".join(sorted(assemblies)) or "(not found)"
                )
            )

    def scrape_special(self, session):
        index_page = f"https://wapp.capitol.tn.gov/apps/Indexes/SpecialSessionBillIndex?ga={session[0:3]}&specsessNum={session[4]}"
        page = self.get(index_page).content
        page = lxml.html.fromstring(page)

        for bill_link in page.xpath("//a[contains(@href, '/BillInfo/Default')]"):
            yield from self.scrape_bill(session, bill_link.xpath("@href")[0])

    def check_listing_assembly(self, session, bill_listing, bill_list_page):
        """Raise unless this BillIndex listing page belongs to the session's assembly (OPEN-1649).

        Every link on the page that carries a ga= value must carry the session's, and the page must
        have at least one bill link: an empty listing for a range the index offered is an error.
        """
        assemblies = {
            ga
            for href in bill_list_page.xpath("//a/@href")
            for ga in GA_LINK_RE.findall(href)
        }
        if not assemblies:
            assemblies = set(GA_HEADER_RE.findall(bill_list_page.text_content()))
        if assemblies != {session}:
            raise Exception(
                "Tennessee listing {} for session {} is the General Assembly {} page; "
                "stopping so no bill is stored under the wrong session".format(
                    bill_listing,
                    session,
                    ", ".join(sorted(assemblies)) or "(not found)",
                )
            )
        if not bill_list_page.xpath(PAST_BILL_LINK_XPATH):
            raise Exception(
                "Tennessee listing {} for session {} has no bill links".format(
                    bill_listing, session
                )
            )

    def bill_page_in_assembly(self, session, bill_url, page):
        """True only if the bill URL carries ga=<session> and the page's own assembly marker says so.

        OPEN-1649 made this a guard against the site serving another assembly's page for a ga= URL.
        OPEN-1707: the marker is the FIRST "Nth General Assembly" string in the page (its header),
        not every such string in the page: a bill's title or amendment text can name another
        assembly ("assist the 115th General Assembly", HR 168 and SB 524) and used to get a
        114th bill skipped. A page of another assembly still carries that assembly in its header.
        """
        if GA_LINK_RE.findall(bill_url) != [session]:
            return False
        header = GA_HEADER_RE.search(page.text_content())
        return header is not None and header.group(1) == session

    def scrape_chamber(self, chamber, session, index_list_page, past_assembly=False):
        print(f"SCRAPE CHAMBER {chamber} {session}")
        # The index page gives us links to the paginated bill pages
        xpath = '//td[contains(@class,"webindex")]/a'

        for bill_listing in index_list_page.xpath(xpath):

            bill_listing = bill_listing.attrib["href"]

            # This check was failing for the latest specials as they are just links to full
            # list of special legislation pages. The links themselves do not follow the prefix
            # pattern.
            if not listing_matches_chamber(bill_listing, chamber):
                self.logger.info(
                    "Skipping bill listing '{bill_listing}' "
                    "Does not match chamber '{chamber}'".format(
                        bill_listing=bill_listing, chamber=chamber
                    )
                )
                continue

            bill_list_page = self.get(bill_listing).text

            bill_list_page = lxml.html.fromstring(bill_list_page)
            bill_list_page.make_links_absolute(bill_listing)

            if past_assembly:
                self.check_listing_assembly(session, bill_listing, bill_list_page)
                bill_link_xpath = PAST_BILL_LINK_XPATH
            else:
                bill_link_xpath = '//span[@id="content"]//a/@href'
            for bill_link in sorted(set(bill_list_page.xpath(bill_link_xpath))):
                bill = self.scrape_bill(
                    session, bill_link, require_assembly=past_assembly
                )
                if bill:
                    yield from bill

    def scrape_bill(self, session, bill_url, require_assembly=False):
        page = self.get(bill_url).text
        page = lxml.html.fromstring(page)
        page.make_links_absolute(bill_url)

        if require_assembly and not self.bill_page_in_assembly(session, bill_url, page):
            self.wrong_assembly_skipped = getattr(self, "wrong_assembly_skipped", 0) + 1
            self.logger.warning(
                "Skipping %s: not the General Assembly %s page (url or page marker)."
                % (bill_url, session)
            )
            return

        try:
            bill_id = page.cssselect("div#udpBillInfo h2 a")[1].text
        except IndexError:
            self.logger.warning("Something is wrong with bill page, skipping.")
            return
        # secondary_bill_id = page.cssselect("div#udpBillInfo h3 a")
        secondary_bill_id = False

        # checking if there is a matching bill
        if secondary_bill_id:
            secondary_bill_id = secondary_bill_id[0].text
            # swap ids if * is in secondary_bill_id
            if "*" in secondary_bill_id:
                bill_id, secondary_bill_id = secondary_bill_id, bill_id
                secondary_bill_id = secondary_bill_id.strip()
            secondary_bill_id = secondary_bill_id.replace("  ", " ")

        bill_id = bill_id.replace("*", "").replace("  ", " ").strip()

        if "B" in bill_id:
            bill_type = "bill"
        elif "JR" in bill_id:
            bill_type = "joint resolution"
        elif "R" in bill_id:
            bill_type = "resolution"

        primary_chamber = "lower" if "H" in bill_id else "upper"
        # secondary_chamber = 'upper' if primary_chamber == 'lower' else 'lower'

        title = page.cssselect("div.abstract-container")[0].text.strip()
        if title is None or len(title) < 1:
            title = "[No title given by state]"
            subjects = []
            msg = "%s detail page was missing title info."
            self.logger.warning(msg % bill_id)
        else:
            # bill subject
            subject_pos = title.find("-")
            subjects = [s.strip() for s in title[: subject_pos - 1].split(",")]
            subjects = filter(None, subjects)

        bill = Bill(
            bill_id,
            legislative_session=session,
            chamber=primary_chamber,
            title=title,
            classification=bill_type,
        )
        for subject in subjects:
            bill.add_subject(subject)

        if secondary_bill_id:
            bill.add_identifier(secondary_bill_id)

        if page.cssselect("div#udpBillInfo h3 a"):
            companion_id = (
                page.cssselect("div#udpBillInfo h3 a")[0].text_content().strip()
            )
            bill.add_related_bill(
                identifier=companion_id,
                legislative_session=session,
                relation_type="companion",
            )

        bill.add_source(bill_url)

        # Primary Sponsor
        # sponsor = (
        #     page.xpath("//span[@id='lblBillPrimeSponsor']")[0]
        #     .text_content()
        #     .split("by")[-1]
        # )

        # OPEN-1036: a bill page with no sponsor link raised IndexError and ended
        # the whole run: warn and carry on without a sponsorship.
        sponsor_links = page.cssselect("div#udpBillInfo h2 small a")
        if sponsor_links:
            sponsor = sponsor_links[0].text_content()
            sponsor = sponsor.replace("*", "").strip()
        else:
            # OPEN-1661: the 114th pages (special session 114S1) print the prime
            # sponsor as plain text, `<small><div>by *Lamberth</div>
            # <div id="divCoPrimeSponsors">...</div></small>`, with no link.
            # Read the first div that is not the co-prime list; the 115th link
            # path above is unchanged and co-prime sponsors are not emitted on
            # either path.
            sponsor = ""
            for div in page.cssselect("div#udpBillInfo h2 small > div"):
                if div.get("id"):
                    continue
                text = div.text_content().strip()
                text = re.sub(r"^by\s+", "", text, flags=re.I)
                sponsor = text.replace("*", "").strip()
                break
            if not sponsor:
                self.logger.warning("%s detail page has no sponsor link." % bill_id)
        if sponsor:
            # OPEN-1671: the 114th page gives only a last name, and several members share one (Johnson, White).
            # The prime sponsor of a House bill is a House member and of a Senate bill a Senator, so the lookup is
            # limited to the bill's own chamber: a surname unique there resolves, one still shared stays unresolved
            # (core never guesses). The 115th link path keeps the plain name lookup (its text is not a bare surname
            # known to be ambiguous; not changed without evidence).
            bill.add_sponsorship(
                sponsor,
                classification="primary",
                entity_type="person",
                primary=True,
                chamber=None if sponsor_links else primary_chamber,
            )

        # bill text
        btext = page.cssselect("div#udpBillInfo h2 a")[1]
        url = btext.get("href").replace("http:", "https:")
        bill.add_version_link("Current Version", url, media_type="application/pdf")

        # documents
        summary = page.xpath('//a[contains(@href, "BillSummaryArchive")]')
        if summary:
            bill.add_document_link("Summary", summary[0].get("href"))
        fiscal = page.xpath('//li[@id="tabpanel-fiscal-note"]//a')
        if fiscal:
            bill.add_document_link("Fiscal Note", fiscal[0].get("href"))
        # alternate fiscal note markup
        # alt_fiscal = page.xpath('//span[@id="lblFiscalNoteLink"]//a')
        # if alt_fiscal:
        #     bill.add_document_link("Fiscal Note", alt_fiscal[0].get("href"))
        amendments = page.xpath('//a[contains(@href, "/Amend/")]')
        for amendment in amendments:
            amd_url = amendment.get("href").replace("http:", "https:")
            bill.add_version_link(
                "Amendment " + amendment.text,
                amd_url,
                media_type="application/pdf",
            )
        # amendment notes in image with alt text describing doc inside <a>
        amend_fns = page.xpath('//img[contains(@alt, "Fiscal Memo")]')
        for afn in amend_fns:
            bill.add_document_link(
                afn.get("alt"), afn.getparent().get("href"), on_duplicate="ignore"
            )

        # actions
        atables = page.cssselect("table.action-table")
        if atables:
            actions_from_table(bill, atables[0])
        else:
            self.logger.warning("%s detail page has no action table." % bill_id)

        # votes
        yield from self.scrape_vote_events(bill, page, bill_url)

        bill.actions.sort(key=lambda a: a["date"])
        yield bill

    def scrape_vote_events(self, bill, page, link):
        chamber_labels = (("lower", "pnlHouseVotes"), ("upper", "pnlSenateVotes"))
        # Motions only need to be unique within a bill (the importer matches
        # vote events by bill, motion, date and chamber). Tracking them across
        # the whole run made the "(n)" suffix depend on bill scrape order,
        # which varies between runs (bill links come from a set), so the same
        # roll call got a different motion_text from one scrape to the next.
        seen_motions = set()
        for chamber, element_id in chamber_labels:
            # OPEN-1115: a bill page without this vote panel raised IndexError
            # and ended the whole run: warn, record no votes for the chamber
            # and carry on (the bill is still yielded by scrape_bill).
            panels = page.xpath(f"//*[@id='{element_id}']")
            if not panels:
                self.logger.warning(
                    "%s detail page has no %s vote panel."
                    % (bill.identifier, element_id)
                )
                continue
            # OPEN-1649: the 114th's panels separate the roll call's lines with <br/> as well as (or instead of) the
            # &nbsp; run the reader splits on; mark every <br/> with that run so the lines stay apart in the text.
            for br in panels[0].iter("br"):
                br.tail = VOTE_LINE_SEPARATOR + (br.tail or "")
            raw_vote_data = panels[0].text_content()
            votes = self.scrape_votes_for_chamber(
                chamber, raw_vote_data, bill, link, seen_motions
            )
            for vote in votes:
                yield vote

    def scrape_votes_for_chamber(self, chamber, vote_data, bill, link, seen_motions):
        raw_vote_data = re.split(SPONSOR_SPLIT, vote_data.strip())[1:]
        bill_to_motion = zip(raw_vote_data[::2], raw_vote_data[1::2])

        motion_count = 1

        for bill_name, raw_vote in bill_to_motion:
            bill_parts = re.match(
                r"(?P<prefix>[A-Z]+)(?P<number>\d+)", bill_name
            ).groupdict()
            bill_id = f'{bill_parts["prefix"]} {bill_parts["number"]}'
            if bill_id == bill.identifier:
                raw_vote = raw_vote.split(VOTE_LINE_SEPARATOR)

                if len(raw_vote) < 2:
                    continue

                # OPEN-1670: the roll call's heading is every line before the first tally or name-list line, joined
                # as the page's own text (the text v192 read, where a <br/> added nothing): a 114th committee panel
                # puts the committee name, then (after a <br />) "Rec. for pass; ... 1/29/2025", then (after another
                # <br/>) "Passed" on separate lines (ddp-open-states bf8c57ca), and a floor panel puts "Passed" on
                # a line after the motion line. With no tally or list line the heading is the first line, as before.
                heading = 1
                for i, line in enumerate(raw_vote[1:], start=1):
                    if TALLY_OR_LIST_LINE.search(line.strip()):
                        heading = i
                        break
                motion = "".join(raw_vote[:heading])
                raw_vote = [motion] + raw_vote[heading:]
                if len(raw_vote) < 2:
                    continue

                vote_date = re.search(r"(\d+/\d+/\d+)", motion)
                if vote_date:
                    vote_date = datetime.datetime.strptime(
                        vote_date.group(), "%m/%d/%Y"
                    )
                else:
                    # OPEN-1669: a roll call whose motion line carries no m/d/yyyy has no date we can read (where the
                    # date lives on such a 114th panel is not known): skip THAT vote, as the reader did before the
                    # <br/> lines were split (it never saw such a roll call), rather than emit start_date None,
                    # which the core validation rejects and which ended the whole 114S1 run on v193.
                    self.logger.warning(
                        "%s: skipping a %s roll call with no date in its motion line: %r"
                        % (bill.identifier, chamber, motion.strip()[:120])
                    )
                    continue

                passed = (
                    "Passed" in motion
                    or "Recommended for passage" in motion
                    or "Rec. for pass" in motion
                    or "Adopted" in raw_vote[1]
                    # OPEN-1649: the 114th's panel gives the result as a line of its own ("Passed")
                    or any(line.strip() == "Passed" for line in raw_vote[1:])
                )
                vote_regex = re.compile(r"\d+$")
                aye_regex = re.compile(
                    r"^.+voting aye were: (.+?)" + LIST_END, re.IGNORECASE
                )
                no_regex = re.compile(
                    r"^.+voting (?:no|nay) were: (.+?)" + LIST_END, re.IGNORECASE
                )
                not_voting_regex = re.compile(
                    r"^.+present and not voting were: (.+?)" + LIST_END, re.IGNORECASE
                )
                yes_count = 0
                no_count = 0
                not_voting_count = 0
                ayes = []
                nos = []
                not_voting = []

                for v in raw_vote[1:]:
                    v = v.strip()
                    if v.startswith("Ayes...") and vote_regex.search(v):
                        yes_count = int(vote_regex.search(v).group())
                    elif v.startswith("Noes...") and vote_regex.search(v):
                        no_count = int(vote_regex.search(v).group())
                    elif v.startswith(
                        "Present and not voting..."
                    ) and vote_regex.search(v):
                        not_voting_count += int(vote_regex.search(v).group())
                    elif aye_regex.search(v):
                        ayes = aye_regex.search(v).groups()[0].split(", ")
                    elif no_regex.search(v):
                        nos = no_regex.search(v).groups()[0].split(", ")
                    elif not_voting_regex.search(v):
                        not_voting += not_voting_regex.search(v).groups()[0].split(", ")

                motion = motion.strip()
                motion = motion.replace("&AMP;", "&")  # un-escape ampersands
                if motion in seen_motions:
                    motion = "{} ({})".format(motion, motion_count)
                    motion_count += 1
                seen_motions.add(motion)

                classification = classify_motion("tn", motion)
                if (
                    not classification
                    and is_constitutional_amendment(bill)
                    and CONSTITUTIONAL_AMENDMENT_FLOOR_VOTE.search(motion)
                ):
                    classification = ["passage"]
                if "passage" in classification and not counts_for_passage(bill):
                    classification = []

                vote = VoteEvent(
                    motion_text=motion,
                    start_date=vote_date.strftime("%Y-%m-%d"),
                    classification=classification,
                    result=vote_result(
                        passed, yes_count, no_count, motion, bill, chamber
                    ),
                    chamber=chamber,
                    bill=bill,
                )
                vote.set_count("yes", yes_count)
                vote.set_count("no", no_count)
                vote.set_count("not voting", not_voting_count)
                vote.add_source(link)

                seen = set()
                for a in ayes:
                    if a in seen:
                        continue
                    vote.yes(a)
                    seen.add(a)
                for n in nos:
                    if n in seen:
                        continue
                    vote.no(n)
                    seen.add(n)
                for n in not_voting:
                    if n in seen:
                        continue
                    vote.vote("not voting", n)
                    seen.add(n)

                yield vote
