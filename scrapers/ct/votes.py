import re
import datetime
import string
import time
import urllib3
from ftplib import FTP, error_temp

from io import BytesIO

import fitz

from openstates.scrape import Scraper, VoteEvent as Vote

from classify_motion import classify_motion

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


# OPEN-1434: how much roll-call header text is kept in extras (a PDF header is a few lines).
HEADER_TEXT_LIMIT = 1500
NECESSARY_FOR_LIMIT = 200


def roll_call_header_text(pdf_text, first_voter_start):
    """The page's text before the first voter line, one space between words, capped.

    This is what the roll call says it is about (CT's header wording); the scraper used to read
    the page and keep none of it. If there is no voter line the whole page is the header.
    """
    head = pdf_text if first_voter_start is None else pdf_text[:first_voter_start]
    lines = [" ".join(line.split()) for line in head.splitlines()]
    return "\n".join(line for line in lines if line)[:HEADER_TEXT_LIMIT]


def roll_call_label(pdf_text):
    """What the PDF says was voted: the words after "Taken on 5/6" ("PASS", "ADOPT SENATE AMD A LCO 5904",
    "AS AMENDED", ...); empty when the line carries none (the House's amendment votes, 76 Senate bill votes)."""
    match = re.search(r"Taken\s+on\s+\d+/\s?\d+[ \t]*([^\n]*)", pdf_text)
    return " ".join(match.group(1).split()) if match else ""


def ct_motion_text(url, roll_call, bill_id, label, necessary_for):
    """OPEN-1598: the vote's text for the `ct` rules in config/motion_classification.yaml.

    "<Chamber> Roll Call Vote <N> on <bill id>: <label> (Necessary for <Passage|Adoption>)". The label and the
    necessary-for word are what tell a bill's passage vote from an amendment, certification or appeal vote.
    """
    text = "Senate Roll Call Vote" if "SV" in url else "House Roll Call Vote"
    if roll_call:
        text += f" {roll_call}"
    detail = " ".join(
        part for part in (label, f"(Necessary for {necessary_for})") if part
    )
    return f"{text} on {bill_id}: {detail}"


FTP_HOST = "ftp.cga.ct.gov"
FTP_BACKOFF_SECONDS = (2, 4, 8)
FTP_ATTEMPTS = len(FTP_BACKOFF_SECONDS) + 1
# OPEN-1619: the start-of-run check (preflight) waits longer, about 4 minutes of waiting in all (6 tries, 230 s), because the
# legislature's FTP host has refused connections for minutes at a time (two 65-minute Fargate runs were lost
# to it). It is still bounded: a host that stays down fails the run, with a clear line, before the bills step.
FTP_PREFLIGHT_BACKOFF_SECONDS = (5, 15, 30, 60, 120)
FTP_PREFLIGHT_ATTEMPTS = len(FTP_PREFLIGHT_BACKOFF_SECONDS) + 1
# OPEN-1616: what is worth another try. ConnectionResetError, socket timeouts and DNS errors are OSError;
# a dropped session is EOFError; 4xx replies are error_temp. error_perm (5xx: 530, 550) is not listed: it
# is permanent and fails at once.
FTP_TRANSIENT_ERRORS = (OSError, EOFError, error_temp)

CHAMBER_FOLDER = {"lower": "h", "upper": "s"}
# OPEN-1619: the PDF lists read by the preflight, keyed (session, chamber); the votes step uses them instead
# of opening a second FTP connection about an hour later.
_VOTE_PDF_LISTINGS = {}


def retry_ftp(scraper, func, backoff=FTP_BACKOFF_SECONDS):
    """OPEN-1616: call func, trying again on a transient FTP error (the first v189 scrape died on one
    "Connection reset by peer" at login, 65 minutes in). One try plus one more after each wait in backoff;
    the last failure is raised as it came. scraper only supplies .warning and .error."""
    attempts = len(backoff) + 1
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except FTP_TRANSIENT_ERRORS as e:
            if attempt == attempts:
                scraper.error(
                    f"CT FTP failed on attempt {attempt}/{attempts}, giving up: {e!r}"
                )
                raise
            wait = backoff[attempt - 1]
            scraper.warning(
                f"CT FTP error on attempt {attempt}/{attempts}: {e!r}; new connection in {wait}s"
            )
            time.sleep(wait)


def list_vote_pdfs_on_ftp(session, chambers):
    """The roll-call PDF urls on the legislature's FTP server: one connection, opened fresh each try."""
    pdf_urls = []
    ftp = FTP(FTP_HOST)
    try:
        ftp.login()
        for chamber in chambers:
            ftp_uri = f"/{session}/vote/{CHAMBER_FOLDER[chamber]}/pdf/"
            ftp.cwd(ftp_uri)
            files = ftp.nlst()
            pdf_urls += [
                (f"https://www.cga.ct.gov{ftp_uri}{file_name}", session, chamber)
                for file_name in files
            ]
    finally:
        try:
            ftp.close()
        except OSError:
            pass
    return pdf_urls


def preflight_vote_listing(scraper, session):
    """OPEN-1619: read the vote PDF lists for both chambers at the START of the run (the bills scraper calls
    this first), with the longer preflight wait, and keep them for the votes step. If the FTP host cannot be
    reached the run fails here, in minutes, before the ~65-minute bills step; nothing is loaded either way."""
    chambers = list(CHAMBER_FOLDER)
    try:
        urls = retry_ftp(
            scraper,
            lambda: list_vote_pdfs_on_ftp(session, chambers),
            FTP_PREFLIGHT_BACKOFF_SECONDS,
        )
    except FTP_TRANSIENT_ERRORS as e:
        scraper.error(
            f"CT FTP preflight failed: {FTP_HOST} is unreachable ({e!r}); stopping before the bills step"
        )
        raise
    for chamber in chambers:
        _VOTE_PDF_LISTINGS[(session, chamber)] = [u for u in urls if u[2] == chamber]


class CTVoteScraper(Scraper):
    def retry_ftp(self, func):
        return retry_ftp(self, func)

    def list_vote_pdfs(self, session, chambers):
        """The roll-call PDF urls: from the preflight's lists when it read them, else a live listing."""
        if all((session, c) in _VOTE_PDF_LISTINGS for c in chambers):
            return [u for c in chambers for u in _VOTE_PDF_LISTINGS[(session, c)]]
        return list_vote_pdfs_on_ftp(session, chambers)

    def scrape(self, chamber=None, session=None):
        chambers = [chamber] if chamber is not None else ["upper", "lower"]
        yield from self.scrape_votes(session, chambers)

    def scrape_votes(self, session, chambers):
        pdf_urls = self.retry_ftp(lambda: self.list_vote_pdfs(session, chambers))

        for pdf_url, session, chamber in pdf_urls:
            yield from self.parse_vote(pdf_url, session, chamber)

    def parse_vote(self, url, session, vote_chamber):
        try:
            response = self.get(url)
        except Exception as e:
            self.error(f"Failed request in {url} - {e}")
            return

        pdf_content = BytesIO(response.content)
        doc = fitz.open("pdf", pdf_content)

        pdf_text = doc[0].get_text()

        bill_re = re.compile(r"R\d+(?P<prefix>[A-Z]+)0+(?P<number>\d+)")
        bill_number_match = bill_re.search(url)
        if not bill_number_match:
            # At least once a vote PDF seems to be generated in error
            # see ex: https://www.cga.ct.gov/2025/vote/s/pdf/2025SV-00035-R00-SV.PDF
            self.error(f"Failed to find bill number in url {url}, cannot parse vote")
            return
        bill_data = bill_number_match.groupdict()
        bill_id = bill_data["prefix"] + bill_data["number"]

        # anchor to line start so words like "EMERGENCY" in the header aren't read as a "Y" vote
        voters_re = re.compile(
            r"^\s*(?P<type>Y|N|X|A)(\s+\d+)?\s+(?P<name>[^\n]+)", re.MULTILINE
        )
        voter_matches = list(voters_re.finditer(pdf_text))
        voters = [t.groupdict() for t in voter_matches]

        yes_re = re.compile(r"Those voting Yea[\s\.]+(?P<count>\d+)")
        yes_count = int(yes_re.search(pdf_text).groupdict()["count"])

        no_re = re.compile(r"Those voting Nay[\s\.]+(?P<count>\d+)")
        no_count = int(no_re.search(pdf_text).groupdict()["count"])

        other_re = re.compile(r"Those absent and not voting[\s\.]+(?P<count>\d+)")
        other_count = int(other_re.search(pdf_text).groupdict()["count"])

        need_re = re.compile(
            r"Necessary for (?P<classification>.*?)[\s\.]+(?P<count>\d+)"
        )
        needs = need_re.search(pdf_text).groupdict()
        need_count = int(needs["count"])

        date_re = re.compile(r".*Taken\s+on\s+(\d+/\s?\d+)")
        date = date_re.search(pdf_text).group(1)
        date_match_text = date
        date = date.replace(" ", "")
        date = datetime.datetime.strptime(date + " " + session, "%m/%d %Y").date()
        # a bill can have several roll calls on the same day with identical rolls,
        # so include the roll call number to tell them apart
        roll_call = re.search(r"[SH]V-0*(\d+)-", url)
        roll_call_num = roll_call.group(1) if roll_call else None
        necessary_for = " ".join(needs["classification"].split())[:NECESSARY_FOR_LIMIT]
        motion_text = ct_motion_text(
            url, roll_call_num, bill_id, roll_call_label(pdf_text), necessary_for
        )

        vote = Vote(
            chamber=vote_chamber,
            start_date=date,
            motion_text=motion_text,
            # Connecticut passes a vote at exactly the necessary number (HB 5350, Senate 18-17, necessary 18)
            result="pass" if yes_count >= need_count else "fail",
            classification=classify_motion("ct", motion_text),
            bill=bill_id,
            bill_chamber="upper" if bill_id[0] == "S" else "lower",
            legislative_session=session,
        )
        # OPEN-1434: keep the wording the PDF gave, for motion rules. Extras only: nothing above
        # (label, motion_text, result, counts, voters, dedupe key) depends on these.
        vote.extras["ct_roll_call_header"] = roll_call_header_text(
            pdf_text, voter_matches[0].start() if voter_matches else None
        )
        vote.extras["ct_necessary_for"] = necessary_for
        vote.extras["ct_necessary_count"] = need_count
        vote.extras["ct_taken_on"] = date_match_text
        if roll_call_num:
            # the broker reads a key ending "rollcall-num" into Motion.rollcall_num to order same-day votes
            chamber_word = "senate" if vote_chamber == "upper" else "house"
            vote.extras[f"{chamber_word}-rollcall-num"] = roll_call_num
        vote.set_count("yes", yes_count)
        vote.set_count("no", no_count)
        vote.set_count("absent", other_count)
        vote.add_source(url)
        vote.dedupe_key = url

        for voter in voters:
            name = string.capwords(voter["name"])
            v_type = voter["type"]
            if v_type == "Y":
                vote.yes(name)
            elif v_type == "N":
                vote.no(name)
            else:
                vote.vote("absent", name)

        yield vote
