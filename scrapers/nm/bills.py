import os
import re
import time
import random
import csv
import zipfile
import subprocess
from datetime import datetime, timedelta
from urllib.parse import unquote, urljoin, urlparse

import lxml.html
import lxml.etree

from openstates.exceptions import EmptyScrape
from openstates.scrape import Scraper, Bill


def session_slug(session):
    if session == "2022S3":
        return "22 Special"
    elif session == "2024S1":
        return "24 Special"
    elif session == "2025S1":
        return "25 Special"
    elif session == "2025S2":
        return "25 Special2"
    session_type = "Special" if "s" in session.lower() else "Regular"
    check_for_special_session_number = re.search(r"\d{2}S(\d)", session)
    if check_for_special_session_number is None:
        return "{}%20{}".format(session[2:4], session_type)
    return "{}%20{}{}".format(
        session[2:4], session_type, check_for_special_session_number.group(1)
    )


def bill_identifier(row):
    """Our identifier for a Legislation row: chamber, type and number, no spaces ("HB2", "HJR1"). The database's own BillID
    leaves the type out for bills ("H     2")."""
    return "{}{}{}".format(row["Chamber"], row["LegType"], row["LegNo"]).replace(
        " ", ""
    )


def url_session_slug(session):
    specials = {"2025S1": "25s", "2025S2": "25s2"}
    return specials.get(session, session[2:])


# OPEN-1817: pause before each bill-page request, in seconds, drawn at random between the two (the convention of the other
# state scrapers here: DE's min/max_seconds, FL's add_random_delay(5, 10)). 8 to 20 is deliberately conservative, about 14 s
# on average; nothing measured sets it. Env-configurable so it can be tuned without a rebuild.
NM_PAGE_DELAY_MIN_SECONDS = float(os.environ.get("NM_PAGE_DELAY_MIN_SECONDS", 8))
NM_PAGE_DELAY_MAX_SECONDS = float(os.environ.get("NM_PAGE_DELAY_MAX_SECONDS", 20))


def page_dates_mode():
    """OPEN-1817: what the scraper does with the bill pages. NM_SCRAPE_PAGE_DATES unset or 1 = "on" (read each bill's page once,
    paced). 0, false, no or off = "off" (no page request; a rescrape can be rehearsed). "dry" = list the pages it would read
    in `planned_pages` and log the count, without requesting any of them."""
    value = os.environ.get("NM_SCRAPE_PAGE_DATES", "1").strip().lower()
    if value in ("0", "false", "no", "off"):
        return "off"
    return "dry" if value == "dry" else "on"


def page_dates_enabled():
    return page_dates_mode() != "off"


def _link_key(url):
    """One comparable form of a document link: its decoded, lower-cased path (the page writes "/Sessions/26%20Regular/..."
    and the directory listing builds "https://www.nmlegis.gov/Sessions/26%20Regular/...")."""
    return unquote(urlparse(url).path).lower()


def _sibling_dates(dates):
    """OPEN-1821: {link path without its extension: ISO date} for the dated links of one page, so a format the page shows no
    date for (the HTML beside a dated PDF) can take the date of another format of the same document. A document whose
    formats print different dates is left out (never guessed)."""
    siblings = {}
    conflicting = set()
    for key, iso in dates.items():
        stem = os.path.splitext(key)[0]
        if siblings.setdefault(stem, iso) != iso:
            conflicting.add(stem)
    for stem in conflicting:
        del siblings[stem]
    return siblings


def parse_page_dates(html, page_url):
    """OPEN-1817: {link path: ISO date} for every link on a bill page that shows a date badge ("2/14/26") beside it.

    A link with no badge, or one that is not a plain M/D/YY date, is left out (never guessed). A path the page shows twice
    with different dates is left out too."""
    doc = lxml.html.fromstring(html)
    dates = {}
    ambiguous = set()
    for link in doc.xpath("//a[@href]"):
        badges = link.xpath(".//span[contains(concat(' ', @class, ' '), ' badge ')]")
        if not badges:
            continue
        text = " ".join("".join(badges[0].itertext()).split())
        if not re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2}", text):
            continue
        try:
            iso = datetime.strptime(text, "%m/%d/%y").date().isoformat()
        except ValueError:
            continue
        key = _link_key(urljoin(page_url, link.get("href")))
        if key in dates and dates[key] != iso:
            ambiguous.add(key)
        dates[key] = iso
    for key in ambiguous:
        del dates[key]
    return dates


class NMBillScraper(Scraper):
    def _version_date(self, bill, url):
        """OPEN-1817: the date the bill page prints beside the version link `url`, as ISO YYYY-MM-DD, or "" when there is
        none. The listing directories carry no date, so the page is read once per bill (the first time one of its versions
        needs a date), after a random NM_PAGE_DELAY_MIN/MAX_SECONDS pause (8 to 20 s by default) on top of the scraper's own
        `get` pacing. NM_SCRAPE_PAGE_DATES=dry only records the page in `planned_pages`. A page that fails to load or parse never fails the scrape: it is
        logged and that bill's versions get no date."""
        if not page_dates_enabled() or not bill.sources:
            return ""
        page_url = bill.sources[0]["url"]
        cache = self.__dict__.setdefault("_page_dates", {})
        if page_url not in cache and page_dates_mode() == "dry":
            self.__dict__.setdefault("planned_pages", []).append(page_url)
            cache[page_url] = {}
        if page_url not in cache:
            try:
                time.sleep(
                    random.uniform(NM_PAGE_DELAY_MIN_SECONDS, NM_PAGE_DELAY_MAX_SECONDS)
                )
                cache[page_url] = parse_page_dates(self.get(page_url).text, page_url)
            except Exception as exc:
                self.warning(
                    "no version dates for {}: bill page {} not read ({}: {})".format(
                        bill.identifier, page_url, type(exc).__name__, exc
                    )
                )
                cache[page_url] = {}
        dates = cache[page_url]
        key = _link_key(url)
        if key in dates:
            return dates[key]
        # OPEN-1821: no date of its own; the date printed beside another format of the same document (same path, other
        # extension). The scrape library merges a version's links only when their dates match, so without this the PDF and
        # the HTML of one version become two versions.
        siblings = cache.setdefault(page_url + "#siblings", _sibling_dates(dates))
        return siblings.get(os.path.splitext(key)[0], "")

    def _init_mdb(self, session):
        # NM retired anonymous FTP. www.nmlegis.gov now resolves to AWS
        # anycast addresses (3.33.166.71 / 13.248.161.41): a TCP connect to
        # port 21 still SUCCEEDS at the accelerator edge and then hangs
        # forever, because nothing is listening behind it. "Port 21 is open"
        # is not evidence the service exists.
        #
        # The directory moved under the session tree, over HTTPS. NM's own
        # Downloads page proves it: its "Downloads- FTP" menu item now links
        # to https://www.nmlegis.gov/Sessions/<slug>/ and the old /other/
        # returns 404 at the site root while /Sessions/<slug>/other/ serves
        # the same LegInfo zips.
        base = "https://www.nmlegis.gov/Sessions/{}/other/".format(
            session_slug(session)
        )
        fname = "LegInfo{}".format(session[2:])
        # The IIS HTTPS listing renders dates as "4/29/2026 12:26 PM" -
        # M/D/YYYY, one space before AM/PM. The FTP listing this replaces
        # used "04-29-26  12:26PM" - zero-padded, two spaces, no space before
        # the meridiem. Reusing the old pattern silently matches nothing and
        # raises "contains no matching files", which reads like the file is
        # gone rather than like the format changed.
        fname_re = (
            r"(\d{{1,2}}/\d{{1,2}}/\d{{4}} +\d{{1,2}}:\d{{2}} ?(?:AM|PM)) +\d+ +"
            "({fname}.*?zip)".format(fname=fname)
        )

        # use listing to get latest modified LegInfo zip
        listing = self.get(base).text
        # The FTP listing was plain text; the IIS one wraps each name in an
        # anchor. Strip tags so the size/name columns sit adjacent again.
        listing = re.sub(r"<[^>]+>", " ", listing)
        matches = re.findall(fname_re, listing)
        matches = sorted(
            [
                (
                    datetime.strptime(
                        re.sub(r"\s+", " ", date).strip(), "%m/%d/%Y %I:%M %p"
                    ),
                    filename,
                )
                for date, filename in matches
            ]
        )
        if not matches:
            raise ValueError("{} contains no matching files.".format(base))

        remote_file = base + matches[-1][1]

        # all of the data is in this Access DB, download & retrieve it
        # for specials, zip file is 21S2 but included mbd is 21s2
        mdbfile = "{}.accdb".format(fname)

        # if a new mdbfile or it has changed
        if getattr(self, "mdbfile", None) != mdbfile:
            self.mdbfile = mdbfile
            fname, resp = self.urlretrieve(remote_file)
            zf = zipfile.ZipFile(fname)
            zf.extract(self.mdbfile)
            os.remove(fname)

    def access_to_csv(self, table):
        """using mdbtools, read access tables as CSV"""
        commands = ["mdb-export", self.mdbfile, table]
        try:
            pipe = subprocess.Popen(
                commands, stdout=subprocess.PIPE, close_fds=True
            ).stdout
            csvfile = csv.DictReader([line.decode("utf8") for line in pipe.readlines()])
            return csvfile
        except OSError:
            self.warning("Failed to read mdb file. Have you installed " "'mdbtools' ?")
            raise

    # OPEN-1820: the runners append start=<watermark> on every run after the first (the collector's value is already the
    # previous run minus its margin of days). The LegInfo file this scraper downloads anyway gives every bill's actions, each
    # dated by EntryDate (a day), so a run given start= emits only the bills whose newest action is on or after the day before
    # start= (the day before, because start= is UTC and the days are not) and never requests the page of any other bill.
    # No start= (the first run, a full walk) emits every bill, as before.
    def scrape(self, chamber=None, session=None, start=None):
        chambers = [chamber] if chamber else ["upper", "lower"]
        cutoff = self.start_cutoff(start)
        counts = {"listed": 0, "kept": 0}

        for chamber in chambers:
            yield from self.scrape_chamber(chamber, session, cutoff, counts)
        # nothing changed since the watermark is a real answer, not a broken scrape
        if cutoff and counts["listed"] and not counts["kept"]:
            self.info("NM OPEN-1820: no bill has an action since %s", cutoff)
            raise EmptyScrape

    def start_cutoff(self, start):
        """The first day whose bills an incremental run emits, or None (a full walk) without start= or when it is not a
        date."""
        if not start:
            return None
        try:
            return datetime.strptime(
                start[:19], "%Y-%m-%dT%H:%M:%S"
            ).date() - timedelta(days=1)
        except ValueError:
            self.warning("NM OPEN-1820: invalid start=%r, doing a full walk", start)
            return None

    @staticmethod
    def changed_since(bill, cutoff):
        """False only for a bill whose newest action day is before `cutoff`. A bill with no actions, or whose action dates
        cannot be read, is kept: a bill we cannot place in time must not be skipped."""
        days = []
        for action in bill.actions:
            try:
                days.append(
                    datetime.strptime(str(action["date"])[:10], "%Y-%m-%d").date()
                )
            except (KeyError, TypeError, ValueError):
                return True
        return not days or max(days) >= cutoff

    def scrape_chamber(self, chamber, session, cutoff=None, counts=None):
        chamber_letter = "S" if chamber == "upper" else "H"
        bill_type_map = {
            "B": "bill",
            "CR": "concurrent resolution",
            "JM": "joint memorial",
            "JR": "joint resolution",
            "M": "memorial",
            "R": "resolution",
        }

        # used for faking sources
        session_year = session[2:]

        self._init_mdb(session)

        """
        read in sponsor & subject mappings
        McSorley resigned so they removed him from the API
        but he is still attached to some bills
        Gonzales switched from being in the House to the Senate
        but was still showing as a sponsor
        SMAEM appears to be a data error, Maestras is the sponsor for those bills.
        """
        sponsor_map = {
            "SMCSO": "Cisco McSorley",
            "SGONZ": "Roberto J. Gonzales",
            "SMAEM": "Maestas, Antonio",
        }
        for sponsor in self.access_to_csv("tblSponsors"):
            sponsor_map[sponsor["SponsorCode"]] = sponsor["FullName"]

        subject_map = {}
        for subject in self.access_to_csv("TblSubjects"):
            subject_map[subject["SubjectCode"]] = subject["Subject"]

        # get all bills into this dict, fill in action/docs before saving
        bills = {}
        for data in [
            row
            for row in self.access_to_csv("Legislation")
            if row["BillID"].startswith(chamber_letter)
        ]:
            # use their BillID for the key but build our own for storage
            bill_key = data["BillID"].replace(" ", "")

            # remove spaces for consistency
            bill_id = bill_identifier(data)
            bill_type = bill_type_map[data["LegType"]]
            bills[bill_key] = bill = Bill(
                bill_id,
                legislative_session=session,
                chamber=chamber,
                title=data["Title"],
                classification=bill_type,
            )

            # fake a source
            data["SessionYear"] = session_year
            data.update(
                {
                    x: data[x].strip()
                    for x in ["Chamber", "LegType", "LegNo", "SessionYear"]
                }
            )

            session_year = url_session_slug(session)
            bill.add_source(
                "https://www.nmlegis.gov/Legislation/Legislation?chamber="
                "{Chamber}&legType={LegType}&legNo={LegNo}"
                "&year={SessionYear}".format(**data)
            )
            bill.add_sponsorship(
                sponsor_map[data["SponsorCode"]],
                classification="primary",
                entity_type="person",
                primary=True,
            )
            for sponsor_code in [
                "SponsorCode2",
                "SponsorCode3",
                "SponsorCode4",
                "SponsorCode5",
            ]:
                if data[sponsor_code] and data[sponsor_code] not in ("NONE", "X", ""):
                    bill.add_sponsorship(
                        sponsor_map[data[sponsor_code]],
                        classification="primary",
                        entity_type="person",
                        primary=True,
                    )

            # maybe use data['emergency'] data['passed'] data['signed'] as well
            for subject_code in ["SubjectCode1", "SubjectCode2", "SubjectCode3"]:
                if data[subject_code]:
                    bill.add_subject(subject_map[data[subject_code]])

        # bills and actions come from other tables
        self.scrape_actions(chamber_letter, bills)
        if cutoff:
            # before the documents and the page reads: a dropped bill costs no request and is never emitted (emitted without
            # its page, its versions would carry no date and look changed)
            listed = len(bills)
            bills = {
                key: bill
                for key, bill in bills.items()
                if self.changed_since(bill, cutoff)
            }
            if counts is not None:
                counts["listed"] += listed
                counts["kept"] += len(bills)
            self.info(
                "NM OPEN-1820: {} of {} {} bills have an action on or after {}".format(
                    len(bills), listed, chamber, cutoff
                )
            )
        self.scrape_documents(session, "bills", chamber, bills)
        self.scrape_documents(session, "resolutions", chamber, bills)
        self.scrape_documents(session, "memorials", chamber, bills)
        self.check_other_documents(session, chamber, bills)

        if page_dates_mode() == "dry":
            planned = self.__dict__.get("planned_pages", [])
            self.info(
                "NM_SCRAPE_PAGE_DATES=dry: {} bill pages would be read, about {:.0f} minutes at {}-{} s between requests".format(
                    len(planned),
                    len(planned)
                    * (NM_PAGE_DELAY_MIN_SECONDS + NM_PAGE_DELAY_MAX_SECONDS)
                    / 2
                    / 60,
                    NM_PAGE_DELAY_MIN_SECONDS,
                    NM_PAGE_DELAY_MAX_SECONDS,
                )
            )

        yield from bills.values()

    def check_other_documents(self, session, chamber, bills):
        """check for documents that reside in their own directory"""

        s_slug = session_slug(session)
        firs_url = "https://www.nmlegis.gov/Sessions/{}/firs/".format(s_slug)
        lesc_url = "https://www.nmlegis.gov/Sessions/{}/LESCAnalysis/".format(s_slug)
        final_url = "https://www.nmlegis.gov/Sessions/{}/final/".format(s_slug)
        amd_url = "https://www.nmlegis.gov/Sessions/{}/Amendments_In_Context/".format(
            s_slug
        )

        # go through all of the links on these pages and add them to the
        # appropriate bills
        def check_docs(url, doc_type):
            html = self.get(url).text
            doc = lxml.html.fromstring(html)

            for fname in doc.xpath("//a/text()"):
                # split filename into bill_id format
                match = re.match(r"([A-Z]+)0*(\d{1,4})", fname)
                if match:
                    bill_type, bill_num = match.groups()
                    mimetype = (
                        "application/pdf"
                        if fname.lower().endswith("pdf")
                        else "text/html"
                    )

                    if (chamber == "upper" and bill_type[0] == "S") or (
                        chamber == "lower" and bill_type[0] == "H"
                    ):
                        bill_id = bill_type.replace("B", "") + bill_num
                        try:
                            bill = bills[bill_id]
                        except KeyError:
                            self.warning("document for unknown bill {}".format(fname))
                        else:
                            if doc_type == "Final Version":
                                bill.add_version_link(
                                    "Final Version",
                                    url + fname,
                                    date=self._version_date(bill, url + fname),
                                    media_type=mimetype,
                                )
                            elif doc_type == "Amendments in Context":
                                bill.add_version_link(
                                    doc_type,
                                    url + fname,
                                    date=self._version_date(bill, url + fname),
                                    media_type=mimetype,
                                )
                            else:
                                bill.add_document_link(
                                    doc_type,
                                    url + fname,
                                    media_type=mimetype,
                                    on_duplicate="ignore",
                                )

        check_docs(amd_url, "Amendments in Context")
        check_docs(firs_url, "Fiscal Impact Report")
        check_docs(lesc_url, "LESC Analysis")
        check_docs(final_url, "Final Version")

    def scrape_actions(self, chamber_letter, bills):
        """append actions to bills"""

        # we could use the TblLocation to get the real location, but we can
        # fake it with the first letter
        location_map = {"H": "lower", "S": "upper", "P": "executive"}

        com_location_map = {}
        for loc in self.access_to_csv("TblLocations"):
            com_location_map[loc["LocationCode"]] = loc["LocationDesc"]

        # OPEN-796: a "Succeeding entries" action (7798) names, in its Succeeding column, the bill whose committee substitute
        # carries this one on ("H 2": the database's BillID form, either chamber); read from the Legislation table the first
        # time one is met (2025 and 2026 have three)
        identifier_by_key = None

        # combination of tblActions and
        # http://www.nmlegis.gov/Legislation/Action_Abbreviations
        # table will break when new actions are encountered

        # if you need to find a missing action code,
        # look up the abbrs in http://www.nmlegis.gov/Legislation/Action_Abbreviations
        action_map = {
            # these two are recommendations but not reported yet
            "6601": ("Recommended DO PASS committee report adopted.", ""),
            "6602": ("Recommended DO PASS, as amended, committee report adopted.", ""),
            "6605": ("Recommended DO NOT PASS, Committee substitute DO PASS", ""),
            "6621": (
                "Recommended DO PASS as amended, On the Speaker’s table by rule (temporary calendar).",
                "",
            ),
            "6622": (
                "Recommended DO PASS, On the Speaker’s table by rule (temporary calendar).",
                "",
            ),
            "6625": (
                "DO NOT PASS, Committee Substitute / DO PASS, On the Speaker’s table by rule (temporary calendar).",
                "",
            ),
            # committee results
            "7601": ("DO PASS committee report adopted", "committee-passage-favorable"),
            "7602": (
                "DO PASS, as amended, committee report adopted",
                "committee-passage-favorable",
            ),
            "7603": (
                "WITHOUT RECOMMENDATION committee report adopted",
                "committee-passage",
            ),
            "7604": (
                "WITHOUT RECOMMENDATION, as amended, committee report adopted",
                "committee-passage",
            ),
            # 7605 - 7609 are Committee Substitutes in various amend states
            "7605": (
                "DO NOT PASS, replaced with committee substitute",
                "committee-passage",
            ),
            "7606": (
                "DO NOT PASS, replaced with committee substitute",
                "committee-passage",
            ),
            "7608": (
                "DO NOT PASS, replaced with committee substitute",
                "committee-passage",
            ),
            # withdrawals
            "7611": ("withdrawn from committee", "withdrawal"),
            "7612": ("withdrawn from all committees", "withdrawal"),
            "7613": ("withdrawn and tabled", "withdrawal"),
            "7614": ("withdrawn printed germane prefile", "withdrawal"),
            "7615": ("germane", None),
            "7616": ("germane & printed", None),
            # 7621-7629 are same as 760*s but add the speakers table (-T)
            "7621": (
                "DO PASS committee report adopted, placed on Speaker's table",
                "committee-passage-favorable",
            ),
            "7622": (
                "DO PASS, as amended, committee report adopted, placed on Speaker's table",
                "committee-passage-favorable",
            ),
            "7623": (
                "WITHOUT RECOMMENDATION committee report adopted, placed on Speaker's table",
                "committee-passage",
            ),
            "7624": (
                "WITHOUT RECOMMENDATION, as amended, committee report adopted, placed "
                "on Speaker's table",
                "committee-passage",
            ),
            "7625": (
                "DO NOT PASS, replaced with committee substitute, placed on Speaker's table",
                "committee-passage",
            ),
            "7628": (
                "DO NOT PASS, replaced with committee substitute, placed on Speaker's table",
                "committee-passage",
            ),
            # floor actions
            "7631": (
                "Withdrawn on the Speakers table by rule from the daily calendar",
                None,
            ),
            "7638": ("Germane as amended", None),
            "7639": ("tabled in House", None),
            "7640": ("tabled in Senate", None),
            "7641": ("floor substitute adopted", None),
            "7642": ("floor substitute adopted (1 amendment)", None),
            "7643": ("floor substitute adopted (2 amendment)", None),
            "7644": ("floor substitute adopted (3 amendment)", None),
            "7655": (
                "Referred to the House Appropriations & Finance",
                "referral-committee",
            ),
            "7645": ("motion to reconsider adopted", None),
            "7649": ("printed", None),
            "7650": ("not printed %s", None),
            "7651": ("not printed, referred to committee", "referral-committee"),
            "7652": ("not printed, not referred to committee, tabled", None),
            "7654": ("referred to %s", "referral-committee"),
            "7656": ("referred to Finance committee", "referral-committee"),
            "7660": ("passed House", "passage"),
            "7661": ("passed Senate", "passage"),
            "7663": ("House report adopted", None),
            "7664": ("Senate report adopted", None),
            "7665": ("House concurred in Senate amendments", None),
            "7666": ("Senate concurred in House amendments", None),
            "7667": ("House failed to concur in Senate amendments", None),
            "7668": ("Senate failed to concur in House amendments", None),
            "7669": (
                "this procedure could follow if the Senate refuses to recede "
                "from its amendments",
                None,
            ),
            "7670": (
                "this procedure could follow if the House refuses to recede "
                "from its amendments",
                None,
            ),
            "7671": (
                "this procedure could follow if the House refuses to recede "
                "from its amendments",
                None,
            ),
            "7672": (
                "senate has receded its amendments",
                None,
            ),
            "7675": (
                "bill recalled from the House for further consideration by the Senate.",
                None,
            ),
            "7678": ("tabled in Senate", None),
            "7681": ("failed passage in House", "failure"),
            "7682": ("failed passage in Senate", "failure"),
            "7685": ("Signed", None),
            "7699": ("special", None),
            "7701": ("failed passage in House", "failure"),
            "7702": ("failed passage in Senate", "failure"),
            "7704": ("tabled indefinitely", None),
            "7708": ("action postponed indefinitely", None),
            "7709": ("bill not germane", None),
            "7711": (
                "DO NOT PASS committee report adopted",
                "committee-passage-unfavorable",
            ),
            "7712": (
                "DO NOT PASS committee report adopted",
                "committee-passage-unfavorable",
            ),
            "7798": ("Succeeding entries", None),
            "7804": ("Signed", "executive-signature"),
            "7805": ("Signed", "executive-signature"),
            "7806": ("Vetoed", "executive-veto"),
            "7807": ("Pocket Veto", "executive-veto"),
            "7808": ("Law Without Signature", "executive-signature"),
            "7811": ("Veto Override Passed House", "veto-override-passage"),
            "7812": ("Veto Override Passed Senate", "veto-override-passage"),
            "7813": ("Veto Override Failed House", "veto-override-failure"),
            "7814": ("Veto Override Failed Senate", "veto-override-failure"),
            "7799": ("Dead", None),
            "SENT": ("Sent to %s", ["introduction", "referral-committee"]),
        }

        # these actions need a committee name spliced in
        actions_with_committee = ("SENT", "7650", "7654")

        # The Actions table's row order is neither date order nor the bill's history
        # (HB 103 of 2026 starts with its recall from the Senate). Each row carries the
        # legislature's own place in that bill's history in Sequence (1, 2, 3 ... and 99
        # for the final action); on all 812 bills of 2026 it is unique per bill and agrees
        # with KeyID (the row's id), which breaks any tie.
        for action in sorted(
            (
                row
                for row in self.access_to_csv("Actions")
                if row["BillID"].startswith(chamber_letter)
            ),
            key=lambda row: (int(row["Sequence"]), int(row["KeyID"])),
        ):
            bill_key = action["BillID"].replace(" ", "")

            if bill_key not in bills:
                self.warning("action for unknown bill {}".format(bill_key))
                continue

            # ok the whole Day situation is madness, N:M mapping to real days
            # see http://www.nmlegis.gov/lcs/lcsdocs/legis_day_chart_16.pdf
            # first idea was to look at all Days and use the first occurrence's
            # timestamp, but this is sometimes off by quite a bit
            # instead lets just use EntryDate and take radical the position
            # something hasn't happened until it is observed
            action_date = datetime.strptime(
                action["EntryDate"].split()[0], "%m/%d/%y"
            ).strftime("%Y-%m-%d")
            if action["LocationCode"]:
                actor = location_map.get(action["LocationCode"][0], "legislature")
            else:
                actor = "legislature"
            action_code = action["ActionCode"]

            try:
                action_name, action_type = action_map[action_code]
            except KeyError:
                self.warning(
                    "unknown action code {} on {}".format(action_code, bill_key)
                )
                for row in self.access_to_csv("tblActions"):
                    if action_code == row["ActionCode"]:
                        self.warning(row)
                        self.warning(
                            "look up at https://www.nmlegis.gov/Legislation/Action_Abbreviations"
                        )
                raise

            # if there's room in this action for a location name, map locations
            # to their names from the Location table
            if action_code in actions_with_committee:
                # turn A/B/C into Full Name & Full Name 2 & Full Name 3
                locs = [
                    com_location_map[ln]
                    for ln in action["Referral"].split("/")
                    if ln and ln in com_location_map
                ]
                action_name %= " & ".join(locs)

            # Fix known quirks related to actor
            if action_name == "passed Senate":
                actor = "upper"
            if action_name == "passed House":
                actor = "lower"
            bills[bill_key].add_action(
                action_name, action_date, chamber=actor, classification=action_type
            )

            # OPEN-796 (PLAN-companion-lineage §5.3.1, Ramon 2026-11-23 "Store all three"): the bill a "Succeeding entries"
            # action names is stored as related, never companion. The glossary: "Succeeding entries will record the action on
            # the committee substitute", so this bill is carried on in the other bill's substitute (D2: not a companion).
            if action_code == "7798":
                succeeding = (action.get("Succeeding") or "").replace(" ", "")
                if succeeding and succeeding != bill_key:
                    if identifier_by_key is None:
                        identifier_by_key = {
                            row["BillID"].replace(" ", ""): bill_identifier(row)
                            for row in self.access_to_csv("Legislation")
                        }
                    if succeeding in identifier_by_key:
                        bills[bill_key].add_related_bill(
                            identifier_by_key[succeeding],
                            bills[bill_key].legislative_session,
                            "related",
                            label="Succeeding entries",
                        )
                    else:
                        self.warning(
                            "succeeding entries on {} name unknown bill {}".format(
                                bill_key, action["Succeeding"]
                            )
                        )

    def scrape_documents(self, session, doc_type, chamber, bills, chamber_name=None):
        """most document types (+ Votes) are in this common directory go
        through it and attach them to their related bills"""
        session_path = session_slug(session)

        if chamber_name is None:
            chamber_name = "house" if chamber == "lower" else "senate"

        doc_path = "https://www.nmlegis.gov/Sessions/{}/{}/{}/".format(
            session_path, doc_type, chamber_name
        )

        self.info("Getting doc at {}".format(doc_path))

        html = self.get(doc_path).text

        doc = lxml.html.fromstring(html)

        # all links but first one
        for fname in doc.xpath("//a/text()")[1:]:
            # if a COPY continue
            if re.search("- COPY", fname):
                continue

            # Delete any errant words found following the file name
            fname = fname.split(" ")[0]

            match = re.match(r"([A-Z]+)0*(\d{1,4})([^.]*)", fname.upper())
            if match is None:
                self.warning(f"No match, skipping {fname.upper()}")
                continue

            bill_type, bill_num, suffix = match.groups()

            # adapt to bill_id format
            bill_id = bill_type.replace("B", "") + bill_num
            if bill_id in bills.keys():
                bill = bills[bill_id]
            else:
                self.warning("document for unknown bill {}".format(fname))
                continue

            media_type = (
                "application/pdf" if fname.lower().endswith("pdf") else "text/html"
            )

            # no suffix = just the bill
            if suffix == "":
                bill.add_version_link(
                    "introduced version",
                    doc_path + fname,
                    date=self._version_date(bill, doc_path + fname),
                    media_type=media_type,
                )

            # floor amendments
            elif re.match(r"F(S|H)\d", suffix):
                a_chamber, num = re.match(r"F(S|H)(\d)", suffix).groups()
                a_chamber = "House" if a_chamber == "H" else "Senate"
                bill.add_document_link(
                    "{} Floor Amendment {}".format(a_chamber, num), doc_path + fname
                )
            # committee substitutes
            elif suffix.endswith("S"):
                committee_name = suffix[:-1]
                bill.add_version_link(
                    "{} substitute".format(committee_name),
                    doc_path + fname,
                    date=self._version_date(bill, doc_path + fname),
                    media_type=media_type,
                )

            # committee reports
            elif re.match(r"\w{2,4}\d", suffix):
                committee_name = re.match(r"[A-Z]+", suffix).group()
                bill.add_document_link(
                    "{} committee report".format(committee_name),
                    doc_path + fname,
                    media_type=media_type,
                )

            # ignore list, mostly typos reuploaded w/ proper name
            elif suffix in ("HEC", "HOVTE", "GUI"):
                pass
            else:
                # warn about unknown suffix
                # we're getting some "E" suffixes, but I think those are
                # duplicates
                self.warning("unknown document suffix {} ({})".format(suffix, fname))
