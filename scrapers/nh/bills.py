import urllib.parse
import re
import datetime as dt
from collections import defaultdict

import pytz
import requests

import lxml.html

from openstates.scrape import Scraper, Bill, VoteEvent as Vote
from classify_motion import classify_motion, needs_two_thirds, yes_is_against
from .actions import Categorizer

from .legacyBills import NHLegacyBillScraper

import feedparser


# OPEN-1612 (Ramon 2026-12-11): New Hampshire counts bills, constitutional amendments (CACR) and joint
# resolutions (HJR/SJR) only. Simple and concurrent resolutions have no force of law (House Rules), so their
# floor votes keep their vote but carry no passage label. The broker counts passage-labelled votes.
NH_UNLABELLED_PREFIXES = {"HR", "SR", "HCR", "SCR"}


def nh_motion_classification(bill_id, motion):
    """classify_motion("nh", ...) minus the passage label for a simple or concurrent resolution (HR, SR, HCR, SCR)."""
    classification = classify_motion("nh", motion)
    prefix = re.match(r"[A-Za-z]+", bill_id.strip())
    if prefix and prefix.group(0).upper() in NH_UNLABELLED_PREFIXES:
        return [c for c in classification if c != "passage"]
    return classification


def vote_result(motion, yeas, nays):
    """ "pass" or "fail" for one NH roll call.

    OPEN-1400: a motion in the nh block's two_thirds list (a veto override) passes only with
    two thirds of those voting, as ma does (SB 434's 165-140 failed). Anything else stays
    yeas > nays, as before.
    """
    if needs_two_thirds("nh", motion):
        return "pass" if yeas > 0 and yeas * 3 >= (yeas + nays) * 2 else "fail"
    return "pass" if yeas > nays else "fail"


body_code = {"lower": "H", "upper": "S"}
chamber_map = {
    "H": "lower",
    "S": "upper",
    "C": "legislature",
}
bill_type_map = {
    "B": "bill",
    "R": "resolution",
    "CR": "concurrent resolution",
    "JR": "joint resolution",
    "CO": "concurrent order",
    "A": "bill of address",
    # special session senate/house bill
    "SSSB": "bill",
    "SSHB": "bill",
}

extended_type_map = {
    "HB": "bill",
    "SB": "bill",
    "HCR": "concurrent resolution",
    "SCR": "concurrent resolution",
    "HR": "resolution",
    "SR": "resolutoin",
    "JR": "resolution",
    "HJR": "joint resolution",
    "SJR": "joint resolution",
    "HCO": "concurrent order",
    "SCO": "concurrent order",
    "CO": "concurrent order",
    "SSSB": "bill",
    "SSHB": "bill",
    "CACR": "constitutional amendment",
    "PET": "petition,",
}

# OPEN-1040: a per-bill page that answers 403 or drops the connection (prod probe 11-30, lsr=1166)
# costs that bill, not the run. Past this share of skipped bills the run fails loudly.
# 10% is the line: one bad page in a few dozen is the site's noise, more than one in ten
# means the site is refusing us (a block), and a "successful" run would be missing bills.
MAX_SKIPPED_BILL_SHARE = 0.10

# OPEN-1116: the shared client retries each failing request 3 times (10, 20, 40 s: about 70 s),
# so a site that refuses everything after its first 403 would take ~70 s per bill over 1,000+
# bills and the task would time out before the end-of-run check above is ever reached.
# This many skipped bills IN A ROW (a bill that succeeds resets the count) stops the run at once.
MAX_CONSECUTIVE_SKIPPED_BILLS = 5

VERSION_URL = "https://gc.nh.gov/legislation/%s/%s.html"
AMENDMENT_URL = "https://gc.nh.gov/legislation/amendments/%s.html"

# RollCallHistory.txt codes other than Yea/Nay
NON_VOTE_OPTIONS = {
    "Not Voting/Excused": "excused",
    "Not Voting/Not Excused": "absent",
    "Presiding": "not voting",
}


def extract_amendment_id(action):
    piece = re.findall(r"Amendment #(\d{4}-\d+[hs])", action)
    if piece:
        return piece[0]


class NHBillScraper(Scraper):
    cachebreaker = dt.datetime.now().strftime("%Y%d%d%H%I%s")
    categorizer = Categorizer()

    def scrape(self, chamber=None, session=None, scrape_from_web=None):
        est = pytz.timezone("America/New_York")
        time_est = dt.datetime.now(est)

        if time_est.hour > 6 and time_est.hour < 21:
            self.warning("NH bans scraping between 6am and 9pm. This may fail.")

        self.bill_fetch_attempts = 0
        self.skipped_bills = []
        self.consecutive_skips = 0
        self.last_skip_error = None
        self.abort_error = None

        chambers = [chamber] if chamber else ["upper", "lower"]
        for chamber in chambers:
            try:
                yield from self.scrape_chamber(chamber, session, scrape_from_web)
            except Exception as e:
                # the bulk-file steps after the abort are not per-bill, but if the site is
                # refusing us one of them can fail too: the clear abort error must win
                if self.abort_error:
                    raise self.abort_error from e
                raise
            # the bills read before the abort were yielded just above; now stop
            if self.abort_error:
                raise self.abort_error

        self.check_skipped_bills()

    def skip_bill(self, bill_id, error):
        """Log the bill id and count it; the caller drops the bill and goes on."""
        self.skipped_bills.append(bill_id)
        self.consecutive_skips += 1
        self.last_skip_error = error
        self.warning(f"Skipping bill {bill_id}: its page fetch failed: {error!r}")
        if self.consecutive_skips >= MAX_CONSECUTIVE_SKIPPED_BILLS:
            last = self.skipped_bills[-MAX_CONSECUTIVE_SKIPPED_BILLS:]
            self.abort_error = RuntimeError(
                f"NH stopped after {self.consecutive_skips} bills in a row were skipped "
                f"({', '.join(last)}); {len(self.skipped_bills)} skipped of "
                f"{self.bill_fetch_attempts} fetched so far. Last error: "
                f"{self.last_skip_error!r}. gc.nh.gov is refusing or dropping our requests; "
                "the remaining bills were not requested. The bills that were read are still "
                "written, but this run is not complete."
            )

    def bill_fetch_ok(self):
        """A bill's page came back: the run of consecutive skips is over."""
        self.consecutive_skips = 0

    def check_skipped_bills(self):
        """Report the count; fail loudly if too large a share of bills was skipped."""
        if not self.skipped_bills:
            return
        share = len(self.skipped_bills) / max(self.bill_fetch_attempts, 1)
        self.warning(
            f"NH skipped {len(self.skipped_bills)} of {self.bill_fetch_attempts} bills "
            f"({share:.0%}) after a failed page fetch: {', '.join(self.skipped_bills)}"
        )
        if share > MAX_SKIPPED_BILL_SHARE:
            raise RuntimeError(
                f"NH skipped {len(self.skipped_bills)} of {self.bill_fetch_attempts} bills "
                f"({share:.0%}), over the {MAX_SKIPPED_BILL_SHARE:.0%} limit: gc.nh.gov is "
                "refusing or dropping our requests. The bills that were read are still "
                "written, but this run is not complete."
            )

    def get_bill_page(self, version_id):
        """
        Fetch and parse the modern NH bill status page (billinfo.aspx).
        Returned lxml tree is reused by both version and sponsor scrapers to
        avoid double-fetching.
        """
        url = f"https://gc.nh.gov/bill_Status/billinfo.aspx?id={version_id}&inflect=2"
        response = self.get(url)
        return lxml.html.fromstring(response.content)

    def name_sponsors_from_status_page(
        self, bill, lsr, session, row_count, unnamed_employees
    ):
        """
        OPEN-1030: a carried-over bill has no billinfo page, so its sponsors come from
        LsrSponsors.txt, and a row whose employee id is missing from legislators.txt (a former
        member such as Vose, Cordelli, Bouchard) cannot be named and was dropped: the bill was
        one sponsor short of the legislature's page. The legacy bill_status page (the same
        bs2016 family as the docket page already fetched for these bills) lists every sponsor by
        name. Fail closed: the page replaces the roster-named list only when it names exactly as
        many sponsors as LsrSponsors.txt has rows for the bill, otherwise the roster-named
        sponsors stay as they are.
        """
        url = (
            "https://gc.nh.gov/bill_status/legacy/bs2016/bill_status.aspx"
            f"?lsr={lsr}&sy={session}&sortoption=&txtsessionyear={session}"
            f"&txtbillnumber={bill.identifier}"
        )
        try:
            content = self.get(
                url,
                allow_redirects=True,
                headers={
                    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
                },
            ).content
            page = lxml.html.fromstring(content)
        except (requests.exceptions.RequestException, lxml.etree.ParserError) as e:
            self.warning(
                f"{bill.identifier}: no sponsor names for unlisted employee ids "
                f"{unnamed_employees}: status page failed: {e!r}"
            )
            return
        sponsors = []
        for item in page.xpath("//ul[@class='sponsor-list']/li"):
            name_elem = item.xpath(
                "./*[self::a or self::span][not(@class='sponsor-meta')][1]"
            )
            name = " ".join(name_elem[0].text_content().split()) if name_elem else ""
            if name:
                sponsors.append((name, bool(item.xpath(".//strong[@class='prime']"))))
        if len(sponsors) != row_count:
            self.warning(
                f"{bill.identifier}: the status page names {len(sponsors)} sponsors but "
                f"LsrSponsors.txt has {row_count} rows; keeping the roster-named sponsors "
                f"(employee ids {unnamed_employees} unnamed)"
            )
            return
        bill.sponsorships = []
        for name, is_prime in sponsors:
            bill.add_sponsorship(
                classification="primary" if is_prime else "cosponsor",
                name=name,
                entity_type="person",
                primary=is_prime,
            )

    def billtext_introduced_pdf_url(self, bill, lsr, session):
        """
        OPEN-1774: the legislature's own address for a bill's Introduced text, built with no request.

        The bill page's version dropdown carries only opaque numeric ids (pdf.aspx?id=20456), and
        gc.nh.gov answers pdf.aspx with an empty 577-byte page, so the link behind our "Latest version"
        pill is dead. The docket page's `billText.aspx?sy=&v=HI|SI&id=<LSR><year>&txtFormat=pdf` serves the
        document (64 such documents are stored, 58 with text, from the OPEN-1734 bills). Only the Introduced version can be
        built safely: "HI"/"SI" is the chamber of origin, and the id is the bulk data's own id for the
        bill, used only when it has the shape the docket page's links show (the LSR without its leading
        zeros, then the session year; 231 of 241 stored 2026/2027 docket links have it, the other ten
        are 2027 bills). Anything else returns None and the bill keeps its pdf.aspx link alone.
        """
        file_id = self.versions_by_lsr.get(lsr)
        if not (file_id and lsr.isdigit()) or file_id != f"{int(lsr)}{session}":
            return None
        # pupa keeps the chamber as the bill's from_organization, the string '~{"classification": "lower"}'
        match = re.search(r'"classification":\s*"(\w+)"', bill.from_organization or "")
        body = match.group(1) if match else None
        origin = {"lower": "H", "upper": "S"}.get(body)
        if origin is None:
            return None
        return (
            "https://gc.nh.gov/bill_status/legacy/bs2016/"
            f"billText.aspx?sy={session}&v={origin}I&id={file_id}&txtFormat=pdf"
        )

    def latest_billtext_pdf_url(self, bill, lsr, session, bill_page):
        """
        OPEN-1774 (widening #703): the billText.aspx PDF address for a bill whose latest version is not
        "Introduced", taken from the docket page's LAST stage code (HI/HA/HP/SP/SA...), the
        stage codes exist only on the docket. One docket request for such a bill; none for an Introduced
        latest version (billtext_introduced_pdf_url covers it). The 140 chaptered / adopted-by-both-bodies
        versions have no code of their own: they get the last docket code too (Ramon, 2026-12-20).
        Never raises: a docket that fails to load or has no usable code is a warning and the bill is
        left as it is.
        """
        names = [
            o.text_content().strip()
            for o in bill_page.xpath(
                "//select[@name='ctl00$pageBody$ddlBillVersions']/option"
            )
            if o.xpath("./@value")[0].isdigit()
        ]
        if not names or names[-1] == "Introduced":
            return None
        try:
            docket_url, elems = self.get_docket_version_links(lsr, session)
            for elem in reversed(elems):
                query = urllib.parse.parse_qs(
                    urllib.parse.urlparse(elem.attrib["href"]).query
                )
                stage = (query.get("v") or [""])[0]
                file_id = (query.get("id") or [""])[0]
                if stage.upper() in ("", "HI", "SI", "CURRENT") or not file_id:
                    # no code of its own (the top "Bill Text" link, an amendment), or the
                    # Introduced text, which is not the latest version's
                    continue
                return (
                    "https://gc.nh.gov/bill_status/legacy/bs2016/"
                    f"billText.aspx?sy={session}&v={stage}&id={file_id}&txtFormat=pdf"
                )
            self.warning(
                f"OPEN-1774: no billText stage code after Introduced on {docket_url} for "
                f"{bill.identifier}, its latest version keeps the pdf.aspx link alone"
            )
        except Exception as e:
            self.warning(
                f"OPEN-1774: could not read the docket page for {bill.identifier}: {e!r}, "
                "its latest version keeps the pdf.aspx link alone"
            )
        return None

    def scrape_versions_from_web_2026(
        self, bill, bill_page, introduced_pdf_url=None, latest_pdf_url=None
    ):
        version_selector_options = bill_page.xpath(
            "//select[@name='ctl00$pageBody$ddlBillVersions']/option"
        )
        real_options = [
            o for o in version_selector_options if o.xpath("./@value")[0].isdigit()
        ]
        for option in version_selector_options:
            version_id_string = option.xpath("./@value")[0]
            version_name_string = option.text_content()
            try:
                int(version_id_string)
                # Parses as an integer, so this is a real ID and not a placeholder string like "Select version..."
                if introduced_pdf_url and version_name_string.strip() == "Introduced":
                    # OPEN-1774: first, so a reader that takes a version's first PDF gets the address
                    # that serves; the pdf.aspx link stays beside it, so the stored text still matches it.
                    bill.add_version_link(
                        note=version_name_string,
                        url=introduced_pdf_url,
                        media_type="application/pdf",
                        on_duplicate="ignore",
                    )
                if latest_pdf_url and option is real_options[-1]:
                    # OPEN-1774: the latest version's billText PDF first (the pill reads the first PDF)
                    bill.add_version_link(
                        note=version_name_string,
                        url=latest_pdf_url,
                        media_type="application/pdf",
                        on_duplicate="ignore",
                    )
                bill.add_version_link(
                    note=version_name_string,
                    url=f"https://gc.nh.gov/bill_Status/pdf.aspx?id={version_id_string}&q=billVersion",
                    media_type="application/pdf",
                    on_duplicate="ignore",
                )
            except ValueError:
                continue

    def get_docket_version_links(self, lsr, session):
        """
        Fetch the legacy bs2016 docket page and return (docket_url, its billText.aspx link elements).
        Shared by scrape_versions_from_docket and the OPEN-1774 latest-version link.
        """
        docket_url = self.docket_url(lsr, session)
        docket_content = None
        try_num = 1
        tries = 3
        # we have to be prepared to retry, because sometimes NH responds with a basically empty HTML response
        # (contains only some inline Javascript snippet)
        while try_num < tries and (
            docket_content is None or "<head></head>" in docket_content
        ):
            if try_num > 1:
                self.logger.info(f"Retrying fetch of docket page, try number {try_num}")
            docket_content = self.get(
                docket_url,
                allow_redirects=True,
                headers={
                    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
                },
            ).content.decode("utf-8")
            try_num += 1

        docket_page = lxml.html.fromstring(docket_content)
        # OPEN-1734: the live page's table is <table class="docket-table"> with no id; the
        # legacy layout used id="Table1". Accept either so a layout change cannot empty the list.
        version_elems = docket_page.xpath(
            "//table[@id='Table1' or contains(concat(' ', normalize-space(@class), ' '), ' docket-table ')]"
            "//a[contains(@href, 'billtext.aspx') or contains(@href, 'billText.aspx')]"
        )
        return docket_url, version_elems

    def scrape_versions_from_docket(self, bill, lsr, session):
        """
        Fetch version/document links from the legacy bs2016 docket page.

        Bills carried over from a prior session year keep that year's LSR
        prefix (e.g. "25-0059" while being scraped as part of the "2026"
        session) and so never appear in the current session's LsrsOnly.txt
        bulk-data dump, leaving versions_by_lsr with no numeric billinfo.aspx
        id for them. The docket page can be queried directly with just the
        LSR + session year, so it works as a fallback in that case.
        """
        docket_url, version_elems = self.get_docket_version_links(lsr, session)
        version_urls_seen = []
        for version_elem in version_elems:
            version_url = version_elem.attrib["href"]
            if version_url in version_urls_seen:
                # do not add duplicates
                continue
            else:
                version_urls_seen.append(version_url)
            version_text = version_elem.xpath(".//text()")[0]
            if "txtFormat=html" in version_url:
                # "normal" version (maybe always Introduced?)
                bill.add_version_link(
                    note=version_text,
                    url=f"https://gc.nh.gov/bill_status/legacy/bs2016/{version_url}",
                    media_type="text/html",
                )
                pdf_version_url = version_url.replace("txtFormat=html", "txtFormat=pdf")
                bill.add_version_link(
                    note=version_text,
                    url=f"https://gc.nh.gov/bill_status/legacy/bs2016/{pdf_version_url}",
                    media_type="application/pdf",
                )
            elif "txtFormat=amend" in version_url:
                # Amendment version
                # OPEN-1030: not a PDF. The site answers txtFormat=amend with an HTML page
                # ("A PDF is not on file for this bill - the text is shown below instead"),
                # so label it html; an application/pdf label made the archiver reject the bytes.
                bill.add_version_link(
                    note=f"Amendment: {version_text}",
                    url=f"https://gc.nh.gov/bill_status/legacy/bs2016/{version_url}",
                    media_type="text/html",
                )
            elif "v=HP" in version_url or "v=SP" in version_url:
                # This is the House Passed or Senate Passed version
                # pretty sure this is always HTML, but PDF is available
                bill.add_version_link(
                    note=version_text,
                    url=f"https://gc.nh.gov/bill_status/legacy/bs2016/{version_url}",
                    media_type="text/html",
                )
                pdf_version_url = f"{version_url}&txtFormat=pdf"
                bill.add_version_link(
                    note=version_text,
                    url=f"https://gc.nh.gov/bill_status/legacy/bs2016/{pdf_version_url}",
                    media_type="application/pdf",
                )
            else:
                self.logger.warning(
                    f"Found an unexpected version URL on {docket_url}, version URL: {version_url}"
                )

    def scrape_sponsors_from_bill_page(self, bill, bill_page):
        """
        Parse sponsors from a NH bill status page (billinfo.aspx).

        Sponsors live inside a div with id="dvSponosrs" (sic - misspelled in NH HTML).
        Each sponsor is an <a> whose title attribute contains the fully qualified
        name (e.g. "Rep. Michael Cahill (D)"). The prime sponsor is marked by
        leading "(Prime)" text inside the <a>.
        """
        sponsor_links = bill_page.xpath(
            "//div[@id='dvSponosrs']//a[contains(@class, 'Member')]"
        )
        added = 0
        for link in sponsor_links:
            # Prefer the title attribute; it has the clean "Rep./Sen. Name (Party)" form
            title_attr = link.get("title", "").strip()
            link_text = link.text_content().strip()

            is_primary = "(Prime)" in link_text
            # Link text is usually just the surname, minus "(Prime)" and party marker
            link_name = re.sub(r"\(Prime\)", "", link_text)
            link_name = re.sub(r"\s*\([A-Za-z]\)\s*$", "", link_name).strip()

            if title_attr:
                # Strip leading honorific ("Rep. " / "Sen. ") and any trailing
                # party marker like " (D)" / " (R)". NH's HTML is inconsistent
                # about casing on the party marker (occasionally " (r)"), so
                # match case-insensitively.
                name = re.sub(r"^(Rep\.|Sen\.)\s+", "", title_attr)
                name = re.sub(r"\s*\([A-Za-z]\)\s*$", "", name).strip()
                # NH single-quotes the title without escaping apostrophes
                # (title='Rep. Terri O'Rorke (D)'), so it parses as "Rep. Terri O"
                # and loses its party marker. Finish the name from the link text.
                head, apostrophe, tail = link_name.partition("'")
                if (
                    apostrophe
                    and not re.search(r"\([A-Za-z]\)$", title_attr)
                    and name.endswith(head)
                ):
                    name = f"{name}'{tail}"
            else:
                name = link_name

            if not name:
                continue

            classification = "primary" if is_primary else "cosponsor"
            bill.add_sponsorship(
                classification=classification,
                name=name,
                entity_type="person",
                primary=is_primary,
            )
            added += 1

        if added == 0:
            self.warning(f"No sponsors found on bill page for {bill.identifier}")

    def scrape_from_web(self, session):
        bills = {}

        url = f"https://gc.nh.gov/rssFeeds/rssQueryResults.aspx?&sortoption=&txtsessionyear={session}"
        feed = self.get(url).content
        feed = feedparser.parse(feed)

        for item in feed.entries:
            # Uncomment below to debug scrape of a specific bill
            # if "HB323" not in item["title"]:
            #     continue
            bill_type = self.extract_until_number(item.billnumber)
            bill_type = extended_type_map[bill_type]

            bill_id = item.billnumber
            lsr = item.lsrnumber
            # Pad lsr with zeroes so that it is a 4-character string
            # lsr value is a padding string in the bulk data documents that are parsed elsewhere, so needs to match
            lsr = lsr.zfill(4)

            bills[lsr] = Bill(
                legislative_session=session,
                chamber=chamber_map[item.billnumber[0:1]],
                identifier=bill_id,
                title=item.lsrtitle.replace("\n", ""),
                classification=bill_type,
            )

            if lsr not in self.versions_by_lsr:
                # Try to get the bill versions from the bill page
                # since no version was found in the bulk data (for unknown reason)
                self.bill_fetch_attempts += 1
                try:
                    self.scrape_versions_from_docket(bills[lsr], lsr, session)
                except requests.exceptions.RequestException as e:
                    self.skip_bill(bill_id, e)
                    del bills[lsr]
                    if self.abort_error:
                        break
                    continue
                self.bill_fetch_ok()

            if lsr in self.versions_by_lsr:
                version_id = self.versions_by_lsr[lsr]
                version_url = (
                    "https://gc.nh.gov/bill_status/legacy/bs2016/"
                    "billText.aspx?sy={}&id={}&txtFormat=html".format(
                        session, version_id
                    )
                )

                pdf_version_url = (
                    "https://gc.nh.gov/bill_status/legacy/bs2016/"
                    "billText.aspx?sy={}&id={}&txtFormat=pdf&v=current".format(
                        session, version_id
                    )
                )
                latest_version_name = "latest version"
                bills[lsr].add_version_link(
                    note=latest_version_name,
                    url=version_url,
                    media_type="text/html",
                )
                bills[lsr].add_version_link(
                    note=latest_version_name,
                    url=pdf_version_url,
                    media_type="application/pdf",
                )

                # Add the modern bill info page as a source and scrape sponsors
                # from it. The RSS/web branch previously did not scrape sponsors
                # at all.
                self.add_source(bills[lsr], lsr, session)
                try:
                    bill_page = self.get_bill_page(version_id)
                    self.scrape_sponsors_from_bill_page(bills[lsr], bill_page)
                except Exception as e:
                    self.warning(
                        f"Failed to scrape sponsors from bill page for {bill_id}: {e}"
                    )

            self.bills_by_id[bill_id] = bills[lsr]

        return bills

    # Deprecating this as of 2026-02-04 because a bunch of these links go to an error
    # "error: Index 0 is either negative or above rows count."
    # Instead PDF links are added using logic at the end of scrape_chamber
    def add_version(self, lsr: str, name: str):
        if lsr in self.versions_by_lsr:
            version_id = self.versions_by_lsr[lsr]
            version_url = (
                f"https://gc.nh.gov/lsr_search/billText.aspx?id={version_id}&type=4"
            )

            self.bills[lsr].add_version_link(
                note=name,
                url=version_url,
                media_type="text/html",
                on_duplicate="ignore",
            )

            # TODO: how do we find the correct ID from pdf versions? It's not in the bulk data.
            # version_url = (
            #     f"https://gc.nh.gov/bill_Status/pdf.aspx?id={version_id}&q=billVersion"
            # )
            # self.bills[lsr].add_version_link(
            #     note=name,
            #     url=version_url,
            #     media_type="application/pdf",
            #     on_duplicate="ignore",
            # )

    def scrape_chamber(self, chamber, session, scrape_from_web):
        if int(session) < 2017:
            legacy = NHLegacyBillScraper(self.metadata, self.datadir)
            yield from legacy.scrape(chamber, session)
            # This throws an error because object_count isn't being properly incremented,
            # even though it saves fine. So fake the output_names
            self.output_names = ["1"]
            return

        # bill basics
        self.bills = {}  # LSR->Bill
        self.bills_by_id = {}  # need a second table to attach votes
        self.versions_by_lsr = {}  # mapping of bill ID to lsr
        self.amendments_by_lsr = {}

        # pre load the mapping table of LSR -> version id
        self.scrape_version_ids()
        self.scrape_amendments()

        if scrape_from_web and self.bills == {}:
            self.info("Scraping from web.")
            self.bills = self.scrape_from_web(session)
        else:

            # Guardrail: NH's bulk data dump has been intermittently returning empty
            # files (e.g. LSRs.txt returning 0 bytes). Detect that upfront so the run
            # fails loudly rather than silently emitting an empty scrape.
            lsrs_content = self.get(
                f"https://gc.nh.gov/dynamicdatadump/LSRs.txt?x={self.cachebreaker}",
            ).content.decode("utf-8")
            # A healthy LSRs.txt is hundreds of KB. Anything under 1 KB is effectively empty.
            if len(lsrs_content.strip()) < 1024:
                raise RuntimeError(
                    "NH LSRs.txt bulk-data file is empty or truncated "
                    f"({len(lsrs_content)} bytes). NH's /dynamicdatadump/ endpoint "
                    "appears to be degraded. Rerun later or fall back to "
                    "scrape_from_web=True."
                )

            last_line = []
            for line in lsrs_content.split("\n"):
                # the first line in the file can contain a unicode zero width character \\ufeff
                # maybe found in other lines? so just replace universally
                line = line.replace("\ufeff", "")
                line = line.split("|")
                if len(line) < 1:
                    continue

                if len(line) < 36:
                    if len(last_line + line[1:]) == 36:
                        # combine two lines for processing
                        # (skip an empty entry at beginning of second line)
                        line = last_line + line
                        self.warning("used bad line")
                    else:
                        # skip this line, maybe we'll use it later
                        self.warning("bad line: %s" % "|".join(line))
                        last_line = line
                        continue
                session_yr = line[0]
                lsr = line[1]
                title = line[2]
                body = line[3]
                # type_num = line[4]
                expanded_bill_id = line[9]
                bill_id = line[10]

                if (
                    body == body_code[chamber]
                    and session_yr == session
                    and expanded_bill_id != ""
                ):
                    if expanded_bill_id.startswith("CACR"):
                        bill_type = "constitutional amendment"
                    elif expanded_bill_id.startswith("PET"):
                        bill_type = "petition"
                    elif expanded_bill_id.startswith("AR") and bill_id.startswith(
                        "CACR"
                    ):
                        bill_type = "constitutional amendment"
                    elif expanded_bill_id.startswith(
                        "SSSB"
                    ) or expanded_bill_id.startswith("SSHB"):
                        # special session house/senate bills
                        bill_type = "bill"
                    else:
                        bill_type = bill_type_map[expanded_bill_id.split(" ")[0][1:]]

                    if title.startswith("("):
                        title = title.split(")", 1)[1].strip()

                    self.bills[lsr] = Bill(
                        legislative_session=session,
                        chamber=chamber,
                        identifier=bill_id,
                        title=title,
                        classification=bill_type,
                    )

                    self.bills[lsr].extras["LSR"] = lsr

                    # if lsr in self.amendments_by_lsr:
                    #     self.add_version(lsr, "latest version from amend")

                    self.bills_by_id[bill_id] = self.bills[lsr]

                    # Enrich from the modern billinfo.aspx page: fetch once,
                    # reuse the parsed tree for both versions and sponsors.
                    # The bulk-data legislators.txt was removed from NH's
                    # /dynamicdatadump/ index in 2026, so the per-bill HTML
                    # page is currently the only reliable sponsor source.
                    self.bill_fetch_attempts += 1
                    try:
                        self.enrich_bill(lsr, bill_id, session)
                    except requests.exceptions.RequestException as e:
                        # a 403 or a dropped connection on this bill's page (the shared
                        # client has already retried): drop the bill so the vote, sponsor
                        # and action loops below pass over it, and go on
                        self.skip_bill(bill_id, e)
                        del self.bills[lsr]
                        self.bills_by_id.pop(bill_id, None)
                        if self.abort_error:
                            # stop asking: the bills read so far are yielded below
                            break
                    else:
                        self.bill_fetch_ok()

        # load legislators
        self.legislators = {}
        for line in (
            self.get(
                "https://gc.nh.gov/dynamicdatadump/legislators.txt?x={}".format(
                    self.cachebreaker
                ),
            )
            .content.decode("utf-8")
            .split("\n")
        ):
            if len(line) < 2:
                continue

            line = line.split("|")
            employee_num = line[0].replace("\ufeff", "")

            # first, last, middle
            if len(line) > 2:
                name = "%s %s %s" % (line[2], line[3], line[1])
            else:
                name = "%s %s" % (line[2], line[1])

            self.legislators[employee_num] = {"name": name, "seat": line[5]}
            # body = line[4]

        # sponsors
        #
        # The billinfo.aspx HTML page (scraped above via
        # scrape_sponsors_from_bill_page) is the primary source of truth for
        # sponsors as of 2026: it is more consistent than the bulk-data path,
        # doesn't require an employee_id -> name lookup (which fails whenever
        # NH's legislators.txt is stale or missing IDs), and matches what NH
        # publicly shows on the bill page.
        #
        # The bulk-data LsrSponsors.txt path is kept as a fallback for bills
        # whose HTML page happened to have no sponsors listed (e.g. very new
        # bills, or a transient page render issue). It is intentionally SKIPPED
        # for any bill that already has sponsors, to avoid adding duplicate
        # sponsor entries under slightly-different name spellings.
        #
        # Which bills the page gave sponsors for is decided ONCE, here, before the
        # loop: checking self.bills[lsr].sponsorships inside the loop also saw the
        # sponsor the loop had just added and skipped every row after a bill's
        # first one (OPEN-1602).
        bills_with_page_sponsors = {
            lsr for lsr, bill in self.bills.items() if bill.sponsorships
        }
        # OPEN-1030 (roster gap): employee ids of LsrSponsors.txt rows that legislators.txt
        # cannot name (former members), per fallback bill, and every bill's row count
        unnamed_ids = {}
        sponsor_rows = {}
        for line in (
            self.get(
                f"https://gc.nh.gov/dynamicdatadump/LsrSponsors.txt?x={self.cachebreaker}",
            )
            .content.decode("utf-8")
            .split("\n")
        ):
            if len(line) < 1:
                continue

            session_yr, lsr, _seq, employee, primary = line.strip().split("|")
            lsr = lsr.zfill(4)
            if session_yr == session and lsr in self.bills:
                # Always try to attach the NH "seat" code from the legislators
                # table, regardless of whether we're adding the sponsorship
                # itself: it's useful metadata for downstream consumers.
                if employee in self.legislators:
                    self.bills[lsr].extras["_code"] = self.legislators[employee]["seat"]

                # Skip the fallback add if the HTML-page scrape already
                # populated sponsors for this bill.
                if lsr in bills_with_page_sponsors:
                    continue
                sponsor_rows[lsr] = sponsor_rows.get(lsr, 0) + 1

                sp_type = "primary" if primary == "1" else "cosponsor"
                try:
                    # Removes extra spaces in names
                    sponsor_name = self.legislators[employee]["name"].strip()
                    sponsor_name = " ".join(sponsor_name.split())
                    self.bills[lsr].add_sponsorship(
                        classification=sp_type,
                        name=sponsor_name,
                        entity_type="person",
                        primary=True if sp_type == "primary" else False,
                    )
                except KeyError:
                    self.warning("Error, can't find person %s" % employee)
                    unnamed_ids.setdefault(lsr, []).append(employee)

        for lsr, employees in unnamed_ids.items():
            self.name_sponsors_from_status_page(
                self.bills[lsr], lsr, session, sponsor_rows[lsr], employees
            )

        # actions
        action_lines = (
            self.get(
                f"https://gc.nh.gov/dynamicdatadump/Docket.txt?x={self.cachebreaker}",
            )
            .content.decode("utf-8")
            .split("\n")
        )
        for line in action_lines:
            if len(line) < 1:
                continue
            # a few blank/irregular lines, irritating
            if "|" not in line:
                continue

            (session_yr, lsr, timestamp, bill_id, body, action, _) = line.split("|")

            if session_yr == session and lsr in self.bills:
                actor = "lower" if body == "H" else "upper"
                time = dt.datetime.strptime(timestamp, "%m/%d/%Y %H:%M:%S %p")
                action = action.strip()
                action_attr = self.categorizer.categorize(action)
                classification = action_attr["classification"]

                self.bills[lsr].add_action(
                    chamber=actor,
                    description=action,
                    date=time.strftime("%Y-%m-%d"),
                    classification=classification,
                )
                # todo: how do we build the new urls?
                # amendment_id = extract_amendment_id(action)
                # if amendment_id:
                #     self.bills[lsr].add_document_link(
                #         note="amendment %s" % amendment_id,
                #         url=AMENDMENT_URL % amendment_id,
                #         on_duplicate="ignore",
                #     )

        yield from self.scrape_votes(session)

        # save all bills
        for bill in self.bills:
            yield self.bills[bill]

    def enrich_bill(self, lsr, bill_id, session):
        if lsr in self.versions_by_lsr:
            version_id = self.versions_by_lsr[lsr]
            self.add_source(self.bills[lsr], lsr, session)
            bill_page = self.get_bill_page(version_id)
            self.scrape_versions_from_web_2026(
                self.bills[lsr],
                bill_page,
                self.billtext_introduced_pdf_url(self.bills[lsr], lsr, session),
                self.latest_billtext_pdf_url(self.bills[lsr], lsr, session, bill_page),
            )
            self.scrape_sponsors_from_bill_page(self.bills[lsr], bill_page)
        else:
            self.warning(f"Missing version_id for {bill_id}, can't build bill page")
            self.add_source(self.bills[lsr], lsr, session)
            # Bill's LSR is missing from the bulk-data dump (e.g. a
            # carryover bill from a prior session year) — fall back
            # to the docket page, which can be queried by LSR + session
            # year directly, to still capture version/document links.
            self.scrape_versions_from_docket(self.bills[lsr], lsr, session)

    def docket_url(self, lsr, session):
        return (
            "https://gc.nh.gov/bill_status/legacy/bs2016/bill_docket.aspx"
            f"?lsr={lsr}&sy={session}&sortoption=&txtsessionyear={session}"
        )

    def add_source(self, bill: Bill, lsr: str, session: str):
        """
        OPEN-1030: the stored source is the LSR docket page, the address the legislature's own
        results list links every bill to. The billinfo.aspx?id= address this used to store opens an
        empty page for 2026 bills (and the generic advanced.aspx fallback is only a search form).
        """
        bill.add_source(self.docket_url(lsr, session))

    def scrape_version_ids(self):

        for line in (
            self.get(
                "https://gc.nh.gov/dynamicdatadump/LsrsOnly.txt?x={}".format(
                    self.cachebreaker
                ),
            )
            .content.decode("utf-8")
            .split("\n")
        ):
            if len(line) < 1:
                continue
            # a few blank/irregular lines, irritating
            if "|" not in line:
                continue

            line = line.split("|")
            file_id = line[2]
            lsr = line[0].split("-")
            lsr = lsr[1]
            self.versions_by_lsr[lsr] = file_id

    def scrape_amendments(self):
        for line in (
            self.get(
                "https://gc.nh.gov/dynamicdatadump/Docket.txt?x={}".format(
                    self.cachebreaker
                ),
            )
            .content.decode("utf-8")
            .split("\n")
        ):
            if len(line) < 1:
                continue
            # a few blank/irregular lines, irritating
            if "|" not in line:
                continue

            line = line.split("|")
            lsr = line[1]

            amendment_regex = re.compile(r"Amendment # (\d{4}-\d+\w)", re.IGNORECASE)

            for match in amendment_regex.finditer(line[5]):
                self.amendments_by_lsr[lsr] = match.group(1)

    def scrape_votes(self, session):
        votes = {}
        other_counts = defaultdict(int)
        last_line = []
        vote_url = f"https://gc.nh.gov/dynamicdatadump/RollCallSummary.txt?x={self.cachebreaker}"

        # legislators.txt omits some members (current and past),
        # so their roll call rows would be dropped. This page names every
        # current and past member by the member id in RollCallHistory.txt.
        member_names = {}
        members_page = lxml.html.fromstring(
            self.get("https://gc.nh.gov/bill_Status/byAnyMember.aspx").content
        )
        for option in members_page.xpath(
            "//select[@name='ctl00$pageBody$lstMembers']/option"
        ):
            match = re.match(r"(?:Rep|Sen)\. (.+?), (.+?)\(", option.text_content())
            if match:
                member_names[option.get("value")] = f"{match[2]} {match[1]}"
        lines = self.get(vote_url).content.decode("utf-8").splitlines()

        for line in lines:

            if len(line) < 2:
                continue

            if line.strip() == "":
                continue

            line = line.split("|")
            if len(line) < 14:
                if len(last_line + line[1:]) == 14:
                    line = last_line
                    self.warning("used bad vote line")
                else:
                    last_line = line
                    self.warning("bad vote line %s" % "|".join(line))
            session_yr = line[0].replace("\xef\xbb\xbf", "")
            body = line[1]
            vote_num = line[2]
            timestamp = line[3]
            bill_id = line[4].strip()
            yeas = int(line[5])
            nays = int(line[6])
            # present = int(line[7])
            # absent = int(line[8])
            motion = line[11].strip() or "[not available]"

            if session_yr == session and bill_id in self.bills_by_id:
                actor = "lower" if body == "H" else "upper"
                time = dt.datetime.strptime(timestamp, "%m/%d/%Y %I:%M:%S %p")
                time = pytz.timezone("America/New_York").localize(time).isoformat()
                # Senate rows are dated at midnight; the roll call number is what
                # tells two same-day roll calls on one motion apart. The last
                # column is when the roll was recorded, not when it was taken.
                vote = Vote(
                    chamber=actor,
                    identifier=vote_num,
                    start_date=time,
                    motion_text=motion,
                    result=vote_result(motion, yeas, nays),
                    # OPEN-1399: the nh block of config/motion_classification.yaml decides; an
                    # amendment, tabling or interim study vote is no longer "passage"
                    classification=nh_motion_classification(bill_id, motion),
                    bill=self.bills_by_id[bill_id],
                )
                # a YES on "Inexpedient to Legislate" is a vote against the bill (BROKER-564)
                if yes_is_against("nh", motion):
                    vote.extras["ddp_yes_is_against"] = True
                vote.set_count("yes", yeas)
                vote.set_count("no", nays)
                vote.add_source(vote_url)
                vote.dedupe_key = session_yr + body + vote_num  # unique ID for vote
                votes[body + vote_num] = vote

        for line in (
            self.get(
                f"https://gc.nh.gov/dynamicdatadump/RollCallHistory.txt?x={self.cachebreaker}",
            )
            .content.decode("utf-8")
            .splitlines()
        ):
            if len(line) < 2:
                continue

            # 2016|H|2|330795||Yea|
            # 2012    | H   | 2    | 330795  | 964 |  HB309  | Yea | 1/4/2012 8:27:03 PM
            try:
                (
                    session_yr,
                    body,
                    v_num,
                    member,
                    employee,
                    bill_id,
                    vote,
                    date,
                ) = line.split("|")
            except ValueError:
                # not enough keys in the split
                self.warning(f"Skipping {line}, didn't have all needed data for vote")
                continue
            if not bill_id:
                continue

            if session_yr == session and bill_id.strip() in self.bills_by_id:
                if employee in self.legislators:
                    leg = " ".join(self.legislators[employee]["name"].split())
                elif member in member_names:
                    leg = " ".join(member_names[member].split())
                else:
                    self.warning(f"Error, can't find person {employee}")
                    continue

                vote = vote.strip()
                if body + v_num not in votes:
                    self.warning("Skipping processing this vote:")
                    self.warning("Bad ID: %s" % (body + v_num))
                    continue
                # code = self.legislators[employee]['seat']

                if vote == "Yea":
                    votes[body + v_num].yes(leg)
                elif vote == "Nay":
                    votes[body + v_num].no(leg)
                else:
                    # "Presiding" is the chair, who is present but doesn't vote;
                    # keep it apart from the two kinds of absence
                    option = NON_VOTE_OPTIONS.get(vote, "other")
                    votes[body + v_num].vote(option, leg)
                    # hack-ish, but will keep the vote count sync'd
                    other_counts[body + v_num, option] += 1
                    votes[body + v_num].set_count(
                        option, other_counts[body + v_num, option]
                    )
        for vote in votes.values():
            yield vote

    def extract_until_number(self, text_string: str) -> str:
        """
        Extracts characters from a string until the first number is encountered.
        """
        match = re.match(r"^[^0-9]*", text_string)
        if match:
            return match.group(0)
        return ""
