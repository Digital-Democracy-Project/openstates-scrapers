import os
import re
import collections
import pytz
import operator
import itertools
import datetime
from lxml import etree, html
from utils import LXMLMixin
from classify_motion import classify_motion
from sqlalchemy.orm import sessionmaker
from sqlalchemy import create_engine
from openstates.scrape import Scraper, Bill, VoteEvent
from .bill_text_store import add_version_links
from .models import CABill
from .actions import CACategorizer

SPONSOR_TYPES = {
    "LEAD_AUTHOR": "author",
    "COAUTHOR": "coauthor",
    "PRINCIPAL_COAUTHOR": "principal coauthor",
}

MYSQL_HOST = os.environ.get("MYSQL_HOST", "localhost")
MYSQL_USER = os.environ.get("MYSQL_USER", "root")
MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "")


def clean_title(s):
    # replace smart quote characters
    s = s.replace("\xe2\u20ac\u201c", "-")

    # Cesar Chavez e
    s = s.replace("\xc3\xa9", "\u00E9")
    # Cesar Chavez a
    s = s.replace("\xc3\xa1", "\u00E1")
    s = s.replace("\xe2\u20ac\u201c", "\u2013")

    s = re.sub(r"[\u2018\u2019]", "'", s)
    s = re.sub(r"[\u201C\u201D]", '"', s)
    s = re.sub("\u00e2\u20ac\u2122", "'", s)
    s = re.sub(r"\xe2\u20ac\u02dc", "'", s)
    return s


# Committee codes used in action chamber text.
committee_data_upper = [
    (
        "Standing Committee on Governance and Finance",
        "CS73",
        ["GOV. & F.", "Gov. & F."],
    ),
    (
        "Standing Committee on Energy, Utilities and Communications",
        "CS71",
        ["E., U., & C."],
    ),
    ("Standing Committee on Education", "CS44", ["ED."]),
    ("Standing Committee on Appropriations", "CS61", ["APPR."]),
    ("Standing Committee on Labor and Industrial Relations", "CS51", ["L. & I.R."]),
    (
        "Standing Committee on Elections and Constitutional Amendments",
        "CS45",
        ["E. & C.A."],
    ),
    ("Standing Committee on Environmental Quality", "CS64", ["E.Q."]),
    ("Standing Committee on Natural Resources And Water", "CS55", ["N.R. & W."]),
    ("Standing Committee on Public Employment and Retirement", "CS56", ["P.E. & R."]),
    ("Standing Committee on Governmental Organization", "CS48", ["G.O."]),
    ("Standing Committee on Insurance", "CS70", ["INS."]),
    ("Standing Committee on Public Safety", "CS72", ["PUB. S."]),
    ("Standing Committee on Judiciary", "CS53", ["JUD."]),
    ("Standing Committee on Health", "CS60", ["HEALTH"]),
    ("Standing Committee on Transportation and Housing", "CS59", ["T. & H."]),
    (
        "Standing Committee on Business, Professions and Economic Development",
        "CS42",
        ["B., P. & E.D."],
    ),
    ("Standing Committee on Agriculture", "CS40", ["AGRI."]),
    ("Standing Committee on Banking and Financial Institutions", "CS69", ["B. & F.I."]),
    ("Standing Committee on Veterans Affairs", "CS66", ["V.A."]),
    ("Standing Committee on Budget and Fiscal Review", "CS62", ["B. & F.R."]),
    ("Standing Committee on Human Services", "CS74", ["HUM. S.", "HUMAN S."]),
    ("Standing Committee on Rules", "CS58", ["RLS."]),
    (
        "Extraordinary Committee on Transportation and Infrastructure Development",
        "CS67",
        ["T. & I.D."],
    ),
]

committee_data_lower = [
    ("Standing Committee on Rules", "CX20", ["RLS."]),
    ("Standing Committee on Revenue and Taxation", "CX19", ["REV. & TAX"]),
    ("Standing Committee on Natural Resources", "CX16", ["NAT. RES."]),
    ("Standing Committee on Appropriations", "CX25", ["APPR."]),
    ("Standing Committee on Insurance", "CX28", ["INS."]),
    ("Standing Committee on Utilities and Commerce", "CX23", ["U. & C."]),
    ("Standing Committee on Education", "CX03", ["ED."]),
    ("Standing Committee on Public Safety", "CX18", ["PUB. S."]),
    ("Standing Committee on Elections and Redistricting", "CX04", ["E. & R."]),
    ("Standing Committee on Judiciary", "CX13", ["JUD."]),
    ("Standing Committee on Higher Education", "CX09", ["HIGHER ED."]),
    ("Standing Committee on Health", "CX08", ["HEALTH"]),
    ("Standing Committee on Human Services", "CX11", ["HUM. S.", "HUMAN S."]),
    (
        "Standing Committee on Arts, Entertainment, Sports, Tourism, and Internet Media",
        "CX37",
        ["A., E., S., T., & I.M."],
    ),
    ("Standing Committee on Transportation", "CX22", ["TRANS."]),
    (
        "Standing Committee on Business, Professions and Consumer Protection",
        "CX33",
        ["B., P., & C.P.", "B. & P."],
    ),
    ("Standing Committee on Water, Parks and Wildlife", "CX24", ["W., P., & W."]),
    ("Standing Committee on Local Government", "CX15", ["L. GOV.", "L. Gov."]),
    ("Standing Committee on Aging and Long Term Care", "CX31", ["AGING & L.T.C."]),
    ("Standing Committee on Labor and Employment", "CX14", ["L. & E."]),
    ("Standing Committee on Governmental Organization", "CX07", ["G.O."]),
    (
        "Standing Committee on Public Employees, Retirement and Social Security",
        "CX17",
        ["P.E., R., & S.S."],
    ),
    ("Standing Committee on Veterans Affairs", "CX38", ["V.A."]),
    ("Standing Committee on Housing and Community Development", "CX10", ["H. & C.D."]),
    (
        "Standing Committee on Environmental Safety and Toxic Materials",
        "CX05",
        ["E.S. & T.M."],
    ),
    ("Standing Committee on Agriculture", "CX01", ["AGRI."]),
    ("Standing Committee on Banking and Finance", "CX27", ["B. & F."]),
    (
        "Standing Committee on Jobs, Economic Development and the Economy",
        "CX34",
        ["J., E.D., & E."],
    ),
    (
        "Standing Committee on Accountability and Administrative Review",
        "CX02",
        ["A. & A.R."],
    ),
    ("Standing Committee on Budget", "CX29", ["BUDGET"]),
    ("Standing Committee on Privacy and Consumer Protection", "CX32", ["P. & C.P."]),
    ("Extraordinary Committee on Finance", "CX35", ["FINANCE"]),
    (
        "Extraordinary Committee on Public Health and Developmental Services",
        "CX30",
        ["P.H. & D.S."],
    ),
]

committee_data_both = committee_data_upper + committee_data_lower


def slugify(s):
    return re.sub(r"[ ,.]", "", s)


def get_committee_code_data():
    return dict((t[1], t[0]) for t in committee_data_both)


def get_committee_abbr_data():
    _committee_abbr_to_name_upper = {}
    _committee_abbr_to_name_lower = {}
    for name, code, abbrs in committee_data_upper:
        for abbr in abbrs:
            _committee_abbr_to_name_upper[slugify(abbr).lower()] = name

    for name, code, abbrs in committee_data_lower:
        for abbr in abbrs:
            _committee_abbr_to_name_lower[slugify(abbr).lower()] = name

    committee_data = {
        "upper": _committee_abbr_to_name_upper,
        "lower": _committee_abbr_to_name_lower,
    }

    return committee_data


def get_committee_name_regex():
    # Builds a list of all committee abbreviations.
    _committee_abbrs = map(operator.itemgetter(2), committee_data_both)
    _committee_abbrs = itertools.chain.from_iterable(_committee_abbrs)
    _committee_abbrs = sorted(_committee_abbrs, reverse=True, key=len)

    _committee_abbr_regex = [
        "%s" % r"[\s,]*".join(abbr.replace(",", "").split(" "))
        for abbr in _committee_abbrs
    ]
    _committee_abbr_regex = re.compile("(%s)" % "|".join(_committee_abbr_regex))

    return _committee_abbr_regex


def strip_session_suffix(motion):
    """The motion text without its trailing " Regular Session" / " Extraordinary Session", for classifying (OPEN-1549)."""
    return re.sub(
        r"\s+(Regular|Extraordinary)\s+Session$", "", motion.strip(), flags=re.I
    )


def same_day_passage_action(measure_type, seen_actions, chamber, date):
    """OPEN-1426: the bill's own same-day, same-chamber "Read third time. [Urgency clause adopted.] Passed." action.

    Only bills (AB/SB) have one: a resolution's vote is never bill passage, whatever its action reads."""
    if measure_type not in ("AB", "SB"):
        return None
    return next(
        (
            act
            for (act_actor, act, act_date) in seen_actions
            if act_actor == chamber
            and act_date == date
            and re.match(
                r"read third time\.( urgency clause adopted\.)? passed\.",
                act.strip().lower(),
            )
        ),
        None,
    )


def concurrence_can_count(measure_type, passed):
    """OPEN-1668: True only for a PASSED vote on a bill (AB/SB): the only floor concurrence that can be passage.

    A failed concurrence never replaces the chamber's earlier passage vote (Ramon, 2026-12-13), and a resolution's
    concurrence (ACR, AJR, SCR, SJR, ACA, SCA) is out. The motion text carries neither fact, so the scraper decides here."""
    return bool(passed) and measure_type in ("AB", "SB")


def same_day_concurrence_action(measure_type, passed, action_log, chamber, date):
    """OPEN-1693: the bill's same-day, same-chamber "[Urgency clause adopted.] Assembly|Senate amendments concurred in." action
    when this PASSED vote is on a bill (AB/SB); else None.

    The Senate stores some concurrence roll calls as "Special Consent" or "W/O REF. TO FILE" (the words it also uses for a
    first-passage consent vote), so the text cannot say; the action of the same day can (Joint Rule 29: the concurrence vote is
    the vote on final passage). A failed vote, a resolution and a "Concurrence ... pending" or refused action never match."""
    if measure_type not in ("AB", "SB") or not passed:
        return None
    return next(
        (
            act
            for (act_actor, act, act_date) in action_log
            if act_actor == chamber
            and act_date == date
            and re.match(
                r"(urgency clause adopted\. )?(senate|assembly) amendments concurred in\.",
                act.strip().lower(),
            )
        ),
        None,
    )


def last_passage_action_with_tally(measure_type, action_log, chamber, date, yes, no):
    """OPEN-1595: the bill's LAST same-day, same-chamber "Read third time. [Urgency clause adopted.] Passed." action when it
    comes after a same-day "Reconsideration granted." and its "(Ayes N. Noes M." equals this vote's yes/no count; else None.

    After "Reconsideration granted" the chamber passes the bill again the same day, so one day can hold two such actions
    (27-10, then 26-10) and three votes whose texts all end "Reconsider". The last action is the chamber's real passage.
    A vote with the reconsideration's own count is never it (AB2764: both 40-0).
    Without a passage after it (AB1741: passed 40-0, reconsideration granted 40-0, nothing after) the reconsideration
    vote may carry the same count as the earlier passage, so a count alone proves nothing: None."""
    if measure_type not in ("AB", "SB"):
        return None
    today = [
        act.strip()
        for (act_actor, act, act_date) in action_log
        if act_actor == chamber and act_date == date
    ]
    passed = [
        i
        for i, act in enumerate(today)
        if re.match(
            r"read third time\.( urgency clause adopted\.)? passed\.", act.lower()
        )
    ]
    if not passed:
        return None
    last = today[passed[-1]]
    granted = [
        act
        for act in today[: passed[-1]]
        if act.lower().startswith("reconsideration granted")
    ]
    if not granted:
        return None
    tally_re = r"\(ayes (\d+)\.\s*noes (\d+)\."
    tally = re.search(tally_re, last, flags=re.I)
    if not tally:
        return None
    counts = (int(tally.group(1)), int(tally.group(2)))
    # the reconsideration vote has its own count; a vote with that count cannot be told from it (AB2764: reconsideration
    # 40-0, re-passage 40-0, and the re-passage is the vote whose text does not end "Reconsider"), so it is left alone
    for act in granted:
        found = re.search(tally_re, act, flags=re.I)
        if found and (int(found.group(1)), int(found.group(2))) == (yes, no):
            return None
    return last if counts == (yes, no) else None


def same_day_passage_action_with_count(
    measure_type, action_log, chamber, date, yes, no
):
    """OPEN-1593: a same-day, same-chamber "Read third time. [Urgency clause adopted.] Passed." action whose
    "(Ayes N. Noes M." equals this vote's yes/no count, else None.

    The count is what ties a floor vote to the legislature's own passage action when the vote's text names no reading
    ("2nd Reading AB825 ... By Becker", "SB 851 ... Senate Second Reading By Pellerin"). Only bills (AB/SB) have one."""
    if measure_type not in ("AB", "SB"):
        return None
    for act_actor, act, act_date in action_log:
        if (
            act_actor == chamber
            and act_date == date
            and re.match(
                r"read third time\.( urgency clause adopted\.)? passed\.",
                act.strip().lower(),
            )
        ):
            tally = re.search(r"\(ayes (\d+)\.\s*noes (\d+)\.", act, flags=re.I)
            if tally and (int(tally.group(1)), int(tally.group(2))) == (yes, no):
                return act
    return None


def rescinded_passage_action(measure_type, action_log, chamber, date):
    """OPEN-1621: the bill's action that later undid this chamber's floor passage of `date`, else None.

    leginfo words it "Action rescinded whereby [the] bill was read third time, passed, and [ordered] to the Senate|Assembly" and
    files it under the chamber that rescinds, but the chamber it names is the one whose passage it undoes ("... to the Senate" =
    the Assembly's passage). It undoes the passage when it is dated after the vote, or the same day and listed after that day's
    "Read third time. Passed." action; a re-passage after it is a later vote and is not touched. Only bills (AB/SB) have one."""
    if measure_type not in ("AB", "SB"):
        return None
    passed_at = [
        i
        for i, (act_actor, act, act_date) in enumerate(action_log)
        if act_actor == chamber
        and act_date == date
        and re.match(
            r"read third time\.( urgency clause adopted\.)? passed\.",
            act.strip().lower(),
        )
    ]
    for i, (_, act, act_date) in enumerate(action_log):
        m = re.match(
            r"action rescinded whereby (the )?bill was read (a )?third time, passed,"
            r" and (ordered )?to (the )?(senate|assembly)\b",
            act.strip().lower(),
        )
        if not m:
            continue
        target = "lower" if m.group(5) == "senate" else "upper"
        if target == chamber and (
            act_date > date or (act_date == date and passed_at and i > passed_at[-1])
        ):
            return act
    return None


def vote_chamber_of(location_description):
    """The chamber a California vote's location belongs to ("lower" for "Asm ...", "upper" for "Sen ..."), else None.

    A vote at any other location is skipped by the scraper (OPEN-1760: counted and logged, see `skipped_vote_line`)."""
    first_part = location_description.split(" ")[0].lower()
    if first_part in ["asm", "assembly"]:
        return "lower"
    if first_part.startswith("sen"):
        return "upper"
    return None


def clean_vote_motion(motion):
    """The stored motion text of a California vote: leginfo's text without its session suffix, house prefix and bill tags.

    Empty when nothing is left, and the scraper skips such a vote (OPEN-1760: counted and logged)."""
    motion = motion.strip()
    motion = re.compile(r"(\w+)( Extraordinary)? Session$", re.IGNORECASE).sub(
        "", motion
    )
    motion = re.compile(r"^(Senate|Assembly) ", re.IGNORECASE).sub("", motion)
    motion = re.sub(r"^(SCR|SJR|SB|AB|AJR|ACR)\s?\d+ \w+\.?  ", "", motion)
    motion = re.sub(r" \(\w+\)$", "", motion)
    motion = re.sub(r"(SCR|SB|AB|AJR|ACR)\s?\d+ \w+\.?$", "", motion)
    motion = re.sub(
        r"(SCR|SJR|SB|AB|AJR|ACR)\s?\d+ \w+\.? " r"Urgency Clause$",
        "(Urgency Clause)",
        motion,
    )
    return re.sub(r"\s+", " ", motion)


def skipped_vote_line(bill_id, vote, reason):
    """OPEN-1760: one plain log line for a vote the scraper drops: bill, date, location, motion, counts and the reason.

    Until this line existed a skipped vote left no trace, so a vote absent from our copy could not be told from one the source
    never carried. Reads the vote's own columns (leginfo's `ayes` / `noes` / `abstain`), never its voters. A log line must not
    stop a scrape that used to just skip the vote, so a missing date, relation or count prints as None / empty."""
    when = getattr(vote, "vote_date_time", None)
    location = getattr(getattr(vote, "location", None), "description", "")
    motion = getattr(getattr(vote, "motion", None), "motion_text", "")
    return (
        "CA vote skipped (%s): bill=%s date=%s location=%r motion=%r ayes=%s noes=%s abstain=%s"
        % (
            reason,
            bill_id,
            when.date() if when else None,
            location,
            motion,
            getattr(vote, "ayes", None),
            getattr(vote, "noes", None),
            getattr(vote, "abstain", None),
        )
    )


class CABillScraper(Scraper, LXMLMixin):
    categorizer = CACategorizer()

    _tz = pytz.timezone("US/Pacific")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        host = kwargs.pop("host", MYSQL_HOST)
        user = kwargs.pop("user", MYSQL_USER)
        pw = kwargs.pop("pw", MYSQL_PASSWORD)

        if (user is not None) and (pw is not None):
            conn_str = "mysql://%s:%s@" % (user, pw)
        else:
            conn_str = "mysql://"
        conn_str = "%s%s/%s?charset=utf8" % (
            conn_str,
            host,
            kwargs.pop("db", "capublic"),
        )
        self.engine = create_engine(conn_str)
        self.Session = sessionmaker(bind=self.engine)
        self.session = self.Session()
        # OPEN-1760: the votes this scrape drops, by reason (see `_skip_vote`); logged once when the scrape ends
        self.skipped_votes = collections.Counter()

    def _skip_vote(self, bill_id, vote, reason):
        """OPEN-1760: count a dropped vote under its reason and log it (one line per vote)."""
        self.skipped_votes[reason] += 1
        self.warning(skipped_vote_line(bill_id, vote, reason))

    def committee_code_to_name(
        self, code, committee_code_to_name=get_committee_code_data()
    ):
        """Need to map committee codes to names."""
        return committee_code_to_name[code]

    def committee_abbr_to_name(
        self,
        chamber,
        abbr,
        committee_abbr_to_name=get_committee_abbr_data(),
        slugify=slugify,
    ):
        abbr = slugify(abbr).lower()
        try:
            return committee_abbr_to_name[chamber][slugify(abbr)]
        except KeyError:
            try:
                other_chamber = {"upper": "lower", "lower": "upper"}[chamber]
            except KeyError:
                raise KeyError
            return committee_abbr_to_name[other_chamber][slugify(abbr)]

    def scrape(self, chamber=None, session=None):
        if session is None:
            session = self.jurisdiction.legislative_sessions[-1]["identifier"]
            self.info("no session specified, using %s", session)
        chambers = [chamber] if chamber is not None else ["upper", "lower"]
        # OPEN-1760: counts of THIS scrape only
        self.skipped_votes = collections.Counter()

        bill_types = {
            "lower": {
                "AB": "bill",
                "ACA": "constitutional amendment",
                "ACR": "concurrent resolution",
                "AJR": "joint resolution",
                "HR": "resolution",
            },
            "upper": {
                "SB": "bill",
                "SCA": "constitutional amendment",
                "SCR": "concurrent resolution",
                "SJR": "joint resolution",
                "SR": "resolution",
                "GRP": "bill",
            },
        }

        for chamber in chambers:
            for abbr, type_ in bill_types[chamber].items():
                try:
                    yield from self.scrape_bill_type(chamber, session, type_, abbr)
                except (StopIteration, RuntimeError):
                    continue

        # OPEN-1760: what the vote loop dropped in this scrape (none is the expected answer)
        self.info("CA votes skipped: %s" % (dict(self.skipped_votes) or "none"))

    def scrape_bill_type(
        self,
        chamber,
        session,
        bill_type,
        type_abbr,
        committee_abbr_regex=get_committee_name_regex(),
    ):
        bills = (
            self.session.query(CABill)
            .filter_by(session_year=session)
            .filter_by(measure_type=type_abbr)
        )

        archive_year = int(session[0:4])
        not_archive_year = archive_year >= 2009

        for bill in bills:
            bill_session = session
            if bill.session_num != "0":
                bill_session += " Special Session %s" % bill.session_num

            bill_id = bill.short_bill_id
            if bill_id.strip() == "SB77" and session == "20052006":
                continue

            fsbill = Bill(bill_id, bill_session, title="", chamber=chamber)
            if (bill_id.startswith("S") and chamber == "lower") or (
                bill_id.startswith("A") and chamber == "upper"
            ):
                print("!!!! BAD ID/CHAMBER PAIR !!!!", bill)
                continue

            # Construct a fake source url
            source_url = (
                "http://leginfo.legislature.ca.gov/faces/"
                "billNavClient.xhtml?bill_id=%s"
            ) % bill.bill_id

            # The status page is the bill's source only; it is not bill text, so it is not a version (OPEN-1488).
            fsbill.add_source(source_url)

            title = ""
            type_ = ["bill"]
            subject = ""
            all_titles = set()
            summary = ""

            # Get digest test (aka "summary") from latest version.
            if bill.versions and not_archive_year:
                version = bill.versions[-1]
                nsmap = version.xml.nsmap
                xpath = "//caml:DigestText/xhtml:p"
                els = version.xml.xpath(xpath, namespaces=nsmap)
                chunks = []
                for el in els:
                    t = etree_text_content(el)
                    t = re.sub(r"\s+", " ", t)
                    t = re.sub(r"\)(\S)", lambda m: ") %s" % m.group(1), t)
                    chunks.append(t)
                summary = "\n\n".join(chunks)

            for version in bill.versions:
                if not version.bill_xml:
                    continue

                version_date = self._tz.localize(version.bill_version_action_date)

                # create a version name to match the state's format
                # 02/06/17 - Enrolled
                version_date_human = version_date.strftime("%m/%d/%y")
                version_name = "{} - {}".format(
                    version_date_human, version.bill_version_action
                )

                # The billPdf link and the text/xml link the archive reads (OPEN-1496).
                add_version_links(fsbill, version, version_name, version_date.date())

                # CA is inconsistent in that some bills have a short title
                # that is longer, more descriptive than title.
                if bill.measure_type in ("AB", "SB"):
                    impact_clause = clean_title(version.title)
                    title = clean_title(version.short_title)
                else:
                    impact_clause = None
                    if len(version.title) < len(
                        version.short_title
                    ) and not version.title.lower().startswith("an act"):
                        title = clean_title(version.short_title)
                    else:
                        title = clean_title(version.title)

                if title:
                    all_titles.add(title)

                type_ = [bill_type]

                if version.appropriation == "Yes":
                    type_.append("appropriation")

                tags = []
                if version.fiscal_committee == "Yes":
                    tags.append("fiscal committee")
                if version.local_program == "Yes":
                    tags.append("local program")
                if version.urgency == "Yes":
                    tags.append("urgency")
                if version.taxlevy == "Yes":
                    tags.append("tax levy")

                if version.subject:
                    cleaned_subjects = clean_title(version.subject)
                    # one has a super long subject, trims last few characters so still makes sense
                    if bill_id.strip() == "SB867" and session == "20232024":
                        subject = [cleaned_subjects[0:-9]]
                    # another has a colon at the end instead of a period & verify flags an empty string list item later
                    elif bill_id.strip() == "SB1211" and session == "20232024":
                        subject = cleaned_subjects[0:-2].split(": ")
                    # break up subject to actually be a list of them instead of one long string
                    else:
                        subject = (
                            cleaned_subjects.replace(".", "")
                            .replace(" ", "")
                            .split(":")
                        )
                        subject = [sub for sub in subject if len(sub) != 0]

            if not title:
                self.warning("Couldn't find title for %s, skipping" % bill_id)
                continue

            fsbill.title = title
            if summary:
                fsbill.add_abstract(summary, note="summary")
            fsbill.classification = type_
            fsbill.subject = [*set(subject)] if subject else []
            fsbill.extras["impact_clause"] = impact_clause
            fsbill.extras["tags"] = tags

            # We don't want the current title in alternate_titles
            all_titles.remove(title)

            for title in all_titles:
                fsbill.add_title(title)

            for author in version.authors:
                fsbill.add_sponsorship(
                    author.name,
                    classification=SPONSOR_TYPES[author.contribution],
                    primary=author.primary_author_flg == "Y",
                    entity_type="person",
                )
                # fsbill.sponsorships[-1]['extras'] = {'official_type': author.contribution}

            seen_actions = set()
            # the same actions in the legislature's order (seen_actions is a set)
            action_log = []
            for action in bill.actions:
                if not action.action:
                    # NULL action text seems to be an error on CA's part,
                    # unless it has some meaning I'm missing
                    continue
                actor = action.actor or chamber
                actor = actor.strip()
                match = re.match(r"(Assembly|Senate)($| \(Floor)", actor)
                if match:
                    actor = {"Assembly": "lower", "Senate": "upper"}[match.group(1)]
                elif actor.startswith("Governor"):
                    actor = "executive"
                else:

                    def replacer(matchobj):
                        if matchobj:
                            return {"Assembly": "lower", "Senate": "upper"}[
                                matchobj.group()
                            ]
                        else:
                            return matchobj.group()

                    actor = re.sub(r"^(Assembly|Senate)", replacer, actor)

                type_ = []

                act_str = action.action
                act_str = re.sub(r"\s+", " ", act_str)

                attrs = self.categorizer.categorize(act_str)

                # Add in the committee strings of the related committees, if any.
                kwargs = attrs
                matched_abbrs = committee_abbr_regex.findall(action.action)

                if re.search(r"Com[s]?. on", action.action) and not matched_abbrs:
                    msg = "Failed to extract committee abbr from %r."
                    self.logger.warning(msg % action.action)

                if matched_abbrs:
                    committees = []
                    for abbr in matched_abbrs:
                        try:
                            name = self.committee_abbr_to_name(chamber, abbr)
                            committees.append(name)
                        except KeyError:
                            msg = (
                                "Mapping contains no committee name for "
                                "abbreviation %r. Action text was %r."
                            )
                            args = (abbr, action.action)
                            self.warning(msg % args)

                    committees = filter(None, committees)
                    kwargs["committees"] = committees

                    code = re.search(r"C[SXZ]\d+", actor)
                    if code is not None:
                        code = code.group()
                        kwargs["actor_info"] = {"committee_code": code}
                    if not_archive_year:
                        assert len(list(committees)) == len(matched_abbrs)
                    for committee, abbr in zip(committees, matched_abbrs):
                        act_str = act_str.replace("Coms. on ", "")
                        act_str = act_str.replace("Com. on " + abbr, committee)
                        act_str = act_str.replace(abbr, committee)
                        if not act_str.endswith("."):
                            act_str = act_str + "."

                # Determine which chamber the action originated from.
                changed = False
                for committee_chamber in ["upper", "lower", "legislature"]:
                    if actor.startswith(committee_chamber):
                        actor = committee_chamber
                        changed = True
                        break
                if not changed:
                    actor = "legislature"

                if actor != action.actor:
                    actor_info = kwargs.get("actor_info", {})
                    actor_info["details"] = action.actor
                    kwargs["actor_info"] = actor_info

                # Add strings for related legislators, if any.
                rgx = r"(?:senator|assembly[mwp][^ .,:;]+)\s+[^ .,:;]+"
                legislators = re.findall(rgx, action.action, re.I)
                if legislators:
                    kwargs["legislators"] = legislators

                date = action.action_date
                date = self._tz.localize(date)
                date = date.date()
                if (actor, act_str, date) in seen_actions:
                    continue

                kwargs.update(self.categorizer.categorize(act_str))

                action = fsbill.add_action(
                    act_str,
                    date.strftime("%Y-%m-%d"),
                    chamber=actor,
                    classification=kwargs["classification"],
                )
                for committee in kwargs.get("committees", []):
                    action.add_related_entity(committee, entity_type="organization")
                seen_actions.add((actor, act_str, date))
                action_log.append((actor, act_str, date))

            source_url = (
                "http://leginfo.legislature.ca.gov/faces/billVotesClient.xhtml?"
            )
            source_url += f"bill_id={session}{bill.session_num}{fsbill.identifier}"

            # Votes for non archived years
            if archive_year > 2009:
                for vote_num, vote in enumerate(bill.votes):
                    if vote.vote_result == "(PASS)":
                        result = True
                    else:
                        result = False

                    if not vote.location:
                        self._skip_vote(bill_id, vote, "no location")
                        continue

                    vote_chamber = vote_chamber_of(vote.location.description)
                    if vote_chamber is None:
                        self._skip_vote(
                            bill_id, vote, "location is not Assembly or Senate"
                        )
                        continue

                    if vote.motion:
                        motion = vote.motion.motion_text or ""
                    else:
                        motion = ""

                    # OPEN-1162: the "ca" block of config/motion_classification.yaml (floor third reading only)
                    # OPEN-1426: the bill's own "Read third time ... Passed." action of the same day and chamber tells a
                    # consent-calendar floor passage from a "Special Consent" concurrence (the words are the same).
                    # Only bills (AB/SB) count: a resolution's vote is never bill passage, whatever its action reads.
                    passed_action = same_day_passage_action(
                        bill.measure_type,
                        seen_actions,
                        vote_chamber,
                        vote.vote_date_time.date(),
                    )
                    # OPEN-1549: classify the text without its " Regular Session" ending, so the consent-calendar rule
                    # sees "... Consent Calendar Second Day"; the stored motion text below is cleaned as before.
                    # OPEN-1595: the vote's own yes/no count, so a same-day re-passage after a reconsideration can be told
                    # from the reconsideration vote itself (equal to the day's last "Read third time. Passed." tally)
                    vote_ayes = len(
                        {r.legislator_name for r in vote.votes if r.vote_code == "AYE"}
                    )
                    vote_noes = len(
                        {
                            r.legislator_name
                            for r in vote.votes
                            if r.vote_code.startswith("NO")
                        }
                    )
                    tally_action = last_passage_action_with_tally(
                        bill.measure_type,
                        action_log,
                        vote_chamber,
                        vote.vote_date_time.date(),
                        vote_ayes,
                        vote_noes,
                    )
                    # OPEN-1593: the same-day passage action with this vote's count, for a floor vote whose text names no reading
                    count_action = same_day_passage_action_with_count(
                        bill.measure_type,
                        action_log,
                        vote_chamber,
                        vote.vote_date_time.date(),
                        vote_ayes,
                        vote_noes,
                    )
                    # OPEN-1621: a later "Action rescinded whereby bill was read third time, passed, ..." undoes the passage
                    rescinded_action = rescinded_passage_action(
                        bill.measure_type,
                        action_log,
                        vote_chamber,
                        vote.vote_date_time.date(),
                    )
                    # OPEN-1693: a passed vote on the day of the chamber's own "amendments concurred in." action
                    concurrence_action = same_day_concurrence_action(
                        bill.measure_type,
                        result,
                        action_log,
                        vote_chamber,
                        vote.vote_date_time.date(),
                    )
                    vtype = classify_motion(
                        "ca",
                        strip_session_suffix(motion),
                        passed_action,
                        tally_action,
                        count_action,
                        rescinded_action,
                        # OPEN-1668: only a PASSED concurrence on an AB/SB can be passage (a failed one never replaces the
                        # earlier passage vote; a resolution's is out); the text alone cannot say whether it passed
                        concurrence_counts=concurrence_can_count(
                            bill.measure_type, result
                        ),
                        concurrence_action=concurrence_action,
                    )

                    motion = clean_vote_motion(motion)

                    if not motion:
                        self._skip_vote(bill_id, vote, "blank motion")
                        continue

                    # XXX this is responsible for all the CA 'committee' votes, not
                    # sure if that's a feature or bug, so I'm leaving it as is...
                    # vote_classification = chamber if (vote_location == 'Floor') else 'committee'
                    # org = {
                    # 'name': vote_location,
                    # 'classification': vote_classification
                    # }

                    fsvote = VoteEvent(
                        motion_text=motion,
                        start_date=self._tz.localize(vote.vote_date_time),
                        result="pass" if result else "fail",
                        classification=vtype,
                        # organization=org,
                        chamber=vote_chamber,
                        bill=fsbill,
                    )
                    fsvote.extras = {"threshold": vote.threshold}

                    fsvote.add_source(source_url)
                    fsvote.dedupe_key = source_url + "#" + str(vote_num)

                    rc = {"yes": [], "no": [], "other": []}
                    for record in vote.votes:
                        if record.vote_code == "AYE":
                            rc["yes"].append(record.legislator_name)
                        elif record.vote_code.startswith("NO"):
                            rc["no"].append(record.legislator_name)
                        else:
                            rc["other"].append(record.legislator_name)

                    # Handle duplicate votes
                    for key in rc:
                        rc[key] = list(set(rc[key]))

                    for key, voters in rc.items():
                        for voter in voters:
                            fsvote.vote(key, voter)
                        # Set counts by summed votes for accuracy
                        fsvote.set_count(key, len(voters))

                    yield fsvote
            if len(bill.votes) > 0 and archive_year <= 2009:
                vote_page_url = (
                    "http://leginfo.legislature.ca.gov/faces/billVotesClient.xhtml?"
                )
                vote_page_url += (
                    f"bill_id={session}{bill.session_num}{fsbill.identifier}"
                )

                # parse the bill data page, finding the latest html text
                data = self.get(vote_page_url).content
                doc = html.fromstring(data)
                doc.make_links_absolute(vote_page_url)
                num_of_votes = len(doc.xpath("//div[@class='status']"))
                for vote_section in range(1, num_of_votes + 1):
                    lines = doc.xpath(
                        f"//div[@class='status'][{vote_section}]//div[@class='statusRow']"
                    )
                    date, result, motion, vtype, location = "", "", "", "", ""
                    votes = {}
                    for line in lines:
                        line = line.text_content().split()
                        if line[0] == "Date":
                            date = line[1]
                            date = datetime.datetime.strptime(date, "%m/%d/%y")
                            date = self._tz.localize(date)
                        elif line[0] == "Result":
                            result = "pass" if "PASS" in line[1] else "fail"
                        elif line[0] == "Motion":
                            motion = " ".join(line[1:])
                        elif line[0] == "Location":
                            location = " ".join(line[1:])
                        elif len(line) > 1:
                            if line[0] == "Ayes" and line[1] != "Count":
                                votes["yes"] = line[1:]
                            elif line[0] == "Noes" and line[1] != "Count":
                                votes["no"] = line[1:]
                            elif line[0] == "NVR" and line[1] != "Count":
                                votes["not voting"] = line[1:]
                    # Determine chamber based on location
                    first_part = location.split(" ")[0].lower()
                    vote_chamber = ""
                    if first_part in ["asm", "assembly"]:
                        vote_chamber = "lower"
                    elif first_part.startswith("sen"):
                        vote_chamber = "upper"

                    # OPEN-1162: same "ca" rules; an unlabelled vote keeps this branch's old "other"
                    vtype = classify_motion("ca", motion) or "other"
                    if len(motion) > 0:
                        fsvote = VoteEvent(
                            motion_text=motion,
                            start_date=date,
                            result=result,
                            classification=vtype,
                            chamber=vote_chamber,
                            bill=fsbill,
                        )
                        fsvote.add_source(vote_page_url)
                        fsvote.dedupe_key = vote_page_url + "#" + str(vote_section)

                        for how_voted, voters in votes.items():
                            for voter in voters:
                                voter = voter.replace(",", "")
                                fsvote.vote(how_voted, voter)
                        yield fsvote

            for analysis in bill.analyses:
                analysis_date = self._tz.localize(analysis.analysis_date)
                # create an analysis name to match the state's format
                # 05/31/20- Assembly Appropriations
                analysis_date_human = analysis_date.strftime("%m/%d/%y")
                analysis_name = "{}- {}".format(
                    analysis_date_human, analysis.committee_name
                )

                analysis_base = "https://leginfo.legislature.ca.gov/faces"

                # unfortunately this just brings you to the analysis list
                # storing analysisId and analyzingOffice for a future POST request?
                analysis_url_pdf = "{}/billAnalysisClient.xhtml?bill_id={}&analysisId={}&analyzingOffice={}".format(
                    analysis_base,
                    analysis.bill_id,
                    analysis.analysis_id,
                    analysis.committee_name.replace(" ", "+"),
                )

                fsbill.add_document_link(
                    analysis_name,
                    analysis_url_pdf,
                    classification="analysis",
                    date=analysis_date.date(),
                    media_type="application/pdf",
                    on_duplicate="ignore",
                )

            yield fsbill
            self.session.expire_all()


def etree_text_content(el):
    return html.fromstring(etree.tostring(el)).text_content()
