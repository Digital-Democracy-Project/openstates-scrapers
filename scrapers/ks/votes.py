import datetime
import re
import time
from urllib.parse import unquote

import lxml.html

from classify_motion import classify_motion
from openstates.scrape import Scraper, VoteEvent


# OPEN-1609 (Ramon 2026-12-11, "Bills and constitutional amendments only"): the scorecard counts bills (HB, SB) and the
# concurrent resolutions that propose an amendment to the Kansas constitution; every other resolution (a convention-of-
# states application, the joint rules, a tribute, a disaster-emergency ratification) and every single-chamber resolution
# (HR, SR: chamber rules, gaming-compact approvals) is not counted. An amendment-proposing resolution and a statement
# have the same roll-call wording ("Final Action - Adopted"), so only the title tells them apart. The four wordings of
# the 2025-2026 titles: "Proposing an amendment to section 1 of article 5 of the constitution ..." (HCR 5004),
# "Proposing to amend section 1 of article 11 of the constitution ..." (HCR 5008, 5011, SCR 1603, 1616), "Proposing to
# amend the Kansas Constitution to repeal ..." (SCR 1609), "Proposing a constitutional amendment to provide ..." (SCR 1611).
# The title is the vote page's short title; a roll call whose page shows something else (a Committee of the Whole
# amendment) is not a vote the action rule labels passage anyway, and a title nobody read stays unlabelled.
CONCURRENT_RESOLUTION = re.compile(r"^[HS]CR\b", re.IGNORECASE)
SINGLE_CHAMBER_RESOLUTION = re.compile(r"^[HS]R\b", re.IGNORECASE)
AMENDMENT_PROPOSING_TITLE = re.compile(
    r"^proposing (?:(?:an amendment to|to amend)\b.*\bconstitution\b|a constitutional amendment\b)",
    re.IGNORECASE,
)


# OPEN-1667: the roll-call file's name in the vote's source URL starts with its number, "vote_151_SB339.odt" (Senate) or
# "0074_HB2711.odt" (House); numbers run in the order the chamber took the votes, per chamber and per year of the biennium.
FILE_NUMBER = re.compile(r"/vote_records/(?:vote_)?(\d+)_")


def vote_file_number(link):
    """The number the vote's file name starts with, as a plain whole number (no leading zeros), or None when the URL has
    none (never guessed)."""
    found = FILE_NUMBER.search(unquote(link or ""))
    return str(int(found.group(1))) if found else None


class KSVoteScraper(Scraper):
    BASE_URL = "https://www.kslegislature.gov"

    def scrape(self, session=None):
        meta = next(
            each
            for each in self.jurisdiction.legislative_sessions
            if each["identifier"] == session
        )

        # Kansas' redesigned site stores votes under biennium-specific
        # URLs such as:
        #   /b2025_26/votes/
        #   /b2023_24/votes/
        #
        # Convert the OpenStates session identifier (2025-2026)
        # into the site biennium format (b2025_26).
        years = meta["identifier"].split("-")
        biennium = f"b{years[0]}_{years[1][-2:]}"

        page = 1

        while True:
            # Vote listings are loaded via the HTMX fragment endpoint.
            # Paginate until no vote rows are returned.
            list_url = (
                f"{self.BASE_URL}/{biennium}/votes/fragment/"
                f"?page={page}&per_page=20"
            )

            try:
                response = self.get(list_url)
            except Exception as e:
                self.warning(f"Failed to fetch vote listing page {page}: {e}")
                break

            doc = lxml.html.fromstring(response.text)

            vote_rows = doc.xpath("//tr[@data-href]")

            if not vote_rows:
                break

            for row in vote_rows:
                bill = row.xpath(".//td[@data-label='Measure']//a/text()")
                bill = bill[0].strip() if bill else None

                vote_url = row.attrib["data-href"]

                if not vote_url.startswith("http"):
                    vote_url = f"{self.BASE_URL}{vote_url}"

                # The list names what each vote was ("Conference Committee Report was
                # adopted;", "Motion to concur with amendments failed;"); the vote page
                # only carries the bill's short title. The label comes from this text.
                action = re.sub(
                    r"\s+",
                    " ",
                    row.xpath("string(.//td[@data-label='Action'])"),
                ).strip()

                yield from self.parse_vote(
                    bill,
                    vote_url,
                    session,
                    action,
                )

            # Past the last page the site keeps returning the last page's
            # rows, so stop when there is no link to the next page.
            if not doc.xpath(f'//a[contains(@hx-get, "?page={page + 1}&")]'):
                break

            page += 1

    @staticmethod
    def vote_result(action, yes_count, no_count):
        """OPEN-1583: a veto override needs two-thirds, so its result is the list's own word, not yeas > nays
        (HB 2626, House 81-42: "Motion to override veto failed; Veto sustained"). Every other vote: yeas > nays."""
        if re.match(
            r"\s*Motion to override veto failed\b", action or "", re.IGNORECASE
        ):
            return "fail"
        if re.match(
            r"\s*Motion to override veto prevailed\b", action or "", re.IGNORECASE
        ):
            return "pass"
        # OPEN-1609: a rejected conference report is a failed vote whatever the tally says (a constitutional
        # amendment's report needs two thirds: SCR 1603, House 69-54, "Conference Committee Report not adopted")
        if re.match(
            r"\s*Conference Committee Report not adopted\b", action or "", re.IGNORECASE
        ):
            return "fail"
        return "pass" if yes_count > no_count else "fail"

    @staticmethod
    def vote_labels(bill, title, action):
        """The vote's motion_classification: the list's Action text decides (motion_classification.yaml, "ks"), except that
        a resolution is passage only when it proposes a constitutional amendment (OPEN-1609, see above)."""
        labels = classify_motion("ks", action)
        bill = (bill or "").strip()
        if SINGLE_CHAMBER_RESOLUTION.match(bill):
            return []
        if CONCURRENT_RESOLUTION.match(bill) and not AMENDMENT_PROPOSING_TITLE.match(
            (title or "").strip()
        ):
            return []
        return labels

    def parse_vote(self, bill, link, session, action=""):
        response = None

        # Kansas occasionally resets SSL connections while processing
        # large numbers of requests. Retry before skipping a vote.
        for attempt in range(10):
            try:
                response = self.get(
                    link,
                    timeout=60,
                )
                break

            except Exception as e:
                self.warning(f"Attempt {attempt + 1}/10 failed for {link}: {e}")
                time.sleep(10)

        if response is None:
            self.warning(f"Skipping vote after repeated failures: {link}")
            return

        text = response.text

        if "Page Not Found" in text or "Page Unavailable" in text:
            self.warning(f"Missing vote page: {link}")
            return

        if "502: Bad gateway" in text:
            self.warning(f"Bad gateway error, skipping {bill} at {link}")
            return

        doc = lxml.html.fromstring(text)

        # The motion/short title lives in the vote hero's short-title span.
        # Older/alternate layouts used a "list-hero-sub" paragraph, so fall
        # back to that when the primary element is absent.
        motion_text = doc.xpath(
            "string(//span[contains(@class,'vote-hero-shorttitle')])"
        ).strip()

        if not motion_text:
            motion_text = doc.xpath(
                "string(//p[contains(@class,'list-hero-sub')])"
            ).strip()

        # Fall back to the roll call heading so votes are never emitted with
        # an empty motion_text.
        if not motion_text:
            motion_text = doc.xpath(
                "string(//h1[contains(@class,'list-hero-title')])"
            ).strip()

        chamber_text = doc.xpath(
            "string(//span[contains(@class,'list-kicker')])"
        ).strip()

        vote_date = None

        # Vote metadata contains both icon text and actual date text,
        # e.g. "event April 10, 2026". Extract only the date portion.
        for item in doc.xpath("//span[contains(@class,'vote-hero-meta-item')]"):
            item_text = " ".join(item.xpath(".//text()")).strip()

            match = re.search(
                r"([A-Za-z]+ \d{1,2}, \d{4})",
                item_text,
            )

            if match:
                vote_date = datetime.datetime.strptime(
                    match.group(1),
                    "%B %d, %Y",
                )
                break

        if vote_date is None:
            self.warning(f"No date found for {link}")
            return

        chamber = "upper" if "Senate" in chamber_text else "lower"

        yes_count = 0
        no_count = 0
        absent_count = 0

        # Kansas displays tally counts as:
        #   Yea
        #   Nay
        #   Other
        #
        # The "Other" bucket currently corresponds to absent members.
        for box in doc.xpath("//div[contains(@class,'vote-tally-num')]"):
            label = (
                box.xpath("string(.//span[contains(@class,'vote-tally-num-label')])")
                .strip()
                .lower()
            )

            value_text = box.xpath(
                "string(.//span[contains(@class,'vote-tally-num-value')])"
            ).strip()

            try:
                count = int(value_text)
            except ValueError:
                continue

            if label == "yea":
                yes_count = count
            elif label == "nay":
                no_count = count
            elif label == "other":
                absent_count = count

        members = doc.xpath("//li[contains(@class,'vote-member')]")

        if not members:
            self.warning(f"No votes found for {link}")
            return

        # Kansas bills are stored under the chamber they started in, which is
        # the first letter of the bill id (SB 430, SCR 1616 -> upper; HB 2535,
        # HCR 5008 -> lower). Without it the importer looks for the bill under
        # "legislature", finds none, and drops the vote without a word.
        bill_chamber = None
        if bill:
            bill_chamber = "upper" if bill.upper().startswith("S") else "lower"

        vote = VoteEvent(
            bill=bill,
            bill_chamber=bill_chamber,
            start_date=vote_date.strftime("%Y-%m-%d"),
            chamber=chamber,
            motion_text=motion_text,
            legislative_session=session,
            result=self.vote_result(action, yes_count, no_count),
            classification=self.vote_labels(bill, motion_text, action),
        )

        vote.dedupe_key = link

        vote.set_count("yes", yes_count)
        vote.set_count("no", no_count)
        vote.set_count("absent", absent_count)

        vote.add_source(link)

        # OPEN-1667: two votes on one bill in one chamber on one day (SB 339, Senate, 2026-03-10) can only be told apart by
        # the file number; the broker reads a key ending "rollcall-num" to order them (higher is later).
        file_number = vote_file_number(link)
        if file_number is not None:
            chamber_word = "senate" if chamber == "upper" else "house"
            vote.extras[f"{chamber_word}-rollcall-num"] = file_number

        # Individual member votes are stored as:
        #   data-status="yea"
        #   data-status="nay"
        #   data-status="absent"
        for member in members:
            status = member.attrib.get(
                "data-status",
                "",
            ).lower()

            name = member.xpath(
                "string(.//span[contains(@class,'vote-member-name')]//a)"
            ).strip()

            # Remove chamber prefix to match legislator names
            # already present in OpenStates.
            name = re.sub(
                r"^(Rep\.|Sen\.)\s*",
                "",
                name,
            )

            if status == "yea":
                vote.vote("yes", name)
            elif status == "nay":
                vote.vote("no", name)
            elif status == "absent":
                vote.vote("absent", name)
            else:
                vote.vote("other", name)

        yield vote
