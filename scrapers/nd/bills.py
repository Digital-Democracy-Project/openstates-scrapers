import logging
import re
from dateutil import parser
from openstates.scrape import Scraper, Bill, VoteEvent
import pytz
from spatula import JsonPage
from .actions import NDCategorizer
import lxml.html

from classify_motion import classify_motion

# OPEN-679: a vote modal's title is "Final Passage" (passage, from the nd block of
# config/motion_classification.yaml) or "Consideration of Amendments" (a division or amendment
# roll call, labelled here because the YAML only decides passage). Any other title stays unlabelled.
OTHER_VOTE_KINDS = (
    (re.compile(r"^motion for consideration of amendments on ", re.I), "amendment"),
)


def fetch_page(scraper, url):
    """OPEN-1199: one page of the site, read through the scraper's own client so the probe's recorded layer
    (`--record-responses`, which wraps the scraper's `request`) sees it. The bill-actions pages (the roll calls)
    and the member pages were read with a bare `requests.get`, so that layer saved no North Dakota roll-call page.

    Read exactly as the bare call read it, so the pace and the pages do not change: one GET at full speed (the
    state's 5 requests a minute and 6 retries of 30 s in `nd/__init__.py` were never applied to these pages),
    and an error page is returned like any other (a missing member page, a 404, is read for its name below and
    must not raise). The scraper's own settings are put back afterwards, even on an error."""
    if scraper is None:
        raise ValueError(
            "fetch_page needs the scraper whose client reads the page (BillList(..., scraper=...))"
        )
    kept = (scraper.requests_per_minute, scraper.retry_attempts, scraper.raise_errors)
    scraper.requests_per_minute = 0
    scraper.retry_attempts = 0
    scraper.raise_errors = False
    try:
        return scraper.get(url).content
    finally:
        scraper.requests_per_minute, scraper.retry_attempts, scraper.raise_errors = kept


def vote_classification(motion):
    classification = classify_motion("nd", motion)
    if classification:
        return classification
    for pattern, kind in OTHER_VOTE_KINDS:
        if pattern.search(motion):
            return [kind]
    return []


ACTION_RESULT = re.compile(
    r"\b(?P<word>passed|adopted|failed|lost)\b.*\byeas (?P<yes>\d+) nays (?P<no>\d+)\b",
    re.I,
)


def result_from_action_row(row_text, yes, no):
    """OPEN-901: the result the bill's own action row gives the roll call, when that row states it with this
    roll call's tally ("Second reading, passed, yeas 59 nays 31"); otherwise None. The modal's status line
    can describe the emergency clause instead: SB 2158's House roll call (59-31) reads "Failed in House"
    because the clause needed two thirds, while the bill passed (its action row, and the governor signed it)."""
    match = ACTION_RESULT.search(row_text)
    if not match or (int(match["yes"]), int(match["no"])) != (yes, no):
        return None
    return "pass" if match["word"].lower() in ("passed", "adopted") else "fail"


# OPEN-901: the legislature publishes a veto-override vote as a bill action with its tally and a journal page,
# but no vote modal (so no names): "Veto sustained, yeas 45 nays 48" (the override failed) and "Passed over veto,
# yeas 45 nays 2" (the chamber voted to override). ND needs two thirds of each house, which "sustained" records
# as a failure. Every 2025 one is a whole-bill override (5 votes on HB 1540, SB 2160, SB 2261, SB 2307).
OVERRIDE_ACTION = re.compile(
    r"^(?P<outcome>veto sustained|passed over veto), yeas (?P<yes>\d+) nays (?P<no>\d+)$",
    re.I,
)
# A governor's item veto ("Signed by Governor, but item veto"): an override of it would be a line-item
# override, which does not count as passage (Ramon, 2026-11-20), so it is labelled "veto-override" instead.
ITEM_VETO_ACTION = re.compile(r"\bitem veto\b", re.I)


def override_votes(bill_id, bill_chamber, actions, action_url, session):
    """One count-only vote per override action of a bill's history."""
    line_item = any(ITEM_VETO_ACTION.search(a["description"]) for a in actions)
    for action in actions:
        match = OVERRIDE_ACTION.match(action["description"].strip())
        if not match or not action["chamber"]:
            continue
        motion = f"Motion for Veto Override on {bill_id}"
        date = parser.parse(action["date"]).strftime("%Y-%m-%d")
        chamber = "lower" if action["chamber"] == "House" else "upper"
        vote = VoteEvent(
            chamber=chamber,
            start_date=date,
            motion_text=motion,
            result="pass" if match["outcome"].lower() == "passed over veto" else "fail",
            legislative_session=session,
            classification=["veto-override"]
            if line_item
            else vote_classification(motion),
            bill=bill_id,
            bill_chamber=bill_chamber,
        )
        vote.dedupe_key = f"{action_url}#veto-override-{chamber}-{date}"
        vote.add_source(action_url)
        vote.set_count("yes", int(match["yes"]))
        vote.set_count("no", int(match["no"]))
        yield vote


# OPEN-1474: a chamber's last passage vote after a conference report or a concurrence (or a vote the site
# gives no modal) is published only as a bill action with its tally and a journal page ("Second reading,
# failed to pass, yeas 5 nays 39", HJ/SJ page link), with no roll call and so no names. Without it the
# chamber's earlier roll call stayed its counted vote: HB 1377 Senate counted 46-1 passed when the Senate's
# last vote failed 5-39. Same shape as the veto overrides above, so the same count-only vote.
SECOND_READING_ACTION = re.compile(
    r"^Second reading, (?P<word>passed|adopted|failed)\b.*?\byeas (?P<yes>\d+) nays (?P<no>\d+)\b",
    re.I,
)


def second_reading_votes(
    bill_id, bill_chamber, actions, roll_calls, action_url, session
):
    """One count-only passage vote per "Second reading" action on a day this chamber has no roll call on the
    page (`roll_calls` holds the chamber and day of each). A day that has one is left to it: the site's
    action row and its roll call disagreeing on a tally (SB 2018 House 04/24) is not a missing vote."""
    seen = set()
    for action in actions:
        match = SECOND_READING_ACTION.match(action["description"].strip())
        if not match or not action["chamber"]:
            continue
        chamber = "lower" if action["chamber"] == "House" else "upper"
        date = parser.parse(action["date"]).date()
        yes, no = int(match["yes"]), int(match["no"])
        if (chamber, date) in roll_calls:
            continue
        key = (chamber, date, yes, no)
        if key in seen:
            continue
        seen.add(key)
        motion = f"Motion for Final Passage on {bill_id}"
        vote = VoteEvent(
            chamber=chamber,
            start_date=date.isoformat(),
            motion_text=motion,
            result="pass" if match["word"].lower() in ("passed", "adopted") else "fail",
            legislative_session=session,
            classification=vote_classification(motion),
            bill=bill_id,
            bill_chamber=bill_chamber,
        )
        vote.dedupe_key = f"{action_url}#second-reading-{chamber}-{date}-{yes}-{no}"
        vote.add_source(action_url)
        vote.set_count("yes", yes)
        vote.set_count("no", no)
        yield vote


def site_session(session):
    """OPEN-746: the Legislative Assembly whose bill list holds a session's bills on ndlegis.gov
    ("69-2025") and the tag the site gives each of that session's bills (`session_id`, "202502"
    for the Special Session of January 2026). A special session names both in its `extras`; a
    regular session's are its identifier and start year ("69-2025", "202501")."""
    extras = session.get("extras", {})
    year = session["start_date"][:4]
    return (
        extras.get("assembly", f"{session['identifier']}-{year}"),
        extras.get("site_session_id", f"{year}01"),
    )


class BillList(JsonPage):
    categorizer = NDCategorizer()
    member_name_re = re.compile(r"^(Sen\.|Rep\.)\s*(.+),\s(.+)")
    comm_name_re = re.compile(r"^(House|Senate)\s*(.+)")
    version_name_re = re.compile(r"introduced|engrossment|enrollment")
    members_cache = {}
    title_re = re.compile(r"^(Representative|Senator)\s+")

    _tz = pytz.timezone("US/Central")

    def __init__(self, input_data, scraper=None):
        super().__init__()
        self.input = input_data
        # OPEN-1199: the scraper whose client reads the roll-call and member pages (see `fetch_page`)
        self.scraper = scraper
        self.source = self.create_source_url()

    def create_source_url(self):
        """
        Returns the API URL of the bill list of the session's Legislative Assembly.
        """
        return (
            f"https://ndlegis.gov/api/assembly/"  # noqa: E231
            f"{self.input.get('assembly')}/data/bills.json"
        )

    def get_voter_name_from_url_request(self, url: str) -> str:
        """
        Description:
            Get the full name from URL Request

        Example:
            - https://ndlegis.gov/biography/liz-conmy -> Liz Conmy
            - https://ndlegis.gov/biography/randy-a-schobinger -> Randy A. Schobinger

        """
        if url in self.members_cache:
            return self.members_cache[url]

        html_content = fetch_page(self.scraper, url)
        doc = lxml.html.fromstring(html_content)
        doc.make_links_absolute(url)

        fullname = doc.xpath("string(//h1)").strip()

        if fullname == "":
            # at least one ND biography page is returning 404 as of 1/15/25
            # so here's a dumb fallback to get name literally from the URL
            url_name = url.replace("https://ndlegis.gov/biography/", "")
            name_with_spaces = url_name.replace("-", " ")
            fullname = name_with_spaces.title()

        # OPEN-722: return the same title-stripped name that is cached; returning the raw <h1> text
        # gave each member's first roll call of a run "Representative X" / "Senator X", matching no one.
        # Only a leading title word is removed, never one inside the name.
        name = self.title_re.sub("", fullname).strip()
        self.members_cache[url] = name

        return name

    def process_page(self):
        json_response = self.response.json()
        bills = json_response.get("bills")
        for bill_key in bills.keys():
            bill_data = bills[bill_key]
            bill_id = bill_data["name"]
            # OPEN-746: the assembly's list holds its regular session's bills and its special
            # sessions'; keep only this session's, by the site's own tag on the bill. Its roll
            # calls, read from its own bill-actions page below, go with it.
            if bill_data.get("session_id") != self.input.get("site_session_id"):
                continue

            bill_type_abbr = bill_id[0:3].strip()
            bill_type = "bill"
            if bill_type_abbr in ("HR", "SR"):
                bill_type = "resolution"
            if bill_type_abbr in ("HCR", "SCR"):
                bill_type = "concurrent resolution"
            if bill_type_abbr in ("HMR", "SMR"):
                bill_type = "memorial"

            bill = Bill(
                identifier=bill_id,
                legislative_session=self.input.get("session"),
                title=bill_data["title"],
                chamber="lower" if bill_data["chamber"] == "House" else "upper",
                classification=bill_type,
            )

            bill.add_source(bill_data["url"], note="HTML bill detail page")
            bill.add_source(self.source.url, note="JSON page of session bills")

            if bill_data["summary"]:
                bill.add_abstract(bill_data["summary"], note="summary")

            chambers = {
                "House": "lower",
                "Senate": "upper",
            }

            sponsors_list = bill_data["sponsors"]

            for sponsor in sponsors_list:
                primary = True if sponsor["primary"] else False
                entity_types = {
                    "legislator": "person",
                    "committee": "organization",
                }
                chamber_val = sponsor["chamber"]
                sponsor_chamber = (
                    chambers[chamber_val] if chamber_val else "legislature"
                )
                raw_sponsor_name = sponsor["name"]
                chamber_comm_match = self.comm_name_re.search(raw_sponsor_name)
                member_match = self.member_name_re.search(raw_sponsor_name)
                if chamber_comm_match:
                    sponsor_name = chamber_comm_match.groups()[1]
                elif member_match:
                    last, first = member_match.groups()[1:]
                    sponsor_name = f"{first} {last}"
                else:
                    sponsor_name = raw_sponsor_name

                bill.add_sponsorship(
                    name=sponsor_name,
                    classification="primary" if primary else "cosponsor",
                    entity_type=entity_types[sponsor["type"]],
                    primary=primary,
                    chamber=sponsor_chamber,
                )

            action_list = bill_data["actions"]
            for action in action_list:
                chamber_val = action["chamber"]
                actor = chambers[chamber_val] if chamber_val else "legislature"
                description = action["description"]
                classifier = self.categorizer.categorize(description)
                bill.add_action(
                    description=description,
                    date=parser.parse(action["date"]).strftime("%Y-%m-%d"),
                    chamber=actor,
                    classification=classifier["classification"],
                )

            version_list = bill_data["versions"]
            for version in version_list:
                description = version["description"]
                if description == "":
                    description = version["document_url"].split("/")[-1]
                version_match = self.version_name_re.search(description.lower())
                if version_match:
                    bill.add_version_link(
                        note=description,
                        url=version["document_url"],
                        media_type="application/pdf",
                    )
                else:
                    bill.add_document_link(
                        note=description,
                        url=version["document_url"],
                        media_type="application/pdf",
                    )

            yield bill

            # Get bill-actions url from bill-overview url
            action_url = (
                bill_data["url"]
                .replace("/bo", "/ba")
                .replace("bill-overview", "bill-actions")
            )

            html_content = fetch_page(self.scraper, action_url)
            doc = lxml.html.fromstring(html_content)
            doc.make_links_absolute(action_url)
            votes_list = doc.xpath(
                '//div[@aria-labelledby="vote-modal"]//div[@class="modal-content"]'
            )
            votes_seen_for_bill = []
            roll_calls = set()
            for vote_modal in votes_list:
                motion_text = (
                    vote_modal.xpath('.//h5[@class="modal-title"]')[0]
                    .text_content()
                    .strip()
                )
                modal_id = vote_modal.xpath("../..")[0].attrib["id"]
                # OPEN-757: the modal id is the site's roll-call id ("vote-modal-202501S01000": session,
                # chamber, roll-call number), so it is the vote's dedupe_key, with the page URL (assembly,
                # bill). Without a key the importer matches on motion text + time + chamber, and HB 1015's
                # two Senate division roll calls (04/22/2025 01:47 PM) collided and stopped the load.
                dedupe_key = f"{action_url}#{modal_id}"
                if dedupe_key in votes_seen_for_bill:
                    # at least one ND bill has duplicate votes
                    # so skip if we have seen this vote already
                    self.logger.warning(
                        f"Skipped duplicate vote {modal_id} on {bill_id}"
                    )
                    continue
                else:
                    votes_seen_for_bill.append(dedupe_key)
                date = parser.parse(
                    vote_modal.xpath(
                        './/div[@class="modal-body"]/span[@class="float-right"]'
                    )[0]
                    .text_content()
                    .strip()
                )
                start_date = self._tz.localize(date)
                status = (
                    vote_modal.xpath('.//div[@class="modal-body"]/span[@class="bold"]')[
                        0
                    ]
                    .text_content()
                    .strip()
                )
                chamber = "lower" if "house" in status.lower() else "upper"
                status = "pass" if "passed" in status.lower() else "fail"
                motion = f"Motion for {motion_text} on {bill_id}"
                vote = VoteEvent(
                    chamber=chamber,
                    start_date=start_date,
                    motion_text=motion,
                    result=status,
                    legislative_session=self.input.get("session"),
                    classification=vote_classification(motion),
                    bill=bill_id,
                    bill_chamber="lower" if bill_id[0] == "H" else "upper",
                )
                vote.dedupe_key = dedupe_key
                vote.add_source(action_url)
                yes_count = (
                    vote_modal.xpath(
                        './/div[@class="modal-body"]/div[./h6[contains(., "Yea")]]/h6'
                    )[0]
                    .text_content()
                    .strip()
                    .split(" ")[0]
                )
                no_count = (
                    vote_modal.xpath(
                        './/div[@class="modal-body"]/div[./h6[contains(., "Nay")]]/h6'
                    )[0]
                    .text_content()
                    .strip()
                    .split(" ")[0]
                )
                other_count = (
                    vote_modal.xpath(
                        './/div[@class="modal-body"]/div[./h6[contains(., "Absent")]]/h6'
                    )[0]
                    .text_content()
                    .strip()
                    .split(" ")[0]
                )

                # OPEN-901: the bill action row that holds this roll call decides its result when it
                # states one with the same tally (the modal can speak for an emergency clause).
                action_cells = vote_modal.xpath("ancestor::tr[1]/td[3]")
                row_result = action_cells and result_from_action_row(
                    " ".join(action_cells[0].text_content().split()),
                    int(yes_count),
                    int(no_count),
                )
                if row_result and row_result != vote.result:
                    self.logger.warning(
                        f"{bill_id} {modal_id}: the page's status says {vote.result}, its action row says {row_result}"
                    )
                    vote.result = row_result
                vote.set_count("yes", int(yes_count))
                vote.set_count("no", int(no_count))
                roll_calls.add((chamber, start_date.date()))
                vote.set_count("other", int(other_count))
                for vote_link in vote_modal.xpath(
                    './/div[@class="modal-body"]/div[./h6[contains(., "Yea")]]//a'
                ):
                    voter_url = vote_link.attrib["href"]
                    voter_name = self.get_voter_name_from_url_request(voter_url)
                    vote.yes(voter_name)
                for vote_link in vote_modal.xpath(
                    './/div[@class="modal-body"]/div[./h6[contains(., "Nay")]]//a'
                ):
                    voter_url = vote_link.attrib["href"]
                    voter_name = self.get_voter_name_from_url_request(voter_url)
                    vote.no(voter_name)
                for vote_link in vote_modal.xpath(
                    './/div[@class="modal-body"]/div[./h6[contains(., "Absent")]]//a'
                ):
                    voter_url = vote_link.attrib["href"]
                    voter_name = self.get_voter_name_from_url_request(voter_url)
                    vote.vote("other", voter_name)

                yield vote

            yield from second_reading_votes(
                bill_id,
                "lower" if bill_id[0] == "H" else "upper",
                action_list,
                roll_calls,
                action_url,
                self.input.get("session"),
            )
            yield from override_votes(
                bill_id,
                "lower" if bill_id[0] == "H" else "upper",
                action_list,
                action_url,
                self.input.get("session"),
            )


class NDBillScraper(Scraper):
    def scrape(self, session=None):
        (found,) = [
            i
            for i in self.jurisdiction.legislative_sessions
            if i["identifier"] == session
        ]
        assembly, site_session_id = site_session(found)
        logging.getLogger("scrapelib").setLevel(logging.WARNING)
        bill_list = BillList(
            {
                "session": session,
                "assembly": assembly,
                "site_session_id": site_session_id,
            },
            scraper=self,
        )
        # OPEN-1199: the list is read through this scraper too, so the recorded layer sees it. It was read by
        # spatula's own client, which never retried (this scraper's 6 retries of 30 s would be new): one attempt.
        self.retry_attempts = 0
        yield from bill_list.do_scrape(scraper=self)
