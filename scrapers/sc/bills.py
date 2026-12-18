import scrapelib

import datetime
import os
import re
from collections import defaultdict
from functools import wraps

from openstates.scrape import Scraper, Bill, VoteEvent
from openstates.utils import convert_pdf
import lxml.html
import urllib
from classify_motion import classify_motion

# Workaround to prevent chunking error (thanks @showerst)
#
# @see https://stackoverflow.com/a/37818792/1858091
import http.client

_HTTP_VSN = http.client.HTTPConnection._http_vsn
_HTTP_VSN_STR = http.client.HTTPConnection._http_vsn_str


def downgrade_http_version():
    http.client.HTTPConnection._http_vsn = 10
    http.client.HTTPConnection._http_vsn_str = "HTTP/1.0"


def undo_downgrade_http_version():
    http.client.HTTPConnection._http_vsn = _HTTP_VSN
    http.client.HTTPConnection._http_vsn_str = _HTTP_VSN_STR


def toggle_http_version(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        downgrade_http_version()
        response = method(self, *args, **kwargs)
        undo_downgrade_http_version()
        return response

    return wrapper


# OPEN-1469: a name-ending suffix, one space, then the start of the next name ("Surname,").
# The suffixes are the ones the stored SC roll-call names end in (Jr., Sr., III, IV, Ph.D.).
JOINED_NAMES = re.compile(
    r"(?<![\w.])(?:Jr\.|Sr\.|III|IV|Ph\.D\.) (?=[A-Z][A-Za-z'’.-]*(?: [A-Z][A-Za-z'’.-]*)*,)"
)


def split_joined_names(text):
    """
    A long name can fill its column and leave a single space before the next column, so
    the column cut leaves two names in one piece. Split a piece where a suffix is followed
    by one space and the start of a new "Surname," name; a piece without that boundary is
    returned whole.
    """
    start = 0
    for match in JOINED_NAMES.finditer(text):
        yield text[start : match.end()].strip()
        start = match.end()
    yield text[start:].strip()


def split_columns(pages):
    """
    Split the fixed-width name columns of a roll call page into names.
    Splitting on runs of spaces drops a name whenever a long one leaves a
    single space before the next column, so cut each line at the column
    offsets that page uses.
    :param pages: list of lists of lines, one list per page of a section
    :return: generator of names
    """
    for lines in pages:
        offsets = sorted(
            {
                match.start()
                for line in lines
                for match in re.finditer(r"(?:^|(?<=\s{2}))\S", line)
            }
        )
        for line in lines:
            for start, end in zip(offsets, offsets[1:] + [len(line)]):
                for name in split_joined_names(line[start:end]):
                    if name:
                        yield name


ACTION_CHAMBERS = {"Senate": "upper", "House": "lower", "": "legislature"}


def action_chamber(cell_text, warn=None):
    """
    Map the chamber cell of a bill-history row to upper/lower/legislature.
    The state writes the cell with surrounding spaces (" Senate "), so the text is
    stripped (str.strip also drops nbsp and tabs) before the lookup. An empty cell is the
    legislature; any other text is reported through warn and also becomes the
    legislature rather than raising.
    """
    text = (cell_text or "").strip()
    if text not in ACTION_CHAMBERS:
        if warn:
            warn("unknown action chamber %r, using legislature" % cell_text)
        return "legislature"
    return ACTION_CHAMBERS[text]


def action_type(action):
    """
    Used to standardise the bill actions to the terms specified
    :param scraped action:
    :return action classifier:
    """
    # http://www.scstatehouse.gov/actionsearch.php is very useful for this
    classifiers = (
        ("Adopted", "passage"),
        ("Amended and adopted", ["passage", "amendment-passage"]),
        ("Amended", "amendment-passage"),
        ("Certain items vetoed", "executive-veto-line-item"),
        ("Committed to", "referral-committee"),
        ("Committee Amendment Adopted", "amendment-passage"),
        (
            "Committee Amendment Amended and Adopted",
            ["amendment-passage", "amendment-amendment"],
        ),
        ("Committee Amendment Amended", "amendment-amendment"),
        ("Committee Amendment Tabled", "amendment-deferral"),
        ("Committee report: Favorable", "committee-passage-favorable"),
        ("Committee report: Majority favorable", "committee-passage"),
        ("House amendment amended", "amendment-amendment"),
        ("Introduced and adopted", ["introduction", "passage"]),
        ("Introduced, adopted", ["introduction", "passage"]),
        ("Introduced and read first time", ["introduction", "reading-1"]),
        ("Introduced, read first time", ["introduction", "reading-1"]),
        ("Introduced", "introduction"),
        ("Prefiled", "filing"),
        ("Read second time", "reading-2"),
        ("Read third time", ["passage", "reading-3"]),
        ("Recommitted to Committee", "referral-committee"),
        ("Referred to Committee", "referral-committee"),
        ("Rejected", "failure"),
        ("Senate amendment amended", "amendment-amendment"),
        ("Signed by governor", "executive-signature"),
        ("Signed by Governor", "executive-signature"),
        ("Tabled", "failure"),
        ("Veto overridden", "veto-override-passage"),
        ("Veto sustained", "veto-override-failure"),
        ("Vetoed by Governor", "executive-veto"),
    )
    for prefix, atype in classifiers:
        if action.lower().startswith(prefix.lower()):
            return atype
    # otherwise
    return None


def get_index_url(session, chamber, chamber_letter):
    """
    Note: a Web Archive ID should be added during session transitions to ensure
    functionality of past session scrapes.
    1. Search chamber-specific `index_url` on https://web.archive.org/
    2. Select latest snapshot in the session end year that still has bill intros
    listed for the full session (typically this is the early November snapshot)
    3. The Web Archive ID is the 14-digit number string in that snapshot's URL

    Example of 2019-2020 House bill index URL:
    https://web.archive.org/web/20201101155143/https://www.scstatehouse.gov/sessphp/hintros.php
    """
    index_url = f"https://www.scstatehouse.gov/sessphp/{chamber_letter}intros.php"

    # Dictionary of ids for URL paths to archived HTML of bill index pages
    # from the prior two sessions. (Archives needed or index_url leads to current session bills.)
    web_archive_ids = {
        "2017-2018-lower": "20181101144929",
        "2017-2018-upper": "20181101144422",
        "2019-2020-lower": "20201101155143",
        "2019-2020-upper": "20201101152857",
        "2021-2022-lower": "20221110101038",
        "2021-2022-upper": "20221110101352",
        # OPEN-1013: ids from the Wayback availability lookup, each page opened and its daily
        #  intro-sheet links counted (read 2026-11-29): 2024 upper 20241012 lists 111 days
        #  (2023-01-10 to 2024-06-26); 2026 lower 20261031 lists 88 days; 2026 upper 20260814
        #  lists 106 days of session 126.
        "2023-2024-upper": "20241012085424",
        "2025-2026-lower": "20261031164902",
        "2025-2026-upper": "20260814162254",
        # OPEN-1013: 2023-2024 lower. Not the Nov 2024 snapshot (20241126230616: only an empty
        #  2025 heading, 0 daily links); this one (read 2026-11-29, taken before the
        #  2024-11-12 page update) lists 99 daily links, 2022-12-06 to 2024-06-26.
        "2023-2024-lower": "20240802195022",
    }

    web_archive_id = web_archive_ids.get(f"{session}-{chamber}", None)

    # Web Archive IDs should only be in collection for past sessions
    if web_archive_id:
        # Constructs web-archived page with given ids for past sessions
        web_arch_prepend = f"https://web.archive.org/web/{web_archive_id}"
        index_url = f"{web_arch_prepend}/{index_url}"

    return index_url


# OPEN-1368: intro-sheet days the frozen archive index (see get_index_url) cannot list because the
#  snapshot was taken before them. The 2025-2026 Senate snapshot (20260814162254) ends at 2026-08-11;
#  the Senate then introduced S 1230-1234 on 2026-08-25 and S 1235-1237 on 2026-09-23 (read live
#  2026-12-08, 200, each page lists exactly those bills), and Wayback holds no later Senate snapshot
#  before the live page rolled over to 2027-2028 (CDX read 2026-12-08). Each day page is still
#  served live, so it is read directly. Add a day here only after opening its page.
EXTRA_INTRO_DAYS = {
    "2025-2026-upper": [
        "https://www.scstatehouse.gov/sess126_2025-2026/sintro26/20260825.htm",
        "https://www.scstatehouse.gov/sess126_2025-2026/sintro26/20260923.htm",
    ],
}


def get_extra_intro_day_urls(session, chamber, listed_urls):
    """Day pages to read in addition to those the index lists (EXTRA_INTRO_DAYS), minus any the
    index already lists, so a later better snapshot does not make the page be read twice."""
    listed = {url.split("/")[-1] for url in listed_urls}
    return [
        url
        for url in EXTRA_INTRO_DAYS.get(f"{session}-{chamber}", [])
        if url.split("/")[-1] not in listed
    ]


class SCBillScraper(Scraper):
    """
    Bill scraper that pulls down all legislation on from SC website.
    Used to pull in information regarding Legislation, and basic associated metadata,
    using x-path to find and obtain the information
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.raise_errors = False
        self.retry_attempts = 5

    _subjects = defaultdict(set)

    @toggle_http_version
    def downgraded_http_get(self, url, params=None, **kwargs):
        return self.get(url, params=params, **kwargs)

    @toggle_http_version
    def downgraded_http_post(self, url, data=None, json=None, **kwargs):
        return self.post(url, data=data, json=json, **kwargs)

    def scrape_subjects(self, session):
        """
        Obtain bill subjects, which will be saved onto _subjects global,
        to be added on to bill later on in process.
        :param session:

        """
        # only need to do it once
        if self._subjects:
            return

        session_code = {
            "2013-2014": "120",
            "2015-2016": "121",
            "2017-2018": "122",
            "2019-2020": "123",
        }[session]

        subject_search_url = "https://www.scstatehouse.gov/subjectsearch.php"
        data = self.post(
            subject_search_url,
            data=dict(
                (
                    ("GETINDEX", "Y"),
                    ("SESSION", session_code),
                    ("INDEXCODE", "0"),
                    ("INDEXTEXT", ""),
                    ("AORB", "B"),
                    ("PAGETYPE", "0"),
                )
            ),
        ).text
        doc = lxml.html.fromstring(data)
        # skip first two subjects, filler options
        for option in doc.xpath("//option")[2:]:
            subject = option.text
            code = option.get("value")
            url = "%s?AORB=B&session=%s&indexcode=%s" % (
                subject_search_url,
                session_code,
                code,
            )

            # SC's server is sending some noncomplient server responses
            # that are confusing self.get
            # workaround via
            # https://stackoverflow.com/questions/14442222/how-to-handle-incompleteread-in-python
            try:
                self.info(url)
                data = urllib.request.urlopen(url).read()
            except http.client.IncompleteRead as e:
                self.warning("Client IncompleteRead error on {}".format(url))
                data = e.partial

            doc = lxml.html.fromstring(data)
            for bill in doc.xpath('//span[@style="font-weight:bold;"]'):
                match = re.match(r"(?:H|S) \d{4}", bill.text)
                if match:
                    # remove * and leading zeroes
                    bill_id = match.group().replace("*", " ")
                    bill_id = re.sub(" 0*", " ", bill_id)
                    self._subjects[bill_id].add(subject)

    def scrape_vote_history(self, bill, vurl):
        """
         Obtain the information on a vote and link it to the related Bill
        :param bill: related bill
        :param vurl: source for the voteEvent information.
        :return: voteEvent object
        """
        html = self.get(vurl).text
        doc = lxml.html.fromstring(html)
        doc.make_links_absolute(vurl)

        # skip first two rows
        for row in doc.xpath("//table/tr")[2:]:
            tds = row.getchildren()
            if len(tds) != 11:
                self.warning("irregular vote row: %s" % vurl)
                continue
            (
                timestamp,
                motion,
                vote,
                yeas,
                nays,
                nv,
                exc,
                pres,
                abst,
                total,
                result,
            ) = tds

            timestamp = timestamp.text.replace("\xa0", " ")
            timestamp = datetime.datetime.strptime(timestamp, "%m/%d/%Y %H:%M %p")

            yeas = int(yeas.text)
            nays = int(nays.text)
            others = int(nv.text) + int(exc.text) + int(abst.text) + int(pres.text)
            assert yeas + nays + others == int(total.text)

            # OPEN-1166: the motion and the result are read from the cell's whole text, whitespace folded. `.text` is
            # None when the cell holds child markup and unstripped when it has spaces, which gave prod's v107 votes an
            # empty motion and a 114-0 vote the result "fail" (anything but the bare text "Passed" was a fail). The real
            # cell markup is the site's real one: the text sits in a <span> inside the cell (OPEN-1150, tests/fixtures/sc_open1150).
            motion_text = " ".join(motion.text_content().split())
            result_text = " ".join(result.text_content().split())
            if result_text == "Passed":
                passed = "pass"
            else:
                passed = "fail"
                if result_text != "Failed":
                    self.warning("unknown vote result %r on %s", result_text, vurl)

            vote_link = vote.xpath("a")[0]
            if "[H]" in vote_link.text:
                chamber = "lower"
            else:
                chamber = "upper"

            vote = VoteEvent(
                chamber=chamber,  # 'upper' or 'lower'
                start_date=timestamp.strftime("%Y-%m-%d"),  # 'YYYY-MM-DD' format
                motion_text=motion_text,
                result=passed,
                classification=classify_motion("sc", motion_text),  # OPEN-1150
                # Provide a Bill instance to link with the VoteEvent...
                bill=bill,
            )

            vote.set_count("yes", yeas)
            vote.set_count("no", nays)
            vote.set_count("other", others)

            vote.add_source(vurl)

            # obtain vote rollcall from pdf and add it to the VoteEvent object
            rollcall_pdf = vote_link.get("href")
            if rollcall_pdf in self._seen_vote_ids:
                self.warning("duplicate usage of %s, skipping", rollcall_pdf)
                continue
            else:
                self._seen_vote_ids.add(rollcall_pdf)
            self.scrape_rollcall(vote, rollcall_pdf)
            vote.add_source(rollcall_pdf)
            vote.dedupe_key = rollcall_pdf  # distinct KEY for each one

            yield vote

    def scrape_rollcall(self, vote, vurl):
        """
         Get text information from the pdf, containing the vote roll call
         and add the information obtained to the related voteEvent object
        :param vote:  related voteEvent object
        :param vurl:  pdf source url
        """
        (path, resp) = self.urlretrieve(vurl)
        pdflines = convert_pdf(path, "text")
        os.remove(path)

        # one (vote function, option, pages) per section of the roll call
        sections = []

        for raw_line in pdflines.split(b"\n"):
            raw_line = raw_line.decode()
            line = raw_line.strip()

            # change what is being recorded
            if line.startswith("YEAS") or line.startswith("AYES"):
                sections.append((vote.yes, None, [[]]))
            elif line.startswith("NAYS"):
                sections.append((vote.no, None, [[]]))
            elif line.startswith("EXCUSED"):
                sections.append((vote.vote, "excused", [[]]))
            elif line.startswith("NOT VOTING"):
                sections.append((vote.vote, "excused", [[]]))
            elif line.startswith("ABSTAIN"):
                sections.append((vote.vote, "excused", [[]]))
            elif line.startswith("PAIRED"):
                sections.append((vote.vote, "paired", [[]]))

            # skip these
            elif not line or line.startswith("Page "):
                continue

            # if a section is active
            elif sections:
                # a page break starts a fresh set of columns
                if "\f" in raw_line:
                    sections[-1][2].append([])
                sections[-1][2][-1].append(raw_line.replace("\f", "").rstrip())

        for current_vfunc, option, pages in sections:
            for name in split_columns(pages):
                if not option:
                    current_vfunc(name)
                else:
                    current_vfunc(option=option, voter=name)

    def scrape_details(self, bill_detail_url, session, chamber, bill_id):
        """
        Create the Bill and add the information obtained from the provided bill_detail_url.
        and then yield the bill object.
        :param bill_detail_url:
        :param session:
        :param chamber:
        :param bill_id:
        :return:
        """
        page = self.get(bill_detail_url).text

        if "INVALID BILL NUMBER" in page:
            self.warning("INVALID BILL %s" % bill_detail_url)
            return

        doc = lxml.html.fromstring(page)
        doc.make_links_absolute(bill_detail_url)

        # OPEN-1146: a detail page without the bill's div (an error page that is not the "INVALID BILL NUMBER" one, a layout
        # this reader does not know) is skipped with the URL named, like the invalid-bill page above, not a crash of the
        # whole run: the v110 vote-rich probe died on one such page and sampled no bill at all.
        bill_divs = doc.xpath('//div[@style="margin:0 0 40px 0;"]')
        if not bill_divs:
            self.warning("no bill div on %s: bill %s skipped", bill_detail_url, bill_id)
            return
        bill_div = bill_divs[0]

        bill_type = bill_div.xpath("span/text()")[0]

        if "General Bill" in bill_type:
            bill_type = "bill"
        elif "Concurrent Resolution" in bill_type:
            bill_type = "concurrent resolution"
        elif "Joint Resolution" in bill_type:
            bill_type = "joint resolution"
        elif "Resolution" in bill_type:
            bill_type = "resolution"
        else:
            raise ValueError("unknown bill type: %s" % bill_type)

        # Short "Summary" will be added as the bill title,
        #  while the longer summary will be added as an abstract
        summ_and_abst = [x.strip() for x in bill_div.xpath("./text()")]
        summary, abstract = [x for x in summ_and_abst if len(x)][-2:]

        bill = Bill(
            bill_id,
            legislative_session=session,  # session name metadata's `legislative_sessions`
            chamber=chamber,  # 'upper' or 'lower'
            title=summary,
            classification=bill_type,
        )

        # This stores the more lengthy 'summary' description as an abstract
        bill.add_abstract(note="description", abstract=abstract)

        subjects = list(self._subjects[bill_id])

        def _get_sponsor_chamber(url):
            url = url.get("href")
            return (
                "upper"
                if "chamber=S" in url
                else ("lower" if "chamber=H" in url else None)
            )

        for subject in subjects:
            bill.add_subject(subject)

        # sponsors
        for sponsor in doc.xpath('//a[contains(@href, "member.php")]'):
            sp_chamber = _get_sponsor_chamber(sponsor)
            sponsor = sponsor.text.strip()
            bill.add_sponsorship(
                name=sponsor,
                classification="primary",
                primary=True,
                entity_type="person",
                chamber=sp_chamber,
            )
        for sponsor in doc.xpath('//a[contains(@href, "committee.php")]'):
            sp_chamber = _get_sponsor_chamber(sponsor)
            sponsor = sponsor.text_content().replace("\xa0", " ").strip()
            bill.add_sponsorship(
                name=sponsor,
                classification="primary",
                primary=True,
                entity_type="organization",
                chamber=sp_chamber,
            )

        # find versions
        version_url = doc.xpath('//a[text()="View full text"]/@href')[0]
        version_resp = self.get(version_url)
        version_html = version_resp.text
        version_doc = lxml.html.fromstring(version_html)
        version_doc.make_links_absolute(version_url)
        for version in version_doc.xpath('//a[contains(@href, "/prever/")]'):
            bill.add_version_link(
                note=version.text,  # Description of the version from the state;
                #  eg, 'As introduced', 'Amended', etc.
                url=version.get("href"),
                on_duplicate="ignore",
                media_type="text/html",  # Still a MIME type
            )
        # for prefiles, the link just points right to the version, not to a versions page
        if "/bills/" in version_url.lower():
            bill.add_version_link(
                note="Current",
                url=version_url,
                on_duplicate="ignore",
                media_type="text/html",  # Still a MIME type
            )
            bill.add_version_link(
                note="Current",
                url=version_url.replace(".htm", ".docx"),
                on_duplicate="ignore",
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        else:
            # OPEN-1703: the 127th (2027-2028) pages link to /billtext.php?session=127&bill=NNNN, which
            # redirects to /sess127_2027-2028/bills/NNNN (final URL has no extension). Record the "Current"
            # version from the URL the request ended at, and the Word file from the page's own anchor.
            final_url = getattr(version_resp, "url", None) or version_url
            if "/bills/" in final_url.lower():
                bill.add_version_link(
                    note="Current",
                    url=final_url,
                    on_duplicate="ignore",
                    media_type="text/html",
                )
                # re-parse: version_doc's relative links were already made absolute against the
                # billtext.php link, which is not the directory the page's "3002.docx" is relative to
                final_doc = lxml.html.fromstring(version_html)
                final_doc.make_links_absolute(final_url)
                for docx_url in final_doc.xpath(
                    '//a[substring(@href, string-length(@href) - 4) = ".docx"]/@href'
                )[:1]:
                    bill.add_version_link(
                        note="Current",
                        url=docx_url,
                        on_duplicate="ignore",
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )

        # actions
        for row in bill_div.xpath("table/tr"):
            date_td, chamber_td, action_td = row.xpath("td")

            date = datetime.datetime.strptime(date_td.text, "%m/%d/%y")
            chamber_of_action = action_chamber(chamber_td.text, self.warning)

            action = action_td.text_content()
            action = action.split("(House Journal")[0]
            action = action.split("(Senate Journal")[0].strip()

            atype = action_type(action)

            bill.add_action(
                description=action,  # Action description, from the state
                date=date.strftime("%Y-%m-%d"),  # `YYYY-MM-DD` format
                chamber=chamber_of_action,  # 'upper' or 'lower'
                classification=atype,  # Options explained in the next section
            )

        # votes
        vurl = doc.xpath('//a[text()="View Vote History"]/@href')
        if vurl:
            vurl = vurl[0]
            yield from self.scrape_vote_history(bill, vurl)

        bill.add_source(bill_detail_url)
        yield bill

    def scrape(self, chamber=None, session=None):
        """
         Obtain the bill urls containing the bill information which will be used
         by the scrape_details function to yield the desired Bill objects
        :param chamber:
        :param session:
        """
        self._seen_vote_ids = set()
        # prefiled bills are listed on both the prefile and intro day pages
        seen_bill_ids = set()

        # Subject scraping disabled Summer 2020, openstates/issues#77
        # Leaving the remnants of this around since it is very possible that SC will
        # update their web configuration, and we can reuse this later, but for now it was
        # breaking 75% of the time, and it isn't worth the cost.
        # self.scrape_subjects(session)

        # get bill index
        chambers = [chamber] if chamber else ["upper", "lower"]

        # Regex used to extract non-archived (actual) bill list page links
        web_archive_re = re.compile(r"https://web\.archive\.org/web/\d+/(.+)")

        for chamber in chambers:
            chamber_letter = "s" if chamber == "upper" else "h"

            # Uses helper function to get current session bill index page url,
            # or archived url in case of past session
            index_url = get_index_url(session, chamber, chamber_letter)
            # TODO: Update Web Archive ID values in `get_index_url()` during session transitions

            page = self.get(index_url).text
            doc = lxml.html.fromstring(page)
            doc.make_links_absolute(index_url)

            # visit each day and extract bill ids
            days = doc.xpath("//div/b/a/@href")
            days = days + get_extra_intro_day_urls(session, chamber, days)
            for day_url in days:

                # If bill intro links are retrieved from archived page
                web_archive_match = web_archive_re.match(day_url)
                if web_archive_match:
                    # Extract actual page using the regex match object
                    day_url = web_archive_match.group(1)

                try:
                    data = self.get(day_url).text
                except scrapelib.HTTPError:
                    continue

                doc = lxml.html.fromstring(data)
                doc.make_links_absolute(day_url)

                for bill_a in doc.xpath("//p/a[1]"):
                    bill_id = bill_a.text.replace(".", "")
                    if (
                        bill_id.lower().startswith(chamber_letter)
                        and bill_id not in seen_bill_ids
                    ):
                        seen_bill_ids.add(bill_id)
                        yield from self.scrape_details(
                            bill_a.get("href"), session, chamber, bill_id
                        )

            prefile_url = (
                f"https://www.scstatehouse.gov/sessphp/prefil{session[2:4]}.php"
            )
            page = self.get(prefile_url).text
            doc = lxml.html.fromstring(page)
            doc.make_links_absolute(prefile_url)

            # visit each day and extract bill ids
            if chamber == "lower":
                days = doc.xpath('//dd[contains(text(),"House")]/a/@href')
            else:
                days = doc.xpath('//dd[contains(text(),"Senate")]/a/@href')

            for day_url in days:
                try:
                    data = self.get(day_url).text
                except scrapelib.HTTPError:
                    continue

                doc = lxml.html.fromstring(data)
                doc.make_links_absolute(day_url)

                for bill_a in doc.xpath("//p/a[1]"):
                    bill_id = bill_a.text.replace(".", "")
                    if (
                        bill_id.lower().startswith(chamber_letter)
                        and bill_id not in seen_bill_ids
                    ):
                        seen_bill_ids.add(bill_id)
                        yield from self.scrape_details(
                            bill_a.get("href"), session, chamber, bill_id
                        )
