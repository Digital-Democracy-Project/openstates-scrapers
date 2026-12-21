# import datetime as dt
import dateutil
import re
import lxml.html

# import scrapelib
# import json
# import math
import pytz
from openstates.scrape import Scraper, Bill, VoteEvent
from openstates.scrape.popolo import pseudo_organization
from openstates.data.common import VOTE_OPTIONS
from utils import LXMLMixin, presiding_officers
from classify_motion import classify_motion

from .actions import Categorizer

CO_URL_BASE = "https://leg.colorado.gov"

CHAMBERS = {
    "upper": "Senate",
    "lower": "House",
}

ACTION_CHAMBERS = {
    "Senate": "upper",
    "House": "lower",
    "Governor": "executive",
    # OPEN-1725: the conference committee's actor ("ConfComm" on the page) is a joint body, but "joint" is not an
    # organization classification core accepts, so core silently skipped every bill carrying such an action (five
    # 2026A bills never stored). "legislature" is what the committee's votes use (OPEN-1565) and core accepts.
    "Joint": "legislature",
}

BILL_CHAMBERS = {
    "H": "lower",
    "S": "upper",
}

# OPEN-1565: committee headings of a joint body, whose members are senators and representatives; the vote is the
# whole legislature's, so core matches its voters in either chamber (OPEN-608, as Oregon's joint committees)
JOINT_COMMITTEE = re.compile(r"^(Conference Committee|Committee on Legal Services)\b")

# OPEN-1565: the Senate roll prints its presiding officer as "President"; who that is comes from the manifest
# (votes.senate_president_by_session, utils/presiding_officers.py), as Louisiana and Rhode Island do
PRESIDING_OFFICERS = {"President": ("upper", "senate_president_by_session")}

# OPEN-1706: a floor roll call's page address ends in the legislature's own roll-call id (bill_votes/29577). The ids rise in
# step with the order the votes were taken (stored 2026A: 267 of 268 same-day groups with a known motion order agree, the one
# other is the interleaved "PERM" motions; the scraper reads no time from the page), so the id orders two same-day votes the stored
# date cannot; the broker reads a key ending "rollcall-num" and takes the higher as the later vote
ROLL_CALL_ID = re.compile(r"/bill_votes/(\d+)(?:[/?#]|$)")

# OPEN-1779: a committee also records an amendment vote as the bare code ("L.004", "J.001"), as "Amendment J.003" or as a
# conceptual amendment ("Adopt a conceptual amendment to amendment L.002 ...", "This is a conceptual amendmen:reverse ...";
# the legislature's own text drops the final "t" in that one, so the match stops at "amendmen")
AMENDMENT_MOTION = re.compile(
    r"(adopt amendment|amd|amend)\b|amendment [a-z]\.\d+|[a-z]\.\d{3}$|(adopt |this is )?a conceptual amendmen",
    re.I,
)

# OPEN-1782 (Ramon, /ask-me 2026-12-20: "Yes: same shape as Utah and North Carolina"): the Committee of the Whole is the whole
# chamber voting on whether a bill goes to third reading (Senate Rule 25(f), House Rule 32(h)), and its roll call is labelled
# "COW * (S.001)" (an amendment's id, not a word that says passage), so it stays unlabelled (the co block of
# config/motion_classification.yaml). A bill the chamber kills there has no third reading, so its lost vote is the chamber's
# vote on the bill, as Utah (ut/bills.py settle_second_readings, OPEN-875), North Carolina (nc/bills.py vote_classification,
# OPEN-572) and Montana (mt/bills.py settle_failed_second_readings, OPEN-1772) count it. The vote belongs to the bill's own
# "<Chamber> Second Reading Lost" action (the page lists no link between a vote and an action, so the day and chamber
# are the key): 19 other failed COW votes on bills that later passed share the same text and must stay unlabelled. Bills
# only (HB, SB; Ramon's bills-only rule of 2026-12-11): a resolution's second reading is not counted.
SECOND_READING_LOST = re.compile(r"^(Senate|House) Second Reading Lost\b")
COW_MOTION = re.compile(r"^COW\b")
BILL_ONLY = re.compile(r"^[HS]B\s")


def settle_second_reading_lost(bill, votes):
    """Gives the passage label to the chamber's last roll call of the day its bill's "Second Reading Lost" action names,
    unless a passage roll call of that chamber on that day or later follows (a bill lost and then passed on
    reconsideration, or one that went on to a third reading, is decided by that vote). `votes` are all the roll calls
    scraped for `bill`, floor and committee."""
    if not BILL_ONLY.match(bill.identifier or ""):
        return
    lost_on = {}  # chamber -> date of its last "Second Reading Lost" action
    for action in bill.actions:
        found = SECOND_READING_LOST.match(action["description"])
        if found:
            chamber = ACTION_CHAMBERS[found.group(1)]
            lost_on[chamber] = max(lost_on.get(chamber, action["date"]), action["date"])
    for chamber, when in lost_on.items():
        organization = pseudo_organization(None, chamber, "legislature")
        in_chamber = [
            (position, vote)
            for position, vote in enumerate(votes)
            if vote.organization == organization
        ]
        if any(
            "passage" in vote.motion_classification and vote.start_date >= when
            for _, vote in in_chamber
        ):
            continue
        candidates = [
            (position, vote)
            for position, vote in in_chamber
            if vote.start_date == when
            and vote.result == "fail"
            and not vote.motion_classification
            and COW_MOTION.match(vote.motion_text)
        ]
        if candidates:
            # two roll calls of one day: the later is the reconsideration (OPEN-1706 roll-call id, else page order)
            def order(item):
                position, vote = item
                ids = [
                    int(v)
                    for k, v in vote.extras.items()
                    if k.endswith("-rollcall-num")
                ]
                return (ids[0] if ids else -1, position)

            max(candidates, key=order)[1].motion_classification = ["passage"]


HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    # A browser-like Accept header is required: the CO site's bot protection
    # returns HTTP 406 for detail-page GETs that omit it.
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Upgrade-Insecure-Requests": "1",
}


class COBillScraper(Scraper, LXMLMixin):
    _tz = pytz.timezone("US/Mountain")
    categorizer = Categorizer()
    session_name = ""
    bill_year = ""
    page_number = 1
    max_pages = 2

    def scrape(self, chamber=None, session=None):
        # If you need to scrape an individual bill for testing
        # yield from self.scrape_bill("https://leg.colorado.gov/bills/HB26-1362", "2026")

        # Throttle requests to avoid HTTP 429 from leg.colorado.gov.
        # The site rate-limits aggressive scrapers; 30 RPM keeps us well under
        # the threshold observed in production (429s at ~60 RPM).
        self.requests_per_minute = 30

        # TODO: there's a better way to do this
        for i in self.jurisdiction.legislative_sessions:
            if i["identifier"] == session:
                self.session_name = i["_scraped_name"]
                # we need this for session laws
                self.bill_year = str(dateutil.parser.parse(i["start_date"]).year)

        while self.page_number <= self.max_pages:
            yield from self.scrape_bill_list(
                session, self.session_name, self.page_number, chamber
            )

    def scrape_bill_list(
        self, session: str, session_name: str, pageNumber: int = 1, chamber: str = None
    ):
        self.info(f"Scraping page {self.page_number}")
        url = "https://leg.colorado.gov/bills/bill-search"
        data = {
            "q": "",
            "sessions[]": session_name,
            "show_filters": "",
            "sort": "Last Action Descending",
            "page": pageNumber,
        }

        if chamber:
            data["chambers[]"] = CHAMBERS[chamber]

        page = self.post(url, data=data, headers=HEADERS).content
        page = lxml.html.fromstring(page)
        page.make_links_absolute(url)

        if len(page.cssselect("button.pagination-button")) == 1:
            self.max_pages = 1
        else:
            self.max_pages = int(page.cssselect("button[data-page]")[-1].text_content())

        for row in page.cssselect("a.all-bills-data-heading"):
            yield from self.scrape_bill(row.xpath("@href")[0], session)

        self.page_number += 1

    def clean(self, text):
        if type(text) is list:
            return text[0].text_content().strip()
        return text.text_content().strip()

    def scrape_bill(self, url: str, session: str):
        page = self.get(url, headers=HEADERS).content
        page = lxml.html.fromstring(page)
        page.make_links_absolute(url)

        bill_title = self.clean(page.cssselect("div.full-bill-topic h1"))
        bill_number = self.clean(page.cssselect("span.bill-detail-bill-number-tag"))

        # convert from SB25-300 or SB24B-300 to SB 300
        match = re.search(r"\d+[A-Z]?\-", bill_number, re.IGNORECASE)
        if match:
            parts = bill_number.split(match.group(0))
            bill_number = f"{parts[0]} {parts[1]}"

        chamber = BILL_CHAMBERS[bill_number[0:1]]

        bill = Bill(
            bill_number, legislative_session=session, chamber=chamber, title=bill_title
        )

        summary_elems = page.cssselect("div.bill-detail-bill-summary")
        # Some bills do not have a summary shown on the page
        if len(summary_elems) > 0:
            summary = summary_elems[0].text_content().strip()
            if len(summary) > 0:
                bill.add_abstract(summary, "summary")

        self.scrape_actions(bill, page)
        self.scrape_amendments(bill, page)
        self.scrape_documents(bill, page)
        self.scrape_laws(bill, page)
        self.scrape_sponsors(bill, page)
        self.scrape_subjects(bill, page)
        self.scrape_versions(bill, page)

        # held back until the bill's last roll call is known (OPEN-1782)
        votes = list(self.scrape_votes(bill, page, chamber))
        settle_second_reading_lost(bill, votes)
        yield from votes

        bill.add_source(url)

        yield bill

    def scrape_actions(self, bill: Bill, page: lxml.html.HtmlElement):
        # The page lists a bill's history newest first, a day's actions included, and gives a date only. Read it oldest
        # first: reverse the page order, then a stable sort on the date, so a day keeps its reversed page order and the
        # few rows entered out of date sequence land by date (OPEN-1571, as OPEN-528 for Alabama).
        rows = []
        for row in page.cssselect("div#bill-histories tbody tr"):
            action_date = dateutil.parser.parse(
                self.clean(row.xpath("td[1]/span"))
            ).date()
            rows.append((action_date, row))
        rows.reverse()
        rows.sort(key=lambda item: item[0])

        for action_date, row in rows:
            actor = self.clean(row.xpath("td[2]/span"))

            if actor == "ConfComm":
                actor = "Joint"

            actor = ACTION_CHAMBERS[actor]
            action_text = self.clean(row.xpath("td[3]/span"))

            action_class = self.categorizer.categorize(action_text)

            action = bill.add_action(
                action_text,
                action_date,
                chamber=actor,
                classification=action_class["classification"],
            )

            if "committees" in action_class:
                for com in action_class["committees"]:
                    action.add_related_entity(com, entity_type="organization")

    def scrape_amendments(self, bill: Bill, page: lxml.html.HtmlElement):
        for row in page.cssselect("div#bill-activity-amendments tbody tr"):
            title = self.clean(row.xpath("td[2]/span"))
            title = f"Amendment {title}"
            published = dateutil.parser.parse(
                self.clean(row.xpath("td[1]/span"))
            ).date()
            bill.add_document_link(
                title,
                row.xpath("td[5]/span/a/@href")[0],
                date=published,
                media_type="application/pdf",
            )

    def scrape_documents(self, bill: Bill, page: lxml.html.HtmlElement):
        # committee reports
        for row in page.xpath("//a[contains(text(), 'Committee Report')]"):
            title = row.xpath("@aria-label")[0].replace("View ", "").strip()
            url = row.xpath("@href")[0].strip()
            bill.add_document_link(
                title,
                url,
                media_type="text/html",
                classification="committee-report",
            )

            if row.xpath("span/a[contains(@class,'ext-link-pdf')]"):
                bill.add_document_link(
                    title,
                    row.xpath("span/a[contains(@class,'ext-link-pdf')]")[0].strip(),
                    media_type="application/pdf",
                    classification="committee-report",
                )

        # fiscal notes
        for row in page.cssselect("div#bill-files-fiscal tbody tr"):
            title = self.clean(row.xpath("td[2]/span"))
            title = title.replace("FN", "Fiscal Note ")
            published = dateutil.parser.parse(
                self.clean(row.xpath("td[1]/span"))
            ).date()
            bill.add_document_link(
                title,
                row.xpath("td[3]/span/a/@href")[0],
                date=published,
                media_type="application/pdf",
                classification="fiscal-note",
            )

    def scrape_laws(self, bill: Bill, page: lxml.html.HtmlElement):
        for row in page.cssselect("div#bill-activity-session-laws tbody tr"):
            if self.clean(row.xpath("td[1]/span")):
                effective = dateutil.parser.parse(
                    self.clean(row.xpath("td[1]/span"))
                ).date()
            else:
                effective = None
            chapter = self.clean(row.xpath("td[2]/span"))
            title = self.clean(row.xpath("td[3]/span"))
            chapter = f"Chapter: {chapter} {title}"
            url = row.xpath("td[4]//a/@href")[0]

            bill.add_citation(
                f"Colorado Session Laws of {self.bill_year}",
                chapter,
                citation_type="chapter",
                effective=effective,
                url=url,
            )

    def scrape_sponsors(self, bill: Bill, page: lxml.html.HtmlElement):
        for row in page.cssselect(
            "div.bill-detail-prime div.sponsor-link a, div.bill-detail-additional-sponsor div.sponsor-link a"
        ):
            sponsor = self.clean(row)
            chamber = "upper" if "Sen." in sponsor else "lower"
            sponsor = sponsor.replace("Sen.", "").replace("Rep.", "").strip()
            bill.add_sponsorship(
                sponsor,
                classification="sponsor",
                entity_type="person",
                primary=True,
                chamber=chamber,
            )
        for row in page.cssselect("div.bill-detail-co-sponsor div.sponsor-link a"):
            sponsor = self.clean(row)
            chamber = "upper" if "Sen." in sponsor else "lower"
            sponsor = sponsor.replace("Sen.", "").replace("Rep.", "")
            bill.add_sponsorship(
                sponsor,
                classification="cosponsor",
                entity_type="person",
                primary=False,
                chamber=chamber,
            )

    def scrape_subjects(self, bill: Bill, page: lxml.html.HtmlElement):
        for row in page.cssselect("span.subject-tag"):
            subject = self.clean(row)
            bill.add_subject(subject)

    def scrape_versions(self, bill: Bill, page: lxml.html.HtmlElement):
        for row in page.cssselect("div#bill-files-all-versions tbody tr"):
            title = self.clean(row.xpath("td[2]/span"))
            published = dateutil.parser.parse(
                self.clean(row.xpath("td[1]/span"))
            ).date()
            bill.add_version_link(
                title,
                row.xpath("td[3]/span/a/@href")[0],
                date=published,
                media_type="application/pdf",
            )

            if row.xpath("td[2]/span/a"):
                bill.add_version_link(
                    title,
                    row.xpath("td[2]/span/a/@href")[0],
                    date=published,
                    media_type="text/html",
                )

    def vote_type(self, motion: str, source: str):
        """OPEN-1019: the label of one vote from its motion and its source ("committee" or "floor").

        The rule is the "co" block of config/motion_classification.yaml; the source goes in front of the
        motion as the second field (as sd and va do). A motion it does not name is unlabelled, never passage,
        and a committee row is never "passage"; an amendment vote (committee "Adopt amendment L.004",
        floor "AMD (L.019)") is "amendment".
        """
        vtype = classify_motion("co", motion, bill_action=f"{source}: {motion}")
        if source == "committee" and vtype == ["passage"]:
            vtype = []  # a committee row is never a vote of the chamber on the bill
        if not vtype and AMENDMENT_MOTION.match(motion):
            vtype = ["amendment"]
        return vtype

    def scrape_votes(self, bill: Bill, page: lxml.html.HtmlElement, chamber: str):
        keys_seen = set()
        # committee votes are slightly differently formatted
        for parent in page.cssselect("div#bill-activity-committees div.gen-accordion"):
            # "04/27/2026 | Senate Education (4)"; the rows can name the other
            # chamber ("Refer Senate Bill 26-087 to the Committee of the Whole")
            when, committee = (
                parent.cssselect("button h4")[0].text_content().split("|", 1)
            )
            when = dateutil.parser.parse(when, fuzzy=True).date()
            if JOINT_COMMITTEE.match(committee.strip()):
                chamber = "legislature"
            else:
                chamber = "upper" if committee.strip().startswith("Senate") else "lower"

            for row in parent.cssselect("tbody tr"):
                motion = self.clean(row.xpath("td[1]/span"))
                result_text = self.clean(row.xpath("td[2]/span"))
                vote = VoteEvent(
                    chamber=chamber,
                    start_date=when,
                    motion_text=motion,
                    result="pass" if "passed" in result_text else "fail",
                    bill=bill,
                    classification=self.vote_type(motion, "committee"),
                )
                votes_url = row.xpath("td[3]/span/a/@href")[0]
                # OPEN-1544: two roll calls of one bill can share chamber, day and wording (a committee
                # takes several under one amendment label); each roll-call page is its own address, and
                # the wording is added in case a committee page lists several rows under one address
                vote.dedupe_key = f"{votes_url}#{motion}"
                if vote.dedupe_key in keys_seen:
                    continue  # the same row listed twice
                keys_seen.add(vote.dedupe_key)
                votes_page = self.get(votes_url, headers=HEADERS).content
                votes_page = lxml.html.fromstring(votes_page)

                # "Vote Count" box: Yes, No, Absent, Excused; voice votes
                # ("Pass without objection") have no box
                counts = {"yes": 0, "no": 0, "other": 0}
                count_tags = votes_page.cssselect("div.count-tag")
                for tag in count_tags:
                    option = tag.get("class").split()[-1].lower()
                    if option not in ("yes", "no"):
                        option = "other"
                    counts[option] += int(self.clean(tag))
                if count_tags:
                    for option, value in counts.items():
                        vote.set_count(option, value)

                for vote_row in votes_page.cssselect(
                    "div.standard-table div.col-12:nth-of-type(2) table.table tr"
                ):
                    vote_option = self.clean(
                        vote_row.cssselect("span.vote-tag")
                    ).lower()

                    if "voice vote" not in vote_option.lower():
                        if vote_option not in VOTE_OPTIONS:
                            self.info(
                                f"Couldn't find {vote_option} in choices, setting to other."
                            )
                            vote_option = "other"
                        vote.vote(
                            vote_option,
                            self.clean(vote_row.xpath("td[1]")),
                        )

                vote.add_source(votes_url)
                yield vote

        # one table per chamber, headed "House Votes (3)" / "Senate Votes (1)";
        # the rows don't name the chamber
        for table in ("bill-votes-first-chamber", "bill-votes-second-chamber"):
            heading = page.xpath(f"//button[@aria-controls='{table}']//h4")
            chamber = (
                "upper"
                if heading and "Senate" in heading[0].text_content()
                else "lower"
            )
            for row in page.cssselect(f"div#{table} tbody tr"):
                when = dateutil.parser.parse(self.clean(row.xpath("td[1]/span"))).date()
                # the motion can be blank ("MISC" calendar, HB26-1410 2026-04-28)
                motion = (
                    self.clean(row.xpath("td[3]/span"))
                    or self.clean(row.xpath("td[2]/span"))
                    or "Floor vote"
                )
                ct_yes = int(self.clean(row.cssselect(".bill-votes-count-yes")))
                ct_no = int(self.clean(row.cssselect(".bill-votes-count-no")))
                ct_other = int(self.clean(row.cssselect(".bill-votes-count-others")))

                vote = VoteEvent(
                    chamber=chamber,
                    start_date=when,
                    motion_text=motion,
                    result="pass" if ct_yes > (ct_no + ct_other) else "fail",
                    bill=bill,
                    classification=self.vote_type(motion, "floor"),
                )
                vote.set_count("yes", ct_yes)
                vote.set_count("no", ct_no)
                vote.set_count("other", ct_other)

                votes_url = row.xpath("td[5]/span/a/@href")[0]
                # OPEN-1544: the Committee of the Whole can take several roll calls on one day under the same
                # label ("COW * (S.001)"): the roll-call page address tells them apart. The importer looks a
                # key up across the whole jurisdiction, so it is the full address; a roll call listed twice on
                # one bill is yielded once
                vote.dedupe_key = votes_url
                if vote.dedupe_key in keys_seen:
                    continue
                keys_seen.add(vote.dedupe_key)
                votes_page = self.get(votes_url, headers=HEADERS).content
                votes_page = lxml.html.fromstring(votes_page)

                vote.add_source(votes_url)
                # OPEN-1706: the order key (no key when the address has no id: never guessed)
                found = ROLL_CALL_ID.search(votes_url)
                if found:
                    chamber_word = "senate" if chamber == "upper" else "house"
                    vote.extras[f"{chamber_word}-rollcall-num"] = str(
                        int(found.group(1))
                    )
                # OPEN-1565: a vacant seat is a row too ("District 21 ... Vacant", counted apart as "1 Vacant"
                # on the page); it is no voter and no vote
                vote_rows = [
                    vote_row
                    for vote_row in votes_page.cssselect(
                        "div.standard-table div.col-12:nth-of-type(2) table.table tr"
                    )
                    if self.clean(vote_row.cssselect("span.vote-tag")).lower()
                    != "vacant"
                ]
                for vote_row in vote_rows:
                    voter = self.clean(vote_row.xpath("td[1]"))
                    # Senate rolls list the President twice, under their own
                    # name and again as "President" with the same vote
                    # (bill_votes/28559: 36 rows for 35 senators)
                    if voter == "President" and len(vote_rows) > (
                        ct_yes + ct_no + ct_other
                    ):
                        continue
                    vote_option = self.clean(
                        vote_row.cssselect("span.vote-tag")
                    ).lower()
                    if "voice vote" not in vote_option.lower():
                        if vote_option not in VOTE_OPTIONS:
                            self.info(
                                f"Couldn't find {vote_option} in choices, setting to other."
                            )
                            vote_option = "other"
                        # OPEN-1565: the Senate's "President" line is the President's own vote
                        missing = presiding_officers.add_voter(
                            vote,
                            vote_option,
                            voter,
                            chamber,
                            bill.legislative_session,
                            "co",
                            PRESIDING_OFFICERS,
                            day=when.isoformat(),
                        )
                        if missing:
                            self.warning(
                                f"no {missing} in the manifest for {bill.legislative_session}: "
                                f"{voter} stays unmatched"
                            )

                yield vote
