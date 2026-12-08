"""OPEN-1420: LegiScan voter NAMES for the Illinois repository reader's counts-only floor vote events.

Spec: ddp-infra PLAN-illinois-legiscan-named-votes.md (sections 3 to 8). The repository reader (repository_bills.py) records a floor vote
only as counts. When it is given the weekly LegiScan dataset for the General Assembly (the zip OPEN-1421 writes, or the same files
unpacked; an optional path, see IlRepositoryBillScraper), this module attaches the NAMES of the voters to an event, and nothing else:

* a LegiScan roll call is attached to an event only when ONE roll call and ONE event share the whole key (bill, chamber, date, yea
  equals our yes, nay equals our no). More than one fit on either side: nothing is attached to any of them and each is listed;
* ILGA keeps the counts, the result, the date and the motion text; LegiScan's `passed` flag and every other field are not read;
* no event is ever created from LegiScan alone; committee roll calls (the description names a committee) are ignored;
* a second source on the event points at the roll call's LegiScan permalink (CC BY 4.0, the credit line rides on it);
* nothing is remembered between runs: every run builds each event from the repository's files and attaches names from the dataset it
  is given, so the newest dataset wins. The event's identity fields (session, bill, motion text, start date, chamber) are never touched,
  because core's import matches a re-emitted event on them and replaces its voters (OPEN-1419);
* nothing from LegiScan goes into the motion text or the date.

Each voter is resolved to our person file by chamber + district + the role window on the roll call's date + last name (the people
repo's data/il/legislature AND data/il/retired). A voter that cannot be resolved stays a named voter with LegiScan's spelling and no
person link (the pipeline's existing unmatched-voter treatment), never dropped and never forced onto the seat's current holder.
No request is made to legiscan.com or anywhere else: the dataset is a file.
"""
import collections
import datetime
import json
import os
import re
import unicodedata
import zipfile

import yaml

CHAMBERS = {"H": "lower", "S": "upper"}
ROLES = {"Rep": "lower", "Sen": "upper"}
# LegiScan's vote_text -> the vote option the event records (the plan's section 3: yes, no, not voting, absent lists)
OPTIONS = {"Yea": "yes", "Nay": "no", "NV": "not voting", "Absent": "absent"}
BILL_NUMBER_RE = re.compile(r"^(?P<prefix>[A-Za-z]+)0*(?P<number>\d+)$")
MEMBER_RE = re.compile(r"(?:^|/)(?P<kind>bill|vote|people)/(?P<stem>[^/]+)\.json$")
NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def bill_identifier(bill_number):
    """LegiScan 'HB0001' -> our 'HB 1' (type letters, then the number without leading zeros); None for another shape."""
    m = BILL_NUMBER_RE.match(bill_number or "")
    return f"{m.group('prefix').upper()} {int(m.group('number'))}" if m else None


def is_committee(roll_call):
    """The plan's rule for a committee roll call: LegiScan's description names a committee. (6,751 of 9,208 in the 104th GA dataset, and
    exactly the ones whose state link is a committeevotes page.)"""
    return "committee" in (roll_call.get("desc") or "").lower()


# -- the dataset ---------------------------------------------------------------------------------------------------------------


class Dataset:
    """One General Assembly's LegiScan JSON dataset, read from a zip or from the unpacked directory. Files are read on demand: the bill
    files once at the start (bill number, roll call ids, permalinks), a roll call's vote file only when its bill is built, the people
    files once. `session_folder`, only needed when the path holds more than one session, is a text the session's folder name contains."""

    def __init__(self, path, session_folder=None):
        self.path = path
        self._zip = None
        index = collections.defaultdict(
            lambda: collections.defaultdict(dict)
        )  # folder -> kind -> stem -> member name
        if os.path.isdir(path):
            names = []
            for root, _dirs, files in os.walk(path):
                for f in files:
                    names.append(os.path.relpath(os.path.join(root, f), path))
        else:
            self._zip = zipfile.ZipFile(path)
            names = self._zip.namelist()
        for name in names:
            m = MEMBER_RE.search(name.replace(os.sep, "/"))
            if m:
                folder = name.replace(os.sep, "/")[: m.start()]
                index[folder][m.group("kind")][m.group("stem")] = name
        folders = [f for f in index if index[f]["bill"]]
        if session_folder and len(folders) > 1:
            folders = [f for f in folders if session_folder in f]
        if len(folders) != 1:
            raise ValueError(
                f"{path}: expected the files of exactly one session, found {len(folders)} ({sorted(folders)[:3]})"
            )
        self.members = index[folders[0]]
        self.mtime = datetime.date.fromtimestamp(os.path.getmtime(path)).isoformat()
        self.bills = (
            {}
        )  # LegiScan bill number ('HB0001') -> {"bill_id", "roll_calls": {roll_call_id: permalink or None, ...}}
        self.listed = (
            {}
        )  # roll_call_id -> {"bill_number", "desc", "date"} as the bill file lists it
        for stem, name in self.members["bill"].items():
            bill = self._json(name)["bill"]
            number = bill.get("bill_number") or stem
            entry = {"bill_id": bill.get("bill_id"), "roll_calls": {}}
            for rc in bill.get("votes") or []:
                entry["roll_calls"][rc["roll_call_id"]] = rc.get("url")
                self.listed[rc["roll_call_id"]] = {
                    "bill_number": number,
                    "desc": rc.get("desc", ""),
                    "date": rc.get("date", ""),
                }
            self.bills[number] = entry
        self.people = {}
        for stem, name in self.members["people"].items():
            person = self._json(name)["person"]
            self.people[person["people_id"]] = person
        # the dataset's own date: the newest roll call date it lists, and the file's modification date
        dates = [r["date"] for r in self.listed.values() if r["date"]]
        self.newest_roll_call = max(dates) if dates else None

    def _json(self, name):
        if self._zip is not None:
            with self._zip.open(name) as f:
                return json.load(f)
        with open(os.path.join(self.path, name), encoding="utf-8") as f:
            return json.load(f)

    def roll_calls(self, bill_number):
        """The roll calls of one bill as read from their vote files: [{**roll_call, "url": permalink or None}]. An id the bill lists but
        the dataset holds no file for is skipped (the caller reports it through the length difference)."""
        entry = self.bills.get(bill_number)
        if not entry:
            return []
        found = []
        for rc_id, url in entry["roll_calls"].items():
            name = self.members["vote"].get(str(rc_id))
            if name:
                found.append(dict(self._json(name)["roll_call"], url=url))
        return found


# -- the people crosswalk --------------------------------------------------------------------------------------------------------


def _fold(text):
    """Case, accents and hyphens folded: 'Eva-Dina Delgado' -> 'eva dina delgado'. Punctuation other than the comma is dropped."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = text.replace("-", " ")
    text = re.sub(r"[^\w\s,]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _drop_suffix(folded):
    words = folded.split()
    while words and words[-1] in NAME_SUFFIXES:
        words.pop()
    return " ".join(words)


class People:
    """Our Illinois person files (the people repo's data/il/legislature and data/il/retired), read once. `lookup` is the seat-and-date
    rule of the plan's section 4: same chamber, same district, the roll call's date inside a role's window (an absent end date means still
    serving), and the last name matching our family name or one of the person's other names after case, accents and hyphens are folded."""

    def __init__(self, root):
        self.seats = (
            []
        )  # {id, name, chamber, district (int), start, end, family, names (folded name forms)}
        found = 0
        for folder in ("legislature", "retired"):
            directory = os.path.join(root, "data", "il", folder)
            if not os.path.isdir(directory):
                raise ValueError(
                    f"{directory}: no such directory (the people repo checkout the loader reads)"
                )
            for name in sorted(os.listdir(directory)):
                if not name.endswith((".yml", ".yaml")):
                    continue
                with open(os.path.join(directory, name), encoding="utf-8") as f:
                    person = yaml.safe_load(f) or {}
                found += 1
                forms = [person.get("name", "")] + [
                    o.get("name", "") for o in person.get("other_names") or []
                ]
                for role in person.get("roles") or []:
                    chamber = role.get("type")
                    district = str(role.get("district", "")).strip()
                    if chamber not in ("lower", "upper") or not district.isdigit():
                        continue
                    self.seats.append(
                        {
                            "id": person.get("id"),
                            "name": person.get("name"),
                            "chamber": chamber,
                            "district": int(district),
                            "start": str(role.get("start_date") or "")[:10],
                            "end": str(role.get("end_date") or "")[:10],
                            "family": _drop_suffix(
                                _fold(person.get("family_name", ""))
                            ),
                            "forms": [_fold(x) for x in forms if x],
                        }
                    )
        if not found:
            raise ValueError(
                f"{root}: no person files under data/il/legislature or data/il/retired"
            )

    @staticmethod
    def _name_fits(seat, last, full):
        """Whether LegiScan's last name (folded, suffix dropped) is the seat holder's: the family name, or the surname of any other name
        form ('Last, First' before the comma; 'First Last' as its last words), or the whole name."""
        if last and last == seat["family"]:
            return True
        for form in seat["forms"]:
            if form == full:
                return True
            if "," in form:
                if last and _drop_suffix(form.split(",")[0].strip()) == last:
                    return True
            elif last and (
                _drop_suffix(form) == last or _drop_suffix(form).endswith(" " + last)
            ):
                return True
        return False

    def lookup(self, person, on):
        """(person file id, our name, None) for one LegiScan person on one date, or (None, None, "unknown" | "ambiguous")."""
        chamber = ROLES.get(person.get("role"))
        digits = re.sub(r"\D", "", person.get("district") or "")
        if chamber is None or not digits:
            return None, None, "unknown"
        last = _drop_suffix(_fold(person.get("last_name", "")))
        full = _drop_suffix(_fold(person.get("name", "")))
        hits = {}
        for seat in self.seats:
            if (
                seat["chamber"] == chamber
                and seat["district"] == int(digits)
                and (not seat["start"] or seat["start"] <= on)
                and (not seat["end"] or on <= seat["end"])
                and self._name_fits(seat, last, full)
            ):
                hits[seat["id"]] = seat["name"]
        if len(hits) == 1:
            ((pid, name),) = hits.items()
            return pid, name, None
        return None, None, "ambiguous" if hits else "unknown"


# -- the match -------------------------------------------------------------------------------------------------------------------


class Report:
    """What a run did, printed by the reader at the end (the plan's section 10 step 4 reads it)."""

    def __init__(self):
        self.counts = collections.Counter()
        self.lines = (
            []
        )  # one line per case a person should read (bill, date, both counts ...)
        self.unlinked = (
            collections.Counter()
        )  # (people_id, LegiScan name, why) -> voters left without a person link

    def add(self, key, line=None):
        self.counts[key] += 1
        if line:
            self.lines.append(line)

    def summary(self, dataset):
        c = self.counts
        head = (
            f"LegiScan dataset {dataset.path}: newest roll call {dataset.newest_roll_call}, file dated {dataset.mtime}; "
            f"{len(dataset.bills)} bill file(s), {len(dataset.listed)} roll call(s)"
        )
        body = (
            f"LegiScan names: matched {c['matched']}; count differs {c['count differs']}; date differs {c['date differs']}; "
            f"ambiguous, event fits several roll calls {c['ambiguous event']}; ambiguous, roll call fits several events "
            f"{c['ambiguous roll call']}; roll calls without an event {c['roll call without event']} "
            f"(of which bill not read or not in the repository {c['roll call bill not read']}); "
            f"events without a roll call {c['event without roll call']}; committee roll calls ignored {c['committee']}; "
            f"unknown bill prefix {c['unknown prefix']}; roll calls skipped as unusable {c['unusable']}; "
            f"voters without a person link {sum(self.unlinked.values())}"
        )
        return (
            [head, body]
            + self.lines
            + [
                f"LegiScan voter without a person link: people_id {pid} {name!r} ({why}) in {n} roll call(s)"
                for (pid, name, why), n in sorted(self.unlinked.items(), key=str)
            ]
        )


class Matcher:
    """The Illinois reader's LegiScan layer: one per run. `attach` is called once per bill with the events the reader built for it."""

    def __init__(self, dataset, people, known_prefixes):
        self.dataset = dataset
        self.people = people
        self.known_prefixes = known_prefixes
        self.report = Report()
        self.read = set()  # LegiScan bill numbers whose events were offered this run
        self._by_identifier = collections.defaultdict(list)
        for number in dataset.bills:
            ident = bill_identifier(number)
            if ident:
                self._by_identifier[ident].append(number)

    @staticmethod
    def _key(chamber, date, yes, no):
        return (chamber, date, yes, no)

    def attach(self, identifier, built, warn=lambda *a: None):
        """Attach names to those of `built` ([(VoteEvent, chamber "lower"|"upper")] of the bill `identifier`, e.g. 'HB 1': the chamber is
        the one the reader read from the action) that match one LegiScan roll call each."""
        chambers = {id(e): chamber for e, chamber in built}
        events = [e for e, _ in built]
        numbers = self._by_identifier.get(identifier, [])
        if len(numbers) != 1:
            if events or numbers:
                warn(
                    "%s: %s LegiScan bill file(s) for this bill: no names attached",
                    identifier,
                    len(numbers),
                )
            return
        number = numbers[0]
        self.read.add(number)
        prefix = identifier.split()[0]
        rolls = []
        for rc in self.dataset.roll_calls(number):
            if is_committee(rc):
                self.report.add("committee")
            elif prefix not in self.known_prefixes:
                self.report.add(
                    "unknown prefix",
                    f"{identifier}: LegiScan roll call {rc['roll_call_id']} has the bill prefix {prefix}, which the reader does not classify: not matched",
                )
            else:
                rolls.append(rc)

        def ekey(e):
            counts = {c["option"]: c["value"] for c in e.counts}
            return self._key(
                chambers[id(e)], e.start_date, counts.get("yes"), counts.get("no")
            )

        def rkey(r):
            return self._key(
                CHAMBERS.get(r.get("chamber")),
                r.get("date"),
                r.get("yea"),
                r.get("nay"),
            )

        fits_event = {id(e): [r for r in rolls if rkey(r) == ekey(e)] for e in events}
        fits_roll = {
            r["roll_call_id"]: [e for e in events if ekey(e) == rkey(r)] for r in rolls
        }
        used = set()
        for e in events:
            rs = fits_event[id(e)]
            if len(rs) == 1 and len(fits_roll[rs[0]["roll_call_id"]]) == 1:
                if self._attach_one(identifier, e, rs[0], warn):
                    self.report.add("matched")
                used.add(rs[0]["roll_call_id"])
            elif len(rs) > 1:
                self.report.add(
                    "ambiguous event",
                    f"{identifier} {chambers[id(e)]} {e.start_date} {ekey(e)[2]}-{ekey(e)[3]}: the event fits {len(rs)} LegiScan roll calls ({', '.join(str(r['roll_call_id']) for r in rs)}): no names attached",
                )
                used.update(r["roll_call_id"] for r in rs)
        for r in rolls:
            es = fits_roll[r["roll_call_id"]]
            if len(es) > 1:
                self.report.add(
                    "ambiguous roll call",
                    f"{identifier} LegiScan roll call {r['roll_call_id']} ({r.get('date')} {r.get('yea')}-{r.get('nay')}) fits {len(es)} of our events: no names attached",
                )
                used.add(r["roll_call_id"])
        # what is left on either side: a near miss (same bill and chamber, and the date or the counts agree) or nothing at all
        near_rolls = set()
        for e in events:
            if fits_event[
                id(e)
            ]:  # matched, or ambiguous (already reported): it has a partner on the whole key
                continue
            ec, ed, ey, en = ekey(e)
            near = False
            for r in rolls:
                if r["roll_call_id"] in used or rkey(r)[0] != ec:
                    continue
                _, rd, ry, rn = rkey(r)
                if rd == ed and (ry, rn) != (ey, en):
                    self.report.add(
                        "count differs",
                        f"{identifier} {ec} {ed}: ours {ey}-{en}, LegiScan roll call {r['roll_call_id']} {ry}-{rn}: counts differ, no names attached",
                    )
                elif (ry, rn) == (ey, en) and rd != ed:
                    self.report.add(
                        "date differs",
                        f"{identifier} {ec} {ey}-{en}: ours {ed}, LegiScan roll call {r['roll_call_id']} {rd}: dates differ, no names attached",
                    )
                else:
                    continue
                near = True
                near_rolls.add(r["roll_call_id"])
            if not near:
                self.report.add(
                    "event without roll call",
                    f"{identifier} {ec} {ed} {ey}-{en}: no LegiScan roll call: stays counts-only",
                )
        for r in rolls:
            if r["roll_call_id"] not in used and r["roll_call_id"] not in near_rolls:
                self.report.add(
                    "roll call without event",
                    f"{identifier} LegiScan roll call {r['roll_call_id']} {r.get('date')} {rkey(r)[0]} {r.get('yea')}-{r.get('nay')} {r.get('desc')!r}: no event of ours, none created",
                )

    def _attach_one(self, identifier, event, roll_call, warn):
        url = roll_call.get("url")
        listed = {}
        problem = None
        if not url:
            problem = "no permalink for the roll call in its bill file"
        votes = roll_call.get("votes") or []
        for v in votes:
            option = OPTIONS.get(v.get("vote_text"))
            if option is None:
                problem = f"unknown vote_text {v.get('vote_text')!r}"
            elif v["people_id"] in listed:
                problem = f"people_id {v['people_id']} listed twice"
            elif v["people_id"] not in self.dataset.people:
                problem = (
                    f"people_id {v['people_id']} is not in the dataset's people list"
                )
            else:
                listed[v["people_id"]] = option
        if not problem:
            tally = collections.Counter(listed.values())
            if (tally["yes"], tally["no"]) != (
                roll_call.get("yea"),
                roll_call.get("nay"),
            ) or (
                tally["not voting"] != roll_call.get("nv")
                or tally["absent"] != roll_call.get("absent")
            ):
                problem = "the voter list does not add up to the roll call's own counts"
        if problem:
            self.report.add(
                "unusable",
                f"{identifier} LegiScan roll call {roll_call['roll_call_id']}: {problem}: no names attached",
            )
            return False
        resolved = (
            []
        )  # (option, our person's name or LegiScan's spelling, people_id, our person file id, why not)
        for pid in sorted(
            listed,
            key=lambda p: (listed[p], self.dataset.people[p].get("last_name", ""), p),
        ):
            ls = self.dataset.people[pid]
            ours_id, ours, why = self.people.lookup(ls, roll_call["date"])
            resolved.append((listed[pid], ours or ls.get("name"), pid, ours_id, why))
        linked = [r[3] for r in resolved if r[3]]
        if len(linked) != len(set(linked)):
            # two LegiScan people_ids that are one of our people: the one-to-one crosswalk of the plan's section 4 is broken here
            self.report.add(
                "unusable",
                f"{identifier} LegiScan roll call {roll_call['roll_call_id']}: two LegiScan people resolve to one person file: no names attached",
            )
            return False
        for option, name, pid, ours_id, why in resolved:
            if not ours_id:
                self.report.unlinked[
                    (pid, self.dataset.people[pid].get("name"), why)
                ] += 1
            event.vote(option, name)
        event.add_source(url, note="LegiScan roll call (named votes, CC BY 4.0)")
        return True

    def finish(self):
        """After the last bill: the LegiScan roll calls of bills this run never built (not in the repository, or not read this run)."""
        for rc_id, rc in self.dataset.listed.items():
            if rc["bill_number"] in self.read or is_committee(rc):
                continue
            self.report.counts["roll call without event"] += 1
            self.report.counts["roll call bill not read"] += 1
        return self.report.summary(self.dataset)
