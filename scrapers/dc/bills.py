import datetime
import pytz
import os
import re
import requests
from requests.packages.urllib3.exceptions import InsecureRequestWarning

from openstates.scrape import Scraper, Bill, VoteEvent

from classify_motion import classify_motion

from .actions import Bill_Categorizer, Vote_Categorizer

from utils.media import get_media_type
from utils.votes import safe_lookup

requests.packages.urllib3.disable_warnings(InsecureRequestWarning)


def is_act(legislation_number):
    """True for a bill number of the B kind ("B26-0003"), the Council's act (OPEN-1613). The other
    prefixes (PR proposed resolution, CER ceremonial resolution, and any not yet seen) are not acts."""
    return re.match(r"B\d", legislation_number or "") is not None


def require_api_key():
    """The LIMS API key, read when the API is about to be called, not at import (OPEN-1556): the load
    task imports this module to run `os-update dc --import`, never calls the API, and has no key.
    A missing key still stops the scrape at once, with a clear message and no request sent."""
    key = os.environ.get("DC_API_KEY")
    if not key:
        raise RuntimeError(
            "DC_API_KEY is not set: the D.C. LIMS API needs it in the Authorization header"
        )
    return key


class DCBillScraper(Scraper):
    _TZ = pytz.timezone("US/Eastern")
    bill_categorizer = Bill_Categorizer()
    vote_categorizer = Vote_Categorizer()

    _API_BASE_URL = "https://lims.dccouncil.gov/api/v2/PublicData/"

    @property
    def _headers(self):
        return {
            "Authorization": require_api_key(),
            "Accept": "application/json",
            "User-Agent": os.getenv("USER_AGENT", "openstates"),
        }

    # Defined within /api/v2/PublicData/LegislationCategories
    _categories = [
        {"categoryId": 1, "name": "bill"},
        {"categoryId": 6, "name": "resolution"},
    ]

    _vote_statuses = {
        "approved": "pass",
        "disapproved": "fail",
        "failed": "fail",
        "declined": "fail",
        "passed": "pass",
    }

    def scrape(self, session=None):
        for category in self._categories:
            leg_listing_url = (
                self._API_BASE_URL + f"BulkData/{category['categoryId']}/{session}"
            )
            resp = self.post(leg_listing_url, headers=self._headers)
            resp.raise_for_status()
            leg_listing = resp.json()

            for leg in leg_listing:
                bill = Bill(
                    leg["legislationNumber"],
                    legislative_session=session,
                    title=leg["title"],
                    classification=category["name"],
                )
                bill.add_source(leg_listing_url)
                bill_url = (
                    f"https://lims.dccouncil.gov/Legislation/{leg['legislationNumber']}"
                )
                bill.add_source(bill_url)

                if leg["lawNumber"]:
                    bill.extras["lawNumber"] = leg["lawNumber"]

                # Actions
                for hist in leg["legislationHistory"]:
                    hist_date = datetime.datetime.strptime(
                        hist["actionDate"], "%b %d, %Y"
                    )
                    hist_date = self._TZ.localize(hist_date)
                    hist_action = hist["actionDescription"]
                    if hist_action.split()[0] in ["OtherAmendment", "OtherMotion"]:
                        hist_action = hist_action[5:]
                    action_attr = self.bill_categorizer.categorize(hist_action)
                    hist_class = action_attr["classification"]

                    if "mayor" in hist_action.lower():
                        actor = "executive"
                    else:
                        actor = "legislature"
                    bill.add_action(
                        hist_action, hist_date, classification=hist_class, chamber=actor
                    )

                    # Documents with download links
                    if hist["downloadURL"] and ("download" in hist["downloadURL"]):
                        download = hist["downloadURL"]
                        if not download.startswith("http"):
                            download = "https://lims.dccouncil.gov/" + download

                        mimetype = (
                            "application/pdf"
                            if ".pdf" in download.lower()
                            else get_media_type(download)
                        )
                        is_version = False
                        # figure out if it's a version from type/name
                        possible_version_types = [
                            "Signed Act",
                            "Introduction",
                            "Enrollment",
                            "Engrossment",
                        ]
                        for vt in possible_version_types:
                            # URLs spell it "/Signed_Act/"
                            if vt.replace(" ", "_").lower() in download.lower():
                                is_version = True
                                doc_type = vt

                        if "amendment" in download.lower():
                            doc_type = "Amendment"

                        if is_version:
                            bill.add_version_link(
                                doc_type,
                                download,
                                media_type=mimetype,
                                on_duplicate="ignore",
                            )
                        else:
                            bill.add_document_link(
                                hist["actionDescription"],
                                download,
                                media_type=mimetype,
                                on_duplicate="ignore",
                            )

                # Grabs Legislation details
                # Occasionally bill details returns 500 and we need to ignore it
                broken_bill_numbers = ["B26-0260"]
                if leg["legislationNumber"] in broken_bill_numbers:
                    self.warning(
                        f"Skipping bill {leg['legislationNumber']} which is listed as broken (returning 500 when we request its details)"
                    )
                else:
                    leg_details_url = (
                        self._API_BASE_URL
                        + f"LegislationDetails/{leg['legislationNumber']}"
                    )
                    details_resp = self.get(leg_details_url, headers=self._headers)
                    details_resp.raise_for_status()
                    leg_details = details_resp.json()

                    # Sponsors
                    for i in leg_details["introducers"]:
                        name = i["memberName"]
                        bill.add_sponsorship(
                            name,
                            classification="primary",
                            entity_type="person",
                            primary=True,
                        )

                    # Co-sponsor
                    if leg_details["coSponsors"]:
                        for cs in leg_details["coSponsors"]:
                            name = cs["memberName"]
                            bill.add_sponsorship(
                                name,
                                classification="cosponsor",
                                entity_type="person",
                                primary=False,
                            )

                    # OPEN-1580: v2 lists most co-sponsors under coIntroducers (same memberName form)
                    co_intro = leg_details.get("coIntroducers")
                    if isinstance(co_intro, list):
                        named = {i["memberName"] for i in leg_details["introducers"]}
                        named.update(
                            cs["memberName"] for cs in leg_details["coSponsors"] or []
                        )
                        for ci in co_intro:
                            name = ci["memberName"]
                            if name not in named:
                                named.add(name)
                                bill.add_sponsorship(
                                    name,
                                    classification="cosponsor",
                                    entity_type="person",
                                    primary=False,
                                )

                    # Committee Hearing Doc
                    for commHearing in leg_details["committeeHearing"]:
                        if commHearing["hearingRecord"]:
                            bill.add_document_link(
                                commHearing["hearingType"],
                                commHearing["hearingRecord"],
                                media_type="application/pdf",
                                on_duplicate="ignore",
                            )

                    for committeeMarkup in leg_details["committeeMarkup"]:
                        if committeeMarkup["committeeReport"]:
                            bill.add_document_link(
                                "Committee Markup",
                                committeeMarkup["committeeReport"],
                                media_type="application/pdf",
                                on_duplicate="ignore",
                            )

                    # Actions and Votes
                    if leg_details["actions"]:
                        # To prevent duplicate votes
                        vote_ids = []
                        for act in leg_details["actions"]:
                            action_name = act["action"]
                            action_date = datetime.datetime.strptime(
                                act["actionDate"][:10], "%Y-%m-%d"
                            )
                            action_date = self._TZ.localize(action_date)

                            if action_name.split()[0] == "Other":
                                action_name = " ".join(action_name.split()[1:])

                            if "mayor" in action_name.lower():
                                actor = "executive"
                            else:
                                actor = "legislature"

                            # Documents and Versions
                            if act["attachment"]:
                                mimetype = (
                                    "application/pdf"
                                    if ".pdf" in act["attachment"].lower()
                                    else get_media_type(act["attachment"])
                                )
                                is_version = False
                                doc_type = action_name
                                # figure out if it's a version from type/name
                                possible_version_types = [
                                    "Signed Act",
                                    "Introduction",
                                    "Enrollment",
                                    "Engrossment",
                                ]
                                for vt in possible_version_types:
                                    if (
                                        vt.replace(" ", "_").lower()
                                        in act["attachment"].lower()
                                    ):
                                        is_version = True
                                        doc_type = vt

                                if "amendment" in act["attachment"].lower():
                                    doc_type = "Amendment"

                                if is_version:
                                    bill.add_version_link(
                                        doc_type,
                                        act["attachment"],
                                        media_type=mimetype,
                                        on_duplicate="ignore",
                                    )
                                else:
                                    bill.add_document_link(
                                        doc_type,
                                        act["attachment"],
                                        media_type=mimetype,
                                        on_duplicate="ignore",
                                    )

                            # Votes
                            if act["voteDetails"]:
                                result = act["voteDetails"]["voteResult"]
                                if result:
                                    # OPEN-306: same shape as usa/bills.py's senate_statuses
                                    # bug -- a bare self._vote_statuses[...] crashes on any
                                    # vote-result phrasing not yet seen. Skip just this one
                                    # vote instead of the whole scrape.
                                    status = safe_lookup(
                                        self._vote_statuses,
                                        result.lower(),
                                        what="DC vote result",
                                        context=result,
                                    )
                                    if status is None:
                                        continue
                                    id_text = (
                                        str(leg["legislationNumber"])
                                        + "-"
                                        + action_name
                                        + "-"
                                        + result
                                    )
                                    if id_text not in vote_ids:
                                        vote_ids.append(id_text)
                                        action_attr = self.vote_categorizer.categorize(
                                            action_name
                                        )
                                        # OPEN-1145: the reading label the categorizer gives stays;
                                        # the "dc" block of motion_classification.yaml adds "passage"
                                        # to the Council's final reading (as ut stores passage plus
                                        # reading-3)
                                        action_class = list(
                                            action_attr["classification"]
                                        )
                                        # OPEN-1613: only an act (B) is a bill that becomes law
                                        # (D.C. Code 1-204.12); a proposed (PR) or ceremonial (CER)
                                        # resolution keeps its vote and its reading label but gets
                                        # no "passage"
                                        passage_labels = [
                                            label
                                            for label in classify_motion(
                                                "dc", action_name
                                            )
                                            if label != "passage"
                                            or is_act(leg["legislationNumber"])
                                        ]
                                        for label in reversed(passage_labels):
                                            if label not in action_class:
                                                action_class.insert(0, label)
                                        v = VoteEvent(
                                            identifier=id_text,
                                            # OPEN-1564: voteDetails is always a Council roll call, even on
                                            # an action whose text names the Mayor ("Override of Mayor's
                                            # Veto"); the executive actor is for the action, not the vote
                                            chamber="legislature",
                                            start_date=action_date,
                                            motion_text=action_name,
                                            result=status,
                                            classification=action_class,
                                            bill=bill,
                                        )
                                        v.add_source(leg_listing_url)
                                        # OPEN-1761: the importer matches a vote that carries a dedupe_key on
                                        # that key alone, across every session and bill (PRIMITIVES.md), and
                                        # the coverage vote-key gate counts stored votes that carry one (D.C.:
                                        # 0 of 1,975). `id_text` is the bill number, the action and the result;
                                        # it is distinct on all 1,975 stored votes, the bill number carries the
                                        # council period, and the period is added for a later session.
                                        v.dedupe_key = f"{session}#{id_text}"

                                        yes_count = (
                                            no_count
                                        ) = (
                                            absent_count
                                        ) = abstain_count = other_count = 0
                                        for leg_vote in act["voteDetails"]["votes"]:
                                            mem_name = leg_vote["councilMember"]
                                            if leg_vote["vote"] == "Yes":
                                                yes_count += 1
                                                v.yes(mem_name)
                                            elif leg_vote["vote"] == "No":
                                                no_count += 1
                                                v.no(mem_name)
                                            elif leg_vote["vote"] == "Absent":
                                                absent_count += 1
                                                v.vote("absent", mem_name)
                                            elif leg_vote["vote"] == "Recused":
                                                v.vote("abstain", mem_name)
                                                abstain_count += 1
                                            elif leg_vote["vote"] == "Present":
                                                v.vote("other", mem_name)
                                                other_count += 1
                                            else:
                                                # In case anything new pops up
                                                other_count += 1
                                                v.vote("other", mem_name)

                                        v.set_count("yes", yes_count)
                                        v.set_count("no", no_count)
                                        v.set_count("absent", absent_count)
                                        v.set_count("abstain", abstain_count)
                                        v.set_count("other", other_count)
                                        yield v

                yield bill
