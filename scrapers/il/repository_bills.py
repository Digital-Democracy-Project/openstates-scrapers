"""OPEN-1138: Illinois bills from the legislature's public file repository (ftp.ilga.gov), instead of the blocked ilga.gov pages.

See repository.py for what the repository carries. This reader makes requests ONLY to the repository host; one directory listing
(`Legislation/<GA>/BillStatus/XML/`) and one GET per bill-status file, at most about two a second, and it stops on the first refusal.
Bill text (OPEN-1314): one more directory listing per bill type read (`Legislation/<GA>/<HB|SB|HR|...>/`, fetched when the first bill of
that type is built), from which each bill's printings become version links (introduced, engrossed, enrolled, amendments) and document
links; the archive step reads the pages (core, OPEN-1139). Named voters, members and committees are other tickets (OPEN-1140, and the
vote-record study).

Named voters (OPEN-1420, see legiscan.py): when a LegiScan dataset path is given (the `legiscan_dataset` argument or the
IL_LEGISCAN_DATASET environment value, with the people repo checkout in `people_dir` / IL_PEOPLE_DIR), the voters' names are attached to the
counts-only floor events that match one LegiScan roll call. Without a dataset path nothing of this runs and the output is what it was.
"""
import datetime
import os
from time import sleep

import scrapelib
from openstates.scrape import Bill, Scraper, VoteEvent

from . import legiscan
from . import repository as repo
from .bills import _categorize_action
from classify_motion import classify_motion


class IlRepositoryBillScraper(Scraper):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # core sets these from its settings in the base constructor: the pacing is ours, and a refusal is asked ONCE (scrapelib would
        # otherwise retry a 403, 429 or 503 three more times, 10/20/40 s apart: no retry storm, no work-around)
        self.requests_per_minute = repo.REQUESTS_PER_MINUTE
        self.retry_attempts = 0
        self.legiscan = None  # the LegiScan layer, set per run by scrape() when a dataset path is given
        self.not_recorded = (
            0  # committee and procedural vote counts that were not recorded this run
        )
        self.repository = repo.REPOSITORY
        self._text_listings = (
            {}
        )  # type folder URL -> parsed listing, or None when it could not be read (read once per run)

    def get_patiently(self, url):
        """self.get, except that a 503 is waited out (repo.RETRY_503_WAITS) and asked again. Any other error, and a 503 after the last
        wait, is raised unchanged, so the caller's stop rules and a loud failure stay as they were (OPEN-1558)."""
        for wait in repo.RETRY_503_WAITS + (None,):
            try:
                return self.get(url)
            except scrapelib.HTTPError as e:
                if getattr(e.response, "status_code", None) != 503 or wait is None:
                    raise
                self.warning(
                    "%s answered 503: waiting %s s before asking again", url, wait
                )
                sleep(wait)

    def listing_url(self, ga):
        return f"{self.repository}/Legislation/{ga}/BillStatus/XML/"

    def scrape(
        self,
        session=None,
        chamber=None,
        start=None,
        legiscan_dataset=None,
        people_dir=None,
    ):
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

        self.legiscan = self.open_legiscan(
            ga, legiscan_dataset or os.environ.get("IL_LEGISCAN_DATASET"), people_dir
        )
        files = repo.bill_files(
            self.get_patiently(self.listing_url(ga)).text, ga, since
        )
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
                content = self.get_patiently(url).content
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
            yield from self.build_bill(
                session, bill, url, self.text_printings(ga, f["prefix"], f["number"])
            )
        if self.not_recorded:
            self.info(
                "%s: %s procedural vote(s) or text(s) we do not read carried counts and were not recorded",
                session,
                self.not_recorded,
            )
        if self.legiscan is not None:
            for line in self.legiscan.finish():
                self.info("%s: %s", session, line)

    def open_legiscan(self, ga, dataset_path, people_dir):
        """The LegiScan layer for this run, or None when no dataset path is given (the reader then runs counts-only, as before). A path that
        is given but cannot be read, or without our people files, ends the run: names are never attached half-way."""
        if not dataset_path:
            return None
        people_dir = people_dir or os.environ.get("IL_PEOPLE_DIR")
        if not people_dir:
            raise ValueError(
                "a LegiScan dataset is given but no people repo checkout (people_dir / IL_PEOPLE_DIR): the voters cannot be resolved"
            )
        return legiscan.Matcher(
            legiscan.Dataset(
                dataset_path, session_folder=f"_{repo.ordinal(ga)}_General_Assembly"
            ),
            legiscan.People(people_dir),
            set(repo.CLASSIFICATION),
        )

    def text_printings(self, ga, prefix, number):
        """The printings of one bill from its type folder's listing, [] when the bill has none or the folder cannot be read. A refusal
        ends the run like any other request; any other HTTP error is a warning (the bill is still recorded), asked once per folder.
        Other errors (a dropped connection) end the run, as they do for the bill-status files."""
        listing_url = repo.text_listing_url(self.repository, ga, prefix)
        if listing_url is None:
            # a prefix the reader does not classify is skipped (and warned about) by build_bill; one it does classify must have a folder
            if repo.CLASSIFICATION.get(prefix):
                self.warning(
                    "no text folder known for the prefix %s: no text links", prefix
                )
            return []
        if listing_url not in self._text_listings:
            try:
                html = self.get_patiently(listing_url).text
                self._text_listings[listing_url] = repo.parse_text_listing(html, ga)
            except scrapelib.HTTPError as e:
                status = getattr(e.response, "status_code", None)
                if status in repo.STOP_STATUSES:
                    raise
                self.warning(
                    "%s answered %s: no text links for this folder", listing_url, status
                )
                self._text_listings[listing_url] = None
        folder = self._text_listings[listing_url]
        return [
            dict(p, url=listing_url + p["name"])
            for p in (folder or {}).get((prefix.upper(), number), [])
        ]

    def build_committee_vote(
        self, session, bill, parsed, url, action, actor, counts, seen
    ):
        """OPEN-1608: a committee's vote on the bill as the counts its status line carries and nothing else (Ramon, 2026-12-17: "tally-only
        committee votes"). It is stored under the committee's chamber (the broker reads a vote's organization as a chamber), labelled
        committee-passage by the "il" block of config/motion_classification.yaml (never passage, so never a scorecard vote), with no
        voters, and keyed by bill, date, chamber, text and occurrence so a re-run replaces it and it can never meet a floor vote.
        None when the text is not a committee vote we read."""
        parsed_vote = repo.committee_vote(action["text"])
        if parsed_vote is None:
            return None
        name, result = parsed_vote
        classification = classify_motion("il", action["text"])
        if classification != ["committee-passage"]:
            self.warning(
                "%s: %r reads as a committee vote but is not labelled committee-passage (%s): not recorded",
                url,
                action["text"],
                classification,
            )
            return None
        text = " ".join(action["text"].split())
        stem = (session, parsed["identifier"], action["date"], actor, text)
        seen[stem] = seen.get(stem, 0) + 1
        yes, no, present = counts
        vote = VoteEvent(
            bill=bill,
            start_date=action["date"],
            chamber=actor,
            motion_text=text,
            result=result,
            classification=classification,
        )
        vote.dedupe_key = "il-committee|" + "|".join(map(str, stem + (seen[stem],)))
        vote.extras["ddp_committee"] = name
        vote.set_count("yes", yes)
        vote.set_count("no", no)
        vote.set_count("other", present)
        vote.add_source(url)
        return vote

    def build_bill(self, session, parsed, url, printings=()):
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
        for printing in printings:
            kind, note = repo.text_link(printing)
            if kind == "version":
                bill.add_version_link(note, printing["url"], media_type="text/html")
            else:
                bill.add_document_link(note, printing["url"], media_type="text/html")
        if parsed["synopsis"]:
            bill.add_abstract(parsed["synopsis"], note="synopsis")
        for name, kind in parsed["sponsors"]:
            bill.add_sponsorship(
                name,
                classification=kind,
                entity_type="person",
                primary=(kind == "primary"),
            )
        votes = []
        committee_votes = (
            []
        )  # kept out of `votes`: the LegiScan layer attaches names to floor events only
        committee_seen = {}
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
                committee_vote = self.build_committee_vote(
                    session, bill, parsed, url, action, actor, counts, committee_seen
                )
                if committee_vote is None:
                    self.not_recorded += 1  # a procedural motion or a text we do not read: counted and reported once per run, not recorded
                else:
                    committee_votes.append(committee_vote)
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
                    # OPEN-1587: the "il" block of config/motion_classification.yaml; the bill's class is the bill_action
                    # (a constitutional amendment's adoption is passage, a resolution's is not)
                    classification=classify_motion(
                        "il", action["text"], bill_action=bill.classification[0]
                    ),
                )
                vote.set_count("yes", yes)
                vote.set_count("no", no)
                vote.set_count("other", present)
                vote.add_source(url)
                votes.append((vote, actor))
        if self.legiscan is not None:
            self.legiscan.attach(parsed["identifier"], votes, self.warning)
        for vote, _ in votes:
            yield vote
        yield from committee_votes
        yield bill
