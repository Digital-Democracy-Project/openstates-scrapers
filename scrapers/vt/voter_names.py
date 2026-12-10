"""OPEN-1490: the names Vermont House roll calls print, in a form the importer can match.

A roll-call row is {"PersonID": "37376", "MemberName": "Casey of Montpelier", "MemberVote": "Yea"}.
The text after " of " is the member's town, not their district ("Casey of Montpelier" is Conor
Casey, Washington-4), so it cannot be matched against a person's district. The importer
(openstates-core `resolve_person`) matches a bare name against a person's name, other_names or
family name, and two sitting members who share a surname ("Casey", "White", "Long") leave it
with "multiple people", so every such vote has no person.

PersonID is the legislature's own id for the member, and every Vermont person file already
carries it in a legislature.vermont.gov/people/single/<year>/<PersonID> link. So when a surname
is printed more than once in one roll call, the voter id asks for the person holding a link
that ends in that PersonID, and the name is kept as printed ("Casey of Montpelier"). A surname
printed once stays the bare name it always was, so the votes that resolve today do not change.
"""
import collections
import re

from openstates.utils import _make_pseudo_id


def split_member(member):
    """("Casey of Montpelier" row) -> (surname, name as printed, PersonID or None)."""
    printed = member["MemberName"].strip()
    surname = printed.split(" of ")[0].strip()
    return surname, printed, str(member.get("PersonID") or "").strip() or None


def voters(roll_call):
    """[(vote option, name, voter id or None)] for every row of one roll call.

    `voter id` is None for a name the importer should match as it always did.
    """
    rows = [(m["MemberVote"],) + split_member(m) for m in roll_call]
    surname_counts = collections.Counter(surname for _, surname, _, _ in rows)
    result = []
    for option, surname, printed, person_id in rows:
        if surname_counts[surname] > 1 and person_id:
            link = r"/people/single/\d{4}/" + re.escape(person_id) + "$"
            result.append((option, printed, _make_pseudo_id(links__url__regex=link)))
        else:
            result.append((option, surname, None))
    return result
