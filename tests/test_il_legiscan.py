"""OPEN-1420: LegiScan voter names on the Illinois repository reader's counts-only floor vote events.

Everything here is hand-built with synthetic names (no real dataset, no real person): a dataset in the shape of LegiScan's JSON
(bill/, vote/, people/), our people files, and the real SB 2111 bill-status file of tests/fixtures/il_open1138, whose four floor events are
known from the file itself:

    SB 2111  upper  2025-04-10  48-4     Third Reading
    SB 2111  lower  2025-10-31  72-32    Third Reading (House)
    SB 2111  upper  2025-10-31  36-21    House Floor Amendment No. 3 Senate Concurs
    SB 2111  upper  2025-10-31  36-21    House Floor Amendment No. 4 Senate Concurs     (the same key as the one above: ambiguous)

The plan's section 3 rows are the tests: matched, count or date differs, ambiguous both ways, LegiScan-only, ours-only, committee.
"""
import itertools
import json
import os
import re
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))
sys.path.insert(0, os.path.dirname(__file__))

from il import legiscan  # noqa: E402
from il import repository_bills  # noqa: E402
from test_il_repository import REAL, Net, listing, row, run  # noqa: E402

HERE = os.path.dirname(__file__)
SB = "SB0002111"
FOLDER = "IL/2025-2026_104th_General_Assembly"
UNIQUE = (
    itertools.count()
)  # every built dataset and people checkout gets its own folder
EVENT1 = ("upper", "2025-04-10", 48, 4)
EVENT2 = ("lower", "2025-10-31", 72, 32)
CONCUR = ("upper", "2025-10-31", 36, 21)


# -- builders ---------------------------------------------------------------------------------------------------------------------


def person_id(chamber, district):
    return (1000 if chamber == "upper" else 2000) + district


def last_name(chamber, district):
    return f"{'Upper' if chamber == 'upper' else 'Lower'}{district}"


def legiscan_person(chamber, district, **kw):
    prefix, role = ("SD", "Sen") if chamber == "upper" else ("HD", "Rep")
    p = {
        "people_id": person_id(chamber, district),
        "role": role,
        "district": f"{prefix}-{district:03d}",
        "first_name": "Sam",
        "last_name": last_name(chamber, district),
    }
    p["name"] = f"{p['first_name']} {p['last_name']}"
    p.update(kw)
    return p


def our_person(
    chamber,
    district,
    start="2023-01-11",
    end=None,
    name=None,
    other_names=(),
    family=None,
):
    last = family or last_name(chamber, district)
    role = {
        "type": chamber,
        "district": str(district),
        "start_date": start,
        "jurisdiction": "x",
    }
    if end:
        role["end_date"] = end
    return {
        "id": f"ocd-person/{chamber}-{district}-{start}",
        "name": name or f"Sam {last}",
        "family_name": last,
        "roles": [role],
        "other_names": [{"name": n} for n in other_names],
    }


def seats(chamber, count):
    return [(chamber, d) for d in range(1, count + 1)]


def roll_call(rc_id, key, voters=None, desc="Third Reading", **kw):
    """A LegiScan roll call whose voters are the first `yea` of `chamber`'s members voting Yea, then `nay` Nay, then nv NV."""
    chamber, date, yea, nay = key
    nv, absent = kw.pop("nv", 1), kw.pop("absent", 1)
    if voters is None:
        n, voters = 0, []
        for text, count in (("Yea", yea), ("Nay", nay), ("NV", nv), ("Absent", absent)):
            for _ in range(count):
                n += 1
                voters.append({"people_id": person_id(chamber, n), "vote_text": text})
    rc = {
        "roll_call_id": rc_id,
        "bill_id": 1,
        "date": date,
        "desc": desc,
        "yea": yea,
        "nay": nay,
        "nv": nv,
        "absent": absent,
        "total": yea + nay + nv + absent,
        "passed": 1,
        "chamber": "S" if chamber == "upper" else "H",
        "votes": voters,
    }
    rc.update(kw)
    return rc


def write_dataset(
    tmp_path, rolls, bill_number=SB, extra_people=(), zipped=False, extra_bills=()
):
    """The files of one session. Returns the path (a zip, or the folder)."""
    files = {}
    listed = [
        {
            "roll_call_id": r["roll_call_id"],
            "date": r["date"],
            "desc": r["desc"],
            "yea": r["yea"],
            "nay": r["nay"],
            "url": f"https://legiscan.example/IL/rollcall/{bill_number}/id/{r['roll_call_id']}",
        }
        for r in rolls
    ]
    files[f"bill/{bill_number}.json"] = {
        "bill": {"bill_id": 1, "bill_number": bill_number, "votes": listed}
    }
    for extra in extra_bills:
        files[f"bill/{extra['bill_number']}.json"] = {"bill": extra}
    for r in rolls:
        files[f"vote/{r['roll_call_id']}.json"] = {"roll_call": r}
    everyone = {
        legiscan_person(c, d)["people_id"]: legiscan_person(c, d)
        for c, d in seats("upper", 61) + seats("lower", 118)
    }
    for p in extra_people:
        everyone[p["people_id"]] = p
    for pid, p in everyone.items():
        files[f"people/{pid}.json"] = {"person": p}
    base = tmp_path / f"dataset{next(UNIQUE)}"
    base.mkdir()
    if zipped:
        path = base / "IL.zip"
        with zipfile.ZipFile(path, "w") as z:
            for name, body in files.items():
                z.writestr(f"{FOLDER}/{name}", json.dumps(body))
            z.writestr("IL/LICENSE", "CC BY 4.0")
        return str(path)
    for name, body in files.items():
        target = base / FOLDER / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(body))
    return str(base)


def write_people(tmp_path, current=(), retired=()):
    """The people repo checkout: data/il/legislature and data/il/retired. By default every seat has its current holder."""
    import yaml

    root = tmp_path / f"people{next(UNIQUE)}"
    for folder, persons in (("legislature", current), ("retired", retired)):
        d = root / "data" / "il" / folder
        d.mkdir(parents=True, exist_ok=True)
        for i, p in enumerate(persons):
            (d / f"p{i}.yml").write_text(yaml.safe_dump(p))
    return str(root)


def all_current():
    return [our_person(c, d) for c, d in seats("upper", 61) + seats("lower", 118)]


def run_il(dataset=None, people=None, **kw):
    net = Net(
        listing(row("10400SB2111.xml")), {"10400SB2111.xml": REAL["10400SB2111.xml"]}
    )
    objects, scraper = run(net, legiscan_dataset=dataset, people_dir=people, **kw)
    events = [o for o in objects if o._type == "vote_event"]
    return events, scraper


def by_motion(events):
    return {
        e.motion_text.split(" - ")[0].split(" Senate Concurs")[0]: e for e in events
    }


def voters(event, option):
    return sorted(v["voter_name"] for v in event.votes if v["option"] == option)


@pytest.fixture
def people(tmp_path):
    return write_people(tmp_path, current=all_current())


# -- section 3: the outcomes --------------------------------------------------------------------------------------------------------


def test_one_roll_call_and_one_event_on_the_whole_key_get_the_names_and_nothing_else_changes(
    tmp_path, people
):
    dataset = write_dataset(tmp_path, [roll_call(11, EVENT1)])
    events, scraper = run_il(dataset, people)
    plain, _ = run_il()
    first = [e for e in events if e.start_date == "2025-04-10"][0]
    assert voters(first, "yes") == sorted(f"Sam Upper{d}" for d in range(1, 49))
    assert voters(first, "no") == sorted(f"Sam Upper{d}" for d in range(49, 53))
    assert voters(first, "not voting") == ["Sam Upper53"] and voters(
        first, "absent"
    ) == ["Sam Upper54"]
    # ILGA keeps counts, result, date and motion: identical to the run without a dataset
    twin = [e for e in plain if e.start_date == "2025-04-10"][0]
    for field in (
        "counts",
        "result",
        "start_date",
        "motion_text",
        "organization",
        "bill_identifier",
        "legislative_session",
    ):
        assert getattr(first, field) == getattr(twin, field)
    # the second source is the roll call's permalink; the ILGA source stays first
    assert [s["url"] for s in first.sources][1:] == [
        f"https://legiscan.example/IL/rollcall/{SB}/id/11"
    ]
    assert first.sources[0]["url"].startswith("https://ftp.ilga.gov/")
    # the other three events have no roll call: counts-only, no voters, no second source
    others = [e for e in events if e is not first]
    assert all(e.votes == [] and len(e.sources) == 1 for e in others)
    assert any("matched 1;" in line for line in scraper.infos)


def test_the_result_comes_from_ilga_never_from_legiscans_passed_flag(tmp_path, people):
    dataset = write_dataset(tmp_path, [roll_call(11, EVENT1, passed=0)])
    events, _ = run_il(dataset, people)
    assert [e.result for e in events if e.start_date == "2025-04-10"] == ["pass"]


def test_a_count_that_differs_attaches_nothing_and_prints_both_counts(tmp_path, people):
    dataset = write_dataset(tmp_path, [roll_call(11, ("upper", "2025-04-10", 47, 4))])
    events, scraper = run_il(dataset, people)
    assert all(e.votes == [] for e in events)
    line = [m for m in scraper.infos if "counts differ" in m and "ours 48-4" in m]
    assert line and "47-4" in line[0] and "2025-04-10" in line[0]
    assert any("count differs 1;" in m for m in scraper.infos)


def test_a_date_that_differs_attaches_nothing_and_prints_both_dates(tmp_path, people):
    dataset = write_dataset(tmp_path, [roll_call(11, ("upper", "2025-04-11", 48, 4))])
    events, scraper = run_il(dataset, people)
    assert all(e.votes == [] for e in events)
    line = [m for m in scraper.infos if "dates differ" in m]
    assert line and "ours 2025-04-10" in line[0] and "2025-04-11" in line[0]
    assert any("date differs 1;" in m for m in scraper.infos)


def test_two_roll_calls_that_fit_one_event_attach_to_neither(tmp_path, people):
    dataset = write_dataset(
        tmp_path,
        [roll_call(11, EVENT1), roll_call(12, EVENT1, desc="Motion in Senate")],
    )
    events, scraper = run_il(dataset, people)
    assert all(e.votes == [] for e in events)
    assert any(
        "ambiguous, event fits several roll calls 1;" in m for m in scraper.infos
    )
    assert any(
        "the event fits 2 LegiScan roll calls (11, 12)" in m for m in scraper.infos
    )


def test_one_roll_call_that_fits_two_events_attaches_to_neither(tmp_path, people):
    # the two concurrence events of SB 2111 share bill, chamber, date and counts
    dataset = write_dataset(tmp_path, [roll_call(21, CONCUR)])
    events, scraper = run_il(dataset, people)
    assert all(e.votes == [] for e in events)
    assert any(
        "ambiguous, roll call fits several events 1;" in m for m in scraper.infos
    )
    assert any(
        "roll call 21" in m and "fits 2 of our events" in m for m in scraper.infos
    )


def test_two_roll_calls_and_two_events_on_one_key_are_ambiguous_both_ways_and_listed(
    tmp_path, people
):
    dataset = write_dataset(tmp_path, [roll_call(21, CONCUR), roll_call(22, CONCUR)])
    events, scraper = run_il(dataset, people)
    assert all(e.votes == [] for e in events)
    summary = [m for m in scraper.infos if "LegiScan names:" in m][0]
    assert (
        "event fits several roll calls 2;" in summary
        and "roll call fits several events 2;" in summary
    )
    assert "matched 0;" in summary


def test_a_legiscan_roll_call_without_an_event_is_reported_and_no_event_is_created(
    tmp_path, people
):
    dataset = write_dataset(
        tmp_path,
        [
            roll_call(11, EVENT1),
            roll_call(31, ("lower", "2025-06-01", 60, 10), desc="Motion in House"),
        ],
    )
    events, scraper = run_il(dataset, people)
    plain, _ = run_il()
    assert (
        len(events) == len(plain) == 4 + 8
    )  # nothing made from LegiScan alone (4 floor, 8 tally-only committee votes, OPEN-1608)
    assert any(
        "roll call 31" in m and "no event of ours, none created" in m
        for m in scraper.infos
    )
    assert any("roll calls without an event 1" in m for m in scraper.infos)


def test_an_event_without_a_roll_call_stays_counts_only_and_is_reported(
    tmp_path, people
):
    dataset = write_dataset(tmp_path, [roll_call(11, EVENT1)])
    events, scraper = run_il(dataset, people)
    house = [e for e in events if e.motion_text.startswith("Third Reading - Short")][0]
    assert house.votes == [] and len(house.sources) == 1
    assert any(
        "lower 2025-10-31 72-32: no LegiScan roll call: stays counts-only" in m
        for m in scraper.infos
    )
    assert any("events without a roll call 3" in m for m in scraper.infos)


def test_a_committee_roll_call_is_ignored_even_on_the_same_key(tmp_path, people):
    committee = roll_call(41, EVENT1, desc="Senate Judiciary Committee")
    events, scraper = run_il(write_dataset(tmp_path, [committee]), people)
    assert all(e.votes == [] for e in events)
    assert any("committee roll calls ignored 1;" in m for m in scraper.infos)
    # and next to a floor roll call on the same key it neither blocks nor doubles the match
    both = write_dataset(tmp_path, [committee, roll_call(11, EVENT1)])
    events, _ = run_il(both, people)
    assert len([e for e in events if e.votes]) == 1


def test_an_unusable_roll_call_attaches_nothing(tmp_path, people):
    rc = roll_call(11, EVENT1)
    rc["votes"] = rc["votes"][
        :-1
    ]  # the list no longer adds up to the roll call's own counts
    events, scraper = run_il(write_dataset(tmp_path, [rc]), people)
    assert all(e.votes == [] for e in events)
    assert any("does not add up" in m for m in scraper.infos)


def test_a_bill_prefix_the_reader_does_not_classify_is_reported_not_matched(tmp_path):
    dataset = legiscan.Dataset(
        write_dataset(tmp_path, [roll_call(11, EVENT1)], bill_number="ZZ0001")
    )
    matcher = legiscan.Matcher(dataset, None, {"HB", "SB"})
    matcher.attach("ZZ 1", [], warn=lambda *a: None)
    assert (
        matcher.report.counts["unknown prefix"] == 1
        and matcher.report.counts["matched"] == 0
    )


def test_roll_calls_of_bills_this_run_did_not_read_are_counted_at_the_end(
    tmp_path, people
):
    other = {
        "bill_id": 2,
        "bill_number": "HB0001",
        "votes": [
            {
                "roll_call_id": 51,
                "date": "2025-02-01",
                "desc": "House Third Reading",
                "yea": 1,
                "nay": 0,
                "url": "u",
            },
            {
                "roll_call_id": 52,
                "date": "2025-02-01",
                "desc": "House Rules Committee",
                "yea": 1,
                "nay": 0,
                "url": "u",
            },
        ],
    }
    dataset = write_dataset(tmp_path, [roll_call(11, EVENT1)], extra_bills=[other])
    _, scraper = run_il(dataset, people)
    assert any(
        "of which bill not read or not in the repository 1)" in m for m in scraper.infos
    )


def test_the_run_report_names_the_dataset_and_its_dates(tmp_path, people):
    _, scraper = run_il(write_dataset(tmp_path, [roll_call(11, EVENT1)]), people)
    head = [m for m in scraper.infos if "LegiScan dataset" in m][0]
    assert (
        "newest roll call 2025-04-10" in head
        and "file dated" in head
        and "1 bill file(s), 1 roll call(s)" in head
    )


# -- section 4: the people crosswalk ----------------------------------------------------------------------------------------------


def lookup(tmp_path, ours, legis, on="2025-03-01"):
    return legiscan.People(
        write_people(tmp_path, current=ours[0], retired=ours[1])
    ).lookup(legis, on)


def test_a_current_member_resolves_by_chamber_district_and_last_name(tmp_path):
    pid, name, why = lookup(
        tmp_path, ([our_person("upper", 7)], []), legiscan_person("upper", 7)
    )
    assert (name, why) == ("Sam Upper7", None) and pid.startswith("ocd-person/")


def test_the_district_decides_between_members_with_the_same_last_name(tmp_path):
    a = our_person("upper", 7, name="Pat Same", family="Same")
    b = dict(
        our_person("upper", 8, name="Lee Same", family="Same"), id="ocd-person/eight"
    )
    legis = legiscan_person("upper", 8, last_name="Same", name="Same")
    assert lookup(tmp_path, ([a, b], []), legis)[:2] == ("ocd-person/eight", "Lee Same")


def test_the_same_district_in_the_other_chamber_is_not_the_seat(tmp_path):
    ours = ([our_person("lower", 7)], [])
    assert lookup(tmp_path, ours, legiscan_person("upper", 7))[2] == "unknown"


def test_a_former_member_resolves_inside_his_role_window_and_the_current_holder_after_it(
    tmp_path,
):
    former = our_person(
        "lower",
        9,
        start="2023-01-11",
        end="2025-06-01",
        name="Fred Former",
        family="Former",
    )
    current = our_person(
        "lower", 9, start="2025-06-02", name="Cora Current", family="Current"
    )
    ours = ([current], [former])  # the former member lives in data/il/retired
    earlier = legiscan_person(
        "lower", 9, last_name="Former", name="Fred Former", people_id=1
    )
    later = legiscan_person(
        "lower", 9, last_name="Current", name="Cora Current", people_id=2
    )
    assert lookup(tmp_path, ours, earlier, "2025-03-01")[1] == "Fred Former"
    assert (
        lookup(tmp_path, ours, earlier, "2025-06-01")[1] == "Fred Former"
    )  # the end date itself is inside the window
    assert (
        lookup(tmp_path, ours, earlier, "2025-06-02")[2] == "unknown"
    )  # the seat has changed hands: not forced onto the new holder
    assert lookup(tmp_path, ours, later, "2025-06-02")[1] == "Cora Current"
    assert lookup(tmp_path, ours, later, "2025-03-01")[2] == "unknown"


def test_a_name_form_that_only_other_names_knows_resolves_and_the_bare_surname_does_not(
    tmp_path,
):
    legis = legiscan_person(
        "lower", 5, last_name="Stava-Murray", name="Anne Stava-Murray"
    )
    without = our_person("lower", 5, name="Anne Stava", family="Stava")
    assert lookup(tmp_path, ([without], []), legis)[2] == "unknown"
    with_form = our_person(
        "lower", 5, name="Anne Stava", family="Stava", other_names=["Anne Stava-Murray"]
    )
    assert lookup(tmp_path, ([with_form], []), legis)[1] == "Anne Stava"


def test_case_accents_hyphens_and_last_first_forms_are_folded(tmp_path):
    ours = our_person(
        "upper",
        3,
        name="Mike Simmons-Gessesse",
        family="Simmons-Gessesse",
        other_names=["Simmons, Mike"],
    )
    for last, full in (
        ("SIMMONS", "Mike Simmons"),
        ("simmons gessesse", "x"),
        ("Simmons-Gessesse", "Mike Simmons-Gessesse"),
    ):
        legis = legiscan_person("upper", 3, last_name=last, name=full)
        assert lookup(tmp_path, ([ours], []), legis)[1] == "Mike Simmons-Gessesse", (
            last,
            full,
        )
    accented = our_person("upper", 4, name="Zoe Nunez", family="Nunez")
    assert (
        lookup(
            tmp_path,
            ([accented], []),
            legiscan_person("upper", 4, last_name="Núñez", name="Zoe Núñez"),
        )[1]
        == "Zoe Nunez"
    )


def test_a_person_nobody_matches_is_unknown_and_two_candidates_are_ambiguous(tmp_path):
    assert (
        lookup(
            tmp_path,
            ([our_person("upper", 7)], []),
            legiscan_person("upper", 7, last_name="Nobody", name="No Body"),
        )[2]
        == "unknown"
    )
    twin_a = our_person("upper", 8, start="2023-01-11", name="Pat Same", family="Same")
    twin_b = dict(
        our_person("upper", 8, start="2024-01-01", name="Pat Same", family="Same"),
        id="ocd-person/other",
    )
    assert (
        lookup(
            tmp_path,
            ([twin_a, twin_b], []),
            legiscan_person("upper", 8, last_name="Same", name="Pat Same"),
        )[2]
        == "ambiguous"
    )


def test_a_voter_who_cannot_be_resolved_stays_a_named_voter_with_legiscans_spelling(
    tmp_path,
):
    members = [
        p for p in all_current() if p["name"] != "Sam Upper3"
    ]  # nobody of ours holds the seat
    people_dir = write_people(tmp_path, current=members)
    events, scraper = run_il(
        write_dataset(tmp_path, [roll_call(11, EVENT1)]), people_dir
    )
    first = [e for e in events if e.start_date == "2025-04-10"][0]
    assert "Sam Upper3" in voters(
        first, "yes"
    )  # kept under LegiScan's own spelling, not dropped, not moved onto another seat
    assert len(voters(first, "yes")) == 48
    assert any("people_id 1003 'Sam Upper3' (unknown)" in m for m in scraper.infos)


def test_two_legiscan_people_that_are_one_of_ours_attach_nothing(tmp_path, people):
    # LegiScan lists the same member under a second people_id (a duplicate record) and both vote on the roll call
    twin = legiscan_person("upper", 1, people_id=5001)
    dataset = write_dataset(tmp_path, [roll_call(11, EVENT1)], extra_people=[twin])
    rc_path = os.path.join(dataset, FOLDER, "vote", "11.json")
    body = json.load(open(rc_path))
    body["roll_call"]["votes"][-1] = {
        "people_id": 5001,
        "vote_text": "Absent",
    }  # replaces the last Absent voter
    json.dump(body, open(rc_path, "w"))
    events, scraper = run_il(dataset, people)
    assert all(e.votes == [] for e in events)
    assert any(
        "two LegiScan people resolve to one person file" in m for m in scraper.infos
    )


def test_a_dataset_without_a_people_checkout_ends_the_run_instead_of_attaching_half_way(
    tmp_path,
):
    with pytest.raises(ValueError, match="people"):
        run_il(write_dataset(tmp_path, [roll_call(11, EVENT1)]), None)


def test_the_people_checkout_needs_both_folders(tmp_path):
    (tmp_path / "data" / "il" / "legislature").mkdir(parents=True)
    with pytest.raises(ValueError, match="retired"):
        legiscan.People(str(tmp_path))


# -- section 7: stateless, the newest dataset wins -------------------------------------------------------------------------------------


def test_a_rerun_on_the_same_dataset_gives_the_same_events(tmp_path, people):
    dataset = write_dataset(tmp_path, [roll_call(11, EVENT1)])
    first, _ = run_il(dataset, people)
    second, _ = run_il(dataset, people)
    assert [(e.motion_text, e.votes, e.sources, e.counts) for e in first] == [
        (e.motion_text, e.votes, e.sources, e.counts) for e in second
    ]


def test_a_newer_dataset_replaces_the_names_and_never_merges_with_the_older_ones(
    tmp_path, people
):
    old = roll_call(11, EVENT1)
    new = roll_call(11, EVENT1)
    # the newer dataset says seat 1 voted Nay and seat 49 voted Yea (the voters swap places)
    for v in new["votes"]:
        if v["people_id"] == person_id("upper", 1):
            v["vote_text"] = "Nay"
        elif v["people_id"] == person_id("upper", 49):
            v["vote_text"] = "Yea"
    a, _ = run_il(write_dataset(tmp_path, [old]), people)
    b, _ = run_il(write_dataset(tmp_path, [new]), people)
    event = lambda es: [e for e in es if e.start_date == "2025-04-10"][0]  # noqa: E731
    assert "Sam Upper1" in voters(event(a), "yes") and "Sam Upper1" not in voters(
        event(b), "yes"
    )
    assert "Sam Upper1" in voters(event(b), "no") and "Sam Upper49" in voters(
        event(b), "yes"
    )
    assert len(event(b).votes) == len(event(a).votes) == 54  # one list, never both


def test_an_event_whose_roll_call_vanished_is_emitted_counts_only_again(
    tmp_path, people
):
    with_names, _ = run_il(write_dataset(tmp_path, [roll_call(11, EVENT1)]), people)
    without, _ = run_il(
        write_dataset(tmp_path, [roll_call(99, ("upper", "2025-04-10", 40, 12))]),
        people,
    )
    first = lambda es: [e for e in es if e.start_date == "2025-04-10"][0]  # noqa: E731
    assert first(with_names).votes and first(without).votes == []


def test_the_events_identity_fields_are_the_same_with_and_without_names(
    tmp_path, people
):
    """Core matches a re-emitted event on session, bill, motion text, start date and organization (OPEN-1419): none may move."""
    with_names, _ = run_il(
        write_dataset(tmp_path, [roll_call(11, EVENT1), roll_call(12, EVENT2)]), people
    )
    plain, _ = run_il()

    def identity(e):
        return (
            e.legislative_session,
            e.bill_identifier,
            e.motion_text,
            e.start_date,
            e.organization,
        )

    assert [identity(e) for e in with_names] == [identity(e) for e in plain]
    assert len([e for e in with_names if e.votes]) == 2


def test_a_zip_and_the_unpacked_folder_give_the_same_result(tmp_path, people):
    rolls = [roll_call(11, EVENT1)]
    from_zip, _ = run_il(write_dataset(tmp_path, rolls, zipped=True), people)
    from_dir, _ = run_il(write_dataset(tmp_path, rolls), people)
    assert [(e.votes, e.sources) for e in from_zip] == [
        (e.votes, e.sources) for e in from_dir
    ]
    assert len([e for e in from_zip if e.votes]) == 1


def test_the_dataset_path_may_come_from_the_environment(tmp_path, people, monkeypatch):
    monkeypatch.setenv(
        "IL_LEGISCAN_DATASET", write_dataset(tmp_path, [roll_call(11, EVENT1)])
    )
    monkeypatch.setenv("IL_PEOPLE_DIR", people)
    events, _ = run_il()
    assert len([e for e in events if e.votes]) == 1


# -- no dataset: exactly as before --------------------------------------------------------------------------------------------------


def strip_ids(x):
    if isinstance(x, dict):
        return {k: strip_ids(v) for k, v in x.items() if k != "_id"}
    if isinstance(x, list):
        return [strip_ids(v) for v in x]
    return x


def test_without_a_dataset_the_output_is_byte_identical_to_the_reader_before_this_change(
    monkeypatch,
):
    """The golden file was written by the reader on origin/main before OPEN-1420 (real HB 1, HR 1 and SB 2111 files)."""
    monkeypatch.delenv("IL_LEGISCAN_DATASET", raising=False)
    monkeypatch.delenv("IL_PEOPLE_DIR", raising=False)

    def boom(*a, **k):
        raise AssertionError("the LegiScan layer must not run without a dataset path")

    monkeypatch.setattr(legiscan, "Dataset", boom)
    monkeypatch.setattr(legiscan, "Matcher", boom)
    net = Net(
        listing(row("10400HB0001.xml"), row("10400SB2111.xml"), row("10400HR0001.xml")),
        REAL,
    )
    objects, scraper = run(net)
    got = json.dumps(
        [
            strip_ids(o.as_dict())
            for o in objects
            if o.as_dict().get("motion_classification") != ["committee-passage"]
        ],  # OPEN-1608: the golden file is the floor output; the tally-only committee events are tested in test_il_committee_votes.py
        indent=1,
        sort_keys=True,
        default=str,
    )
    seen = (
        {}
    )  # the vote events' bill is a fresh random id each run: numbered by first appearance
    got = re.sub(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        lambda m: seen.setdefault(m.group(0), "uuid-%d" % len(seen)),
        got,
    )
    with open(
        os.path.join(HERE, "fixtures", "il_open1420", "golden_counts_only.json")
    ) as f:
        assert got == f.read()
    assert not any("LegiScan" in m for m in scraper.infos + scraper.warnings)
    assert (
        repository_bills.IlRepositoryBillScraper
    )  # the class under test is the real one
