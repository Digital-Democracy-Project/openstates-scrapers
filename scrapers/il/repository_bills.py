"""OPEN-1138: Illinois bills from the legislature's public file repository (ftp.ilga.gov), instead of the blocked ilga.gov pages.

See repository.py for what the repository carries. This reader makes requests ONLY to the repository host; one directory listing
(`Legislation/<GA>/BillStatus/XML/`) and one GET per bill-status file, at most about two a second, and it stops on the first refusal.
Bill text versions, named voters, members and committees are other tickets (OPEN-1139, OPEN-1140, and the vote-record study).
"""
import datetime

import scrapelib
from openstates.scrape import Bill, Scraper, VoteEvent

from . import repository as repo
from .bills import _categorize_action


class IlRepositoryBillScraper(Scraper):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # core sets these from its settings in the base constructor: the pacing is ours, and a refusal is asked ONCE (scrapelib would
        # otherwise retry a 403, 429 or 503 three more times, 10/20/40 s apart: no retry storm, no work-around)
        self.requests_per_minute = repo.REQUESTS_PER_MINUTE
        self.retry_attempts = 0
        self.not_recorded = (
            0  # committee and procedural vote counts that were not recorded this run
        )
        self.repository = repo.REPOSITORY

    def listing_url(self, ga):
        return f"{self.repository}/Legislation/{ga}/BillStatus/XML/"

    def scrape(self, session=None, chamber=None, start=None):
        ga = repo.ga_number(session)
        if ga is None:
            self.warning(
                "session %s is not a regular General Assembly: the repository's bill-status files are read for those only",
                session,
            )
            return
        if chamber and chamber not in ("lower", "upper"):
            self.error(f"Invalid chamber argument: {chamber}")
        since = (
            datetime.datetime.strptime(start, "%Y-%m-%dT%H:%M:%S") if start else None
        )

        files = repo.bill_files(self.get(self.listing_url(ga)).text, ga, since)
        self.info(
            "%s: %s bill-status file(s) to read%s",
            session,
            len(files),
            f" (changed since {start})" if start else "",
        )
        in_a_row = 0
        for f in files:
            if chamber and f["prefix"][0] != {"lower": "H", "upper": "S"}[chamber]:
                continue
            url = self.listing_url(ga) + f["name"]
            try:
                content = self.get(url).content
            except scrapelib.HTTPError as e:
                status = getattr(e.response, "status_code", None)
                if status in repo.STOP_STATUSES:
                    raise  # a refusal, throttle or outage: no work-around, no further request
                in_a_row += 1
                self.warning("%s answered %s: skipped", url, status)
                if in_a_row >= repo.MAX_CONSECUTIVE_ERRORS:
                    raise
                continue
            in_a_row = 0
            try:
                bill = repo.parse_bill_status(content)
            except ValueError as e:
                self.warning("%s: %s: skipped", url, e)
                continue
            yield from self.build_bill(session, bill, url)
        if self.not_recorded:
            self.info(
                "%s: %s committee or procedural vote(s) carried counts and were not recorded",
                session,
                self.not_recorded,
            )

    def build_bill(self, session, parsed, url):
        classification = repo.CLASSIFICATION.get(parsed["prefix"])
        if classification is None:
            self.warning(
                "%s: no classification for the prefix %s: skipped",
                url,
                parsed["prefix"],
            )
            return
        origin = {"H": "lower", "S": "upper"}.get(parsed["prefix"][0])
        bill = Bill(
            parsed["identifier"],
            legislative_session=session,
            chamber=origin,
            title=parsed["title"],
            classification=classification,
        )
        bill.add_source(url)
        if parsed["synopsis"]:
            bill.add_abstract(parsed["synopsis"], note="synopsis")
        for name, kind in parsed["sponsors"]:
            bill.add_sponsorship(
                name,
                classification=kind,
                entity_type="person",
                primary=(kind == "primary"),
            )
        for action in parsed["actions"]:
            actor = repo.action_chamber(action["chamber"])
            classifications, related = _categorize_action(action["text"])
            bill.add_action(
                action["text"],
                action["date"],
                chamber=actor,
                classification=classifications or None,
            )
            counts = repo.vote_counts(action["text"])
            if counts and actor and not repo.is_floor_vote(action["text"]):
                self.not_recorded += 1  # a committee vote or a procedural motion: counted and reported once per run, not recorded
                continue
            if counts and actor:
                result = repo.vote_result(action["text"])
                if result is None:
                    self.warning(
                        "%s: floor vote counts but no pass/fail wording in %r: no vote event (the outcome is not guessed from the counts)",
                        url,
                        action["text"],
                    )
                    continue
                yes, no, present = counts
                vote = VoteEvent(
                    bill=bill,
                    start_date=action["date"],
                    chamber=actor,
                    motion_text=action["text"],
                    result=result,
                    classification="passage"
                    if action["text"].startswith("Third Reading")
                    else [],
                )
                vote.set_count("yes", yes)
                vote.set_count("no", no)
                vote.set_count("other", present)
                vote.add_source(url)
                yield vote
        yield bill
