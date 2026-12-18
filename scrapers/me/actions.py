import re
from utils.actions import Rule, BaseCategorizer


rules = (
    Rule(
        [
            (
                r"(?P<yes_votes>\d+) Yeas - (?P<no_votes>\d+) "
                r"Nays- (?P<excused>\d+) Excused - (?P<absent>\d+) Absent"
            ),
            (
                r"(?P<yes_votes>\d+) -Yeas, (?P<no_votes>\d+) -Nays, "
                r"(?P<excused>\d+) -Excused, (?P<absent>\d+) -Absent"
            ),
            r"(?P<committees>Committee on .+?) suggested and ordered printed",
            (
                r"\(Yeas (?P<yes_votes>\d+) - Nays (?P<no_votes>\d+) - Absent "
                r"(?P<absent>\d+) - Excused (?P<excused>\d+)\)( \(Vacancy "
                r"(?P<vacant>\d+)\))?"
            ),
        ]
    ),
    Rule(
        [
            r"Representative (?P<legislators>.+?) of \S+",
            r"Senator (?P<legislators>.+?of \S+)",
            r"Representative (?P<legislators>[A-Z]+?( of [A-Za-z]+))",
            r"Senator (?P<legislators>\S+ of \S+)",
            r"Representative [A-Z ]+? of \S+",
        ]
    ),
    Rule(
        "REFERRED to the (?P<committees>Committee on [A-Z ]+(?![a-z]))",
        "referral-committee",
    ),
    Rule(["READ A SECOND TIME"], ["reading-2"]),
    Rule(["read once"], ["reading-1"]),
    Rule("finally passed", "passage"),
    Rule("passed to be enacted", "passage"),
    Rule(r"COMMITTED to the (?P<committees>Committee on .+?)\.", "referral-committee"),
    Rule(r"Sent to the Engrossing Department", "became-law"),
    # OPEN-1744: Maine has no "Vetoed by the Governor" line. The governor's veto is the bill "having been
    # returned by the Governor, together with objections", which opens the override vote (the House's
    # question line, or the Senate's one line that also carries the result)
    Rule(
        r"having been returned by the Governor, together with objections",
        "executive-veto",
    ),
    # the House's result line when the override carries (the question line says "Shall this Bill become")
    Rule(
        r"that the Bill become a law notwithstanding the objections of the Governor",
        "veto-override-passage",
    ),
    Rule(r"VETO was NOT SUSTAINED", "veto-override-passage"),
    Rule(r"VETO was OVERRIDDEN", "veto-override-passage"),
    Rule(r"VETO was SUSTAINED", "veto-override-failure"),
    # amendment adoptions also end in "READ and ADOPTED."
    Rule(
        r"^(?!.*Amendment \").*READ and (PASSED|ADOPTED)(, in concurrence)?\.$",
        "passage",
    ),
    Rule(r"ENGROSSED", "reading-3"),
    Rule(r"Received by the ", "receipt"),
    # not a floor amendment to a committee amendment
    Rule(
        r"^(?:(?!(House|Senate) Amendment).)*Committee Amendment(?=.*ADOPTED)",
        "committee-passage-favorable",
    ),
    Rule(r"DEAD", "failure"),
    # "the Bill FAILED PASSAGE TO BE ENGROSSED AS AMENDED by Committee Amendment"
    # is the bill failing, not the amendment
    Rule(
        r"^(?!.*FAILED PASSAGE TO BE ENGROSSED)(?=.*Committee Amendment)(?=.*FAILED)",
        "amendment-failure",
    ),
    Rule(
        [
            r"^(?!.*RECONSIDER).*FAIL(ED|URE)( of)? "
            r"(PASSAGE TO BE ENACTED|ENACTMENT|FINAL PASSAGE)",
            r"^(Subsequently, )?PASSAGE TO BE ENACTED.*FAILED",
        ],
        "failure",
    ),
    Rule(r"Withdraw", "withdrawal"),
    Rule(r"REFER to the Committee", "referral-committee"),
    # House "the Majority ... Report was ACCEPTED", Senate "... Report ACCEPTED",
    # and lettered "REPORT A Ought Not to Pass was ACCEPTED"
    Rule(r"Ought Not to Pass( Report)? (was )?ACCEPTED", "committee-failure"),
)


class Categorizer(BaseCategorizer):
    rules = rules

    def categorize(self, text):
        """Wrap categorize and add boilerplate committees."""
        attrs = BaseCategorizer.categorize(self, text)
        committees = attrs["committees"]
        for committee in re.findall(committees_rgx, text):
            if committee not in committees:
                committees.append(committee)
        return attrs

    def post_categorize(self, attrs):
        res = set()
        if "legislators" in attrs:
            for text in attrs["legislators"]:
                rgx = r"(,\s+(?![a-z]\.)|\s+and\s+)"
                legs = re.split(rgx, text)
                legs = filter(lambda x: x not in [", ", " and "], legs)
                res |= set(legs)
        attrs["legislators"] = list(res)

        res = set()
        if "committees" in attrs:
            for text in attrs["committees"]:
                text = text.strip()
                res.add(text)
        attrs["committees"] = list(res)
        return attrs


actor_regex = [
    (re.compile(r"(in|by) senate", re.I), "upper"),
    (re.compile(r"(in|by) house", re.I), "lower"),
    (re.compile(r"by governor", re.I), "executive"),
]


# OPEN-1745: a joint standing committee has members of both chambers, so what it (or the Legislature's
# Joint Rules) does with a bill is the Legislature's, not one chamber's. The floor docket files these lines
# under "Senate" or "House": the Joint Rule 310 "Placed in Legislative Files (DEAD)" line of a bill that
# never left committee, and the committee's own "possession" lines. A line that says the bill died in the
# possession of a chamber ("Died in Possession of the Senate ... PLACED IN THE LEGISLATIVE FILES") is that
# chamber's, and so is a floor vote on a report (an "Ought Not to Pass Report ... ACCEPTED" line, or a
# "Placed in Legislative Files (DEAD) Roll Call Number ..." line, which carries the Senate's roll call).
JOINT_COMMITTEE_LINES = re.compile(
    r"^(?:Pursuant to Joint Rule [\d.]+,? )?Placed in (?:the )?Legislative Files\.? \(DEAD\.?\)\.?$"
    r"|\bin (?:the )?possession of the Committee\b",
    re.I,
)


def joint_committee_chamber(action_text, chamber):
    """The chamber a docket line is stored under: "legislature" for a joint committee's line, else its own."""
    if chamber in ("upper", "lower") and JOINT_COMMITTEE_LINES.search(action_text):
        return "legislature"
    return chamber


def get_actor(action_text, chamber, rgxs=actor_regex):
    """Guess the actor for a particular action."""
    for r, actor in rgxs:
        m = r.search(action_text)
        if m:
            return actor
    return chamber


committees = [
    "AGRICULTURE, CONSERVATION AND FORESTRY",
    "APPROPRIATIONS AND FINANCIAL AFFAIRS",
    "CRIMINAL JUSTICE AND PUBLIC SAFETY",
    "EDUCATION AND CULTURAL AFFAIRS",
    "ENERGY, UTILITIES AND TECHNOLOGY",
    "ENVIRONMENT AND NATURAL RESOURCES",
    "HEALTH AND HUMAN SERVICES",
    "INLAND FISHERIES AND WILDLIFE",
    "INSURANCE AND FINANCIAL SERVICES",
    "JOINT RULES",
    "JUDICIARY",
    "LABOR, COMMERCE, RESEARCH AND ECONOMIC DEVELOPMENT",
    "MARINE RESOURCES",
    "REGULATORY FAIRNESS AND REFORM",
    "STATE AND LOCAL GOVERNMENT",
    "TAXATION",
    "TRANSPORTATION",
    "VETERANS AND LEGAL AFFAIRS",
]
committees_rgx = "(%s)" % "|".join(sorted(committees, key=len, reverse=True))
