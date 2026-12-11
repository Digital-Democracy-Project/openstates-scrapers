"""OPEN-524: Alabama roll-call votes from ALISON's current GraphQL API.

Every response under tests/fixtures/al_2026rs/ is a real ALISON reply saved on 2026-11-10
(HB2 of the 2026 Regular Session, the "Gulf of America Act"): the bill list (trimmed to the
HB2 row), its billModal (actions, budget isolation resolutions) and the six rollCallVotes
replies for its six roll calls; and HB1's billModal and four roll calls (one with abstains);
and (OPEN-528) the billModals of SR 99 and SB 57 and House roll call 1333.
No test makes a live call.
"""
import json
import os
import sys
from collections import Counter
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from al import Alabama  # noqa: E402
from al import bills as al_bills  # noqa: E402
from al.bills import ALBillScraper  # noqa: E402
from openstates.scrape import Bill, VoteEvent  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "al_2026rs")


def load(name):
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return f.read()


# OPEN-1545: words the site's schema no longer has (the 12-10 run's own errors), and words the
# scraper's queries must now carry (copied from the site's front-end queries)
GONE_FROM_SCHEMA = (
    "googleId",
    "category:",
    "sessionYear",
    "instrumentHistories",
    "birs(",
)


def assert_new_list_query(query):
    for gone in GONE_FROM_SCHEMA + ("search:",):
        assert gone not in query, gone
    for kept in (
        "instruments( where: [{instrumentType: {eq: $instrumentType}}, $where]",
        "sponsor { lastNameFirstInitial }",
        "introducedFileUrl",
        "engrossedFileUrl",
        "enrolledFileUrl",
    ):
        assert kept in query, kept


def assert_new_detail_query(query):
    for gone in GONE_FROM_SCHEMA + ("fiscalNotes( where", "data {"):
        assert gone not in query, gone
    for kept in (
        "history { calendarDate body matter amdSub amdSubFileUrl committee",
        "voteSummary { yeas nays }",
        "birs { birNbr",
        "fiscalNotes { description fileUrl }",
    ):
        assert kept in query, kept


def make_scraper():
    scraper = ALBillScraper(Alabama(), "/tmp/")
    scraper.vote_keys = set()
    scraper.bill_ids = set()
    scraper.count = 0
    scraper.session_identifier = "2026rs"
    scraper.session_type = (
        "2026 Regular Session"  # set by scrape() from get_scraper_ids
    )
    scraper.posted = []

    def fake_post(url, headers=None, json=None, **kwargs):
        assert url == "https://alaleg.gov/graphql"
        v = json["variables"]
        query = " ".join(json["query"].split())
        if "rollCallNbr" in v:
            # OPEN-1545: the query the ALISON site's roll-call window sends (instrumentHistoryVote),
            # with the fields read here
            assert "instrumentHistory( where: {" in query
            for field in ("yeas", "nays", "abstains", "passes", "fullName", "vote"):
                assert f" {field} " in query
            assert "memberName" not in query and "{ rollCallVotes(" not in query
            scraper.posted.append((v["body"], v["rollCallNbr"]))
            name = f"rc_{v['sessionAbbreviation']}_{v['body']}_{v['rollCallNbr']}.json"
        elif "limit" in v:
            assert_new_list_query(query)
            # the site's own list request: the session by name in $where, no abbreviation filter
            assert v["where"] == {"sessionName": {"in": ["2026 Regular Session"]}}
            assert v["instrumentType"] == "B"
            assert "sessionAbbreviation" not in v
            assert "sessionAbbreviation: {eq" not in query
            name = "list_page0_B_HB2_only.json" if v["offset"] == 0 else None
            if name is None:
                return mock.Mock(
                    content=b'{"data": {"instruments": {"count": 0, "data": []}}}'
                )
        else:
            assert_new_detail_query(query)
            name = f"modal_{v['instrumentNbr']}.json"
        return mock.Mock(content=load(name))

    scraper.post = fake_post
    return scraper


def make_bill(identifier="HB2"):
    return Bill(identifier, "2026rs", "A title", chamber="lower", classification="bill")


def histories(identifier):
    # the rows as scrape_rest hands them on: a row no longer names its session, scrape_rest adds it
    rows = json.loads(load(f"modal_{identifier}.json"))["data"]["instrument"]["history"]
    for row in rows:
        row["sessionAbbreviation"] = "2026RS"
    return rows


def hb2_histories():
    return histories("HB2")


def by_roll_call(votes):
    return {v.dedupe_key.split("#")[2]: v for v in votes}


def chamber(vote):
    # VoteEvent keeps the chamber as a pseudo-id of its organization
    return json.loads(vote.organization[1:])["classification"]


def counts(vote):
    return {c["option"]: c["value"] for c in vote.counts}


def test_roll_call_matches_alison():
    scraper = make_scraper()
    votes = list(scraper.scrape_votes(make_bill(), hb2_histories()))
    assert len(votes) == 6
    vote = by_roll_call(votes)["1009"]
    # ALISON: Senate roll call 1009 on HB2, 2026-03-31, 26 yeas, 5 nays, 4 passes
    assert vote.motion_text == (
        "Motion to Read a Third Time and Pass - Adopted Roll Call 1009"
    )
    assert vote.start_date == "2026-03-31"
    assert chamber(vote) == "upper"
    assert vote.result == "pass"
    assert vote.dedupe_key == "2026RS#Senate#1009#HB2"
    assert counts(vote) == {"yes": 26, "no": 5, "abstain": 0, "not voting": 4}
    # the counts equal the member rows, and "P" (pass) is not voting
    assert Counter(r["option"] for r in vote.votes) == Counter(
        {"yes": 26, "no": 5, "not voting": 4}
    )
    assert {"option": "not voting", "voter_name": "Sam Givhan"} in [
        {"option": r["option"], "voter_name": r["voter_name"]} for r in vote.votes
    ]


@pytest.mark.parametrize(
    "bill_id,roll_call,expected",
    [
        # as ALISON shows them: yeas, nays, abstains, passes
        ("HB2", "1009", {"yes": 26, "no": 5, "abstain": 0, "not voting": 4}),
        ("HB2", "1008", {"yes": 26, "no": 6, "abstain": 0, "not voting": 3}),
        ("HB2", "956", {"yes": 26, "no": 7, "abstain": 0, "not voting": 2}),
        ("HB1", "226", {"yes": 58, "no": 0, "abstain": 2, "not voting": 44}),
        ("HB1", "223", {"yes": 102, "no": 0, "abstain": 2, "not voting": 0}),
    ],
)
def test_named_roll_calls_counts_equal_member_rows(bill_id, roll_call, expected):
    scraper = make_scraper()
    votes = scraper.scrape_votes(make_bill(bill_id), histories(bill_id))
    vote = by_roll_call(votes)[roll_call]
    assert counts(vote) == expected
    rows = Counter(r["option"] for r in vote.votes)
    assert {k: rows.get(k, 0) for k in expected} == expected
    assert sum(rows.values()) == sum(expected.values())


def test_empty_roll_call_reply_does_not_block_a_later_duplicate():
    scraper = make_scraper()
    row = [r for r in hb2_histories() if r["rollCallNbr"] == 1009][0]
    good = scraper.post
    replies = iter([mock.Mock(content=b'{"data": {"instrumentHistory": null}}')])

    def first_empty(url, headers=None, json=None, **kwargs):
        reply = next(replies, None)
        return reply or good(url, headers=headers, json=json, **kwargs)

    scraper.post = first_empty
    with mock.patch.object(scraper, "warning"):
        votes = list(scraper.scrape_votes(make_bill(), [row, dict(row)]))
    assert len(votes) == 1


def test_counts_agree_with_bill_page_totals():
    # the yeas/nays printed beside each action on the bill page come from a different query
    # (billModal histories) than the roll call (rollCallVotes); they must agree
    scraper = make_scraper()
    votes = by_roll_call(scraper.scrape_votes(make_bill(), hb2_histories()))
    for row in hb2_histories():
        if row["rollCallNbr"]:
            c = counts(votes[str(row["rollCallNbr"])])
            summary = row["voteSummary"]
            assert (c["yes"], c["no"]) == (summary["yeas"], summary["nays"])
            assert (
                chamber(votes[str(row["rollCallNbr"])])
                == {
                    "House": "lower",
                    "Senate": "upper",
                }[row["body"]]
            )


def test_counts_are_alisons_totals_when_member_list_is_short():
    # House roll call 536 totals 74 yeas, but ALISON lists only 73 "Y" members
    scraper = make_scraper()
    with mock.patch.object(scraper, "warning") as warning:
        vote = by_roll_call(scraper.scrape_votes(make_bill(), hb2_histories()))["536"]
    assert counts(vote) == {"yes": 74, "no": 30, "abstain": 0, "not voting": 1}
    assert Counter(r["option"] for r in vote.votes)["yes"] == 73
    assert any("roll call 536" in str(c) for c in warning.call_args_list)


def test_voice_vote_yields_nothing_and_fetches_nothing():
    scraper = make_scraper()
    voice = [r for r in hb2_histories() if r["voteType"] == "V"]
    assert voice and voice[0]["matter"] == "Carried Over to the Call of the Chair"
    assert list(scraper.scrape_votes(make_bill(), voice)) == []
    assert scraper.posted == []


def test_duplicate_roll_call_yields_one_event():
    scraper = make_scraper()
    histories = hb2_histories()
    row = [r for r in histories if r["rollCallNbr"] == 1009][0]
    votes = list(scraper.scrape_votes(make_bill(), [row, dict(row)]))
    assert len(votes) == 1
    assert scraper.posted == [("Senate", 1009)]
    # and a second pass over the same bill (the scraper saw it twice) adds nothing
    assert list(scraper.scrape_votes(make_bill(), histories)) != []
    assert list(scraper.scrape_votes(make_bill(), histories)) == []
    assert len(scraper.posted) == 6


def test_budget_isolation_resolutions_add_no_second_vote():
    # HB2's BIRs reuse roll calls 534 and 956 of the history rows; only six roll calls exist
    scraper = make_scraper()
    birs = json.loads(load("modal_HB2.json"))["data"]["instrument"]["birs"]
    assert {b["voteTitle"] for b in birs} == {"R 534", "R 956"}
    keys = [v.dedupe_key for v in scraper.scrape_votes(make_bill(), hb2_histories())]
    assert sorted(keys) == sorted(
        f"2026RS#{b}#{n}#HB2"
        for b, n in [
            ("Senate", 1009),
            ("Senate", 1008),
            ("Senate", 956),
            ("House", 536),
            ("House", 535),
            ("House", 534),
        ]
    )


def test_bill_scrape_yields_votes_before_their_bill():
    scraper = make_scraper()
    # fake_post serves the saved list page, then (the end of paging) an empty page
    out = list(scraper.scrape_bill_type("2026rs", "B", 0, 50))
    kinds = [type(o) for o in out]
    assert kinds == [VoteEvent] * 6 + [Bill]
    assert all(v.bill == out[-1]._id for v in out[:-1])


# ---------------------------------------------------------------------------
# OPEN-527: motion classification (gate E). The rules are the al block of
# config/motion_classification.yaml; the scraper labels amendment adoptions itself.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bill_id,roll_call,expected",
    [
        ("HB2", "534", []),  # Third Reading in House of Origin: the BIR roll call
        ("HB2", "535", ["amendment"]),  # Motion to Adopt the committee substitute
        ("HB2", "536", ["passage"]),  # Read a Third Time and Pass as Amended
        ("HB2", "956", []),  # Third Reading in Second House: the BIR roll call
        ("HB2", "1008", []),  # Petition To Close Debate
        ("HB2", "1009", ["passage"]),  # Read a Third Time and Pass
        ("HB1", "223", []),
        ("HB1", "224", ["amendment"]),  # Motion to Adopt Tillman's 1st amendment
        ("HB1", "225", ["passage"]),
        ("HB1", "226", []),  # Motion to Add Cosponsor
    ],
)
def test_scraped_votes_are_classified(bill_id, roll_call, expected):
    scraper = make_scraper()
    votes = scraper.scrape_votes(make_bill(bill_id), histories(bill_id))
    assert by_roll_call(votes)[roll_call].motion_classification == expected


def saved_rows():
    # the roll-call history rows of four more bills, saved from ALISON's billModal on 2026-11-10
    return json.loads(load("rollcall_rows_SB57_HB95_SR96_HJR4.json"))


@pytest.mark.parametrize(
    "bill_id,roll_call,matter_start,expected",
    [
        # SB 57: amendments in both houses, a conference, both conference reports
        ("SB57", 694, "Orr motion to Adopt", ["amendment"]),
        ("SB57", 696, "Orr motion to Adopt", ["amendment"]),
        ("SB57", 697, "Motion to Read a Third Time and Pass as Amended", ["passage"]),
        ("SB57", 693, "Third Reading in House of Origin", []),
        ("SB57", 1282, "Motion to Adopt", ["amendment"]),  # an engrossed substitute
        ("SB57", 1285, "Motion to Read a Third Time and Pass as Amended", ["passage"]),
        ("SB57", 1262, "Gudger motion to Non-Concur", []),
        ("SB57", 1333, "In Conference Committee", []),
        ("SB57", 1333, "Lovvorn motion to Accede", []),
        ("SB57", 1310, "Gudger motion to Concur In and Adopt Conference", ["passage"]),
        ("SB57", 1355, "Ingram motion to Concur In and Adopt Conference", ["passage"]),
        # HB 95: a lost amendment is still an amendment vote; the governor's amendment
        ("HB95", 3, "Motion to Adopt - Lost", ["amendment"]),
        ("HB95", 999, "Petition To Close Debate", []),
        (
            "HB95",
            1229,
            "Gudger Motion to Concur In and Adopt Executive",
            [],
        ),  # BROKER-592: an amendment vote
        # SR 96: a resolution's adoption has no amdSub, so it is passage
        ("SR96", 950, "Waggoner motion to Adopt", ["passage"]),
        ("HJR4", 147, "Gudger Concur In and Adopt", []),  # BROKER-592: a concurrence
        ("HJR4", 159, "Reynolds Concur-In and Adopt Executive", []),
    ],
)
def test_vote_classification_on_real_rows(bill_id, roll_call, matter_start, expected):
    rows = [
        r
        for r in saved_rows()[bill_id]
        if r["rollCallNbr"] == roll_call and r["matter"].startswith(matter_start)
    ]
    assert len(rows) == 1
    assert al_bills.vote_classification(rows[0]) == expected


# BROKER-592 (Ramon, 2026-12-11): a concurrence in the other chamber's amendment or in the Governor's
# executive amendment is a vote on amendments and is not passage; a conference report adoption is. The
# motion texts are the 2026rs ones stored on the replica (HB 236, HB 475, SB 138, HJR 343, HB 95, SB 228,
# SB 341 both chambers, SB 57, SB 199, plus a third reading and a resolution adoption).
@pytest.mark.parametrize(
    "motion,expected",
    [
        (
            "Garrett Motion to Concur In and Adopt Senate Amendment - Adopted Roll Call 1247",
            [],
        ),  # HB 236 House
        ("Smith motion to Concur in and Adopt Senate Amendment to HB475", []),
        (
            "Gudger Motion to Concur In and Adopt House Amendment - Adopted Roll Call 1260",
            [],
        ),  # SB 138 Senate
        (
            "Waggoner Concur In and Adopt - Adopted Roll Call 1299",
            [],
        ),  # HJR 343 Senate (a resolution)
        (
            "Lovvorn Motion to Concur In and Adopt Executive Amendment",
            [],
        ),  # HB 95 House
        (
            "Gudger Concur In and Adopt Executive Amendment - Adopted Roll Call 1230",
            [],
        ),  # SB 228 Senate
        ("Reynolds Concur-In and Adopt Executive Amendment Roll Call 159", []),
        (
            "Carnley motion to Concur In and Adopt Conference Committee Report - Adopted Roll Call 1296",
            ["passage"],  # SB 341 Senate
        ),
        (
            "Kirkland motion to Concur In and Adopt in Conference Committee - Adopted Roll Call 1341",
            ["passage"],  # SB 341 House
        ),
        ("Ingram motion to Concur In and Adopt Conference", ["passage"]),  # SB 57
        (
            "Motion to Read a Third Time and Pass as Amended - Adopted Roll Call 536",
            ["passage"],
        ),
        (
            "Waggoner motion to Adopt - Adopted Roll Call 950",
            ["passage"],
        ),  # SR 96: a resolution adoption
        ("Gudger motion to Non-Concur and Appoint Conference Committee", []),
    ],
)
def test_concurrence_is_not_passage_but_a_conference_report_is(motion, expected):
    assert al_bills.vote_classification({"matter": motion}) == expected


def test_amendment_label_needs_the_amdsub():
    # the same "Motion to Adopt" text is an amendment with an amdSub and passage without one
    row = [r for r in saved_rows()["HB95"] if r["rollCallNbr"] == 2][0]
    assert row["amdSub"] and row["matter"].startswith("Motion to Adopt")
    assert al_bills.vote_classification(row) == ["amendment"]
    assert al_bills.vote_classification(dict(row, amdSub=None)) == ["passage"]
    # an amdSub on a row that is not an adoption motion does not make it an amendment vote
    tabled = dict(row, matter="Kiel motion to Table - Adopted Roll Call 559")
    assert al_bills.vote_classification(tabled) == []


# ---------------------------------------------------------------------------
# OPEN-528: actions oldest first. ALISON lists a bill's history rows newest first; the
# billModal replies of SR 99, SB 57 and House roll call 1333 were saved on 2026-11-10.
# ---------------------------------------------------------------------------


def scrape_modal(bill_id, chamber="lower", classification="bill"):
    scraper = make_scraper()
    bill = Bill(
        bill_id, "2026rs", "A title", chamber=chamber, classification=classification
    )
    bill_row = {"instrumentNbr": bill_id, "sessionAbbreviation": "2026RS"}
    bill_row.update(prefiledDate=None, body="House")
    return scraper, bill, scraper.scrape_rest(bill, bill_row)


def test_sr99_latest_action_is_the_adoption():
    # ALISON: "Waggoner motion to Adopt" first, then "Introduced", both on 2026-03-31
    raw = [r["matter"] for r in histories("SR99")]
    assert raw == ["Waggoner motion to Adopt - Adopted Roll Call 976", "Introduced"]
    _, bill, _ = scrape_modal("SR99", "upper", "resolution")
    assert [a["description"] for a in bill.actions] == [
        "Introduced",
        "Waggoner motion to Adopt - Adopted Roll Call 976",
    ]


@pytest.mark.parametrize(
    "bill_id,first,last",
    [
        (
            "HB1",
            "Read for the first time and referred to the House Committee",
            "Pending Committee Action in Second House",
        ),
        (
            "HB2",
            "Read for the first time and referred to the House Committee",
            "Enacted",
        ),
        (
            "SB57",
            "Read for the first time and referred to the Senate Committee",
            "Enacted",
        ),
    ],
)
def test_actions_come_out_oldest_first(bill_id, first, last):
    _, bill, _ = scrape_modal(bill_id)
    actions = bill.actions
    assert actions[0]["description"].startswith(first)
    assert actions[-1]["description"].startswith(last)
    dates = [a["date"] for a in actions]
    assert dates == sorted(dates)


def test_hb1_last_day_ends_on_its_last_action():
    # HB1's last day (2026-03-11): ALISON lists "Pending Committee Action" above the referral
    _, bill, _ = scrape_modal("HB1")
    assert [a["description"][:30] for a in bill.actions[-2:]] == [
        "Read for the first time and re",
        "Pending Committee Action in Se",
    ]


@pytest.mark.parametrize("bill_id", ["HB1", "HB2"])
def test_votes_unchanged_by_the_new_order(bill_id):
    def summary(votes):
        return {
            v.dedupe_key: (v.motion_text, counts(v), v.motion_classification, v.result)
            for v in votes
        }

    newest_first = summary(
        make_scraper().scrape_votes(make_bill(bill_id), histories(bill_id))
    )
    scraper, bill, oldest_first = scrape_modal(bill_id)
    assert summary(scraper.scrape_votes(bill, oldest_first)) == newest_first
    assert len(newest_first) == {"HB1": 4, "HB2": 6}[bill_id]


def test_shared_roll_call_takes_the_motion_row():
    # SB 57: House roll call 1333 is on two history rows, "In Conference Committee" and
    # "Lovvorn motion to Accede"; read oldest first, the motion row comes first and wins
    scraper, bill, rows = scrape_modal("SB57", "upper")
    shared = [r for r in rows if r["rollCallNbr"] == 1333]
    assert [r["matter"][:24] for r in shared] == [
        "Lovvorn motion to Accede",
        "In Conference Committee",
    ]
    votes = list(scraper.scrape_votes(bill, shared))
    assert len(votes) == 1 and scraper.posted == [("House", 1333)]
    assert votes[0].motion_text.startswith(
        "Lovvorn motion to Accede - Adopted Roll Call 1333"
    )
    assert votes[0].motion_classification == []
    assert counts(votes[0]) == {"yes": 102, "no": 1, "abstain": 0, "not voting": 2}


# ---------------------------------------------------------------------------
# OPEN-563: the result is ALISON's own outcome text ("Adopted" / "Lost"); the count is only
# the fallback for a row that names no outcome, and there more yeas than nays passes
# (abstentions do not count against the motion; Ramon, 2026-11-15). Each line and its
# yeas, nays, abstains is a real Alabama 2026RS roll call stored on the Mac replica
# (2026-11-15), except the two written fallback rows marked below.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bill_id,matter,yeas,nays,abstains,expected",
    [
        # most House members abstain on a local bill: stored "fail" before OPEN-563
        (
            "HB365",
            "Motion to Read a Third Time and Pass - Adopted Roll Call 369",
            13,
            0,
            89,
            "pass",
        ),
        (
            "HB408",
            "Motion to Read a Third Time and Pass - Adopted Roll Call 421",
            16,
            0,
            85,
            "pass",
        ),
        ("HB485", "LocalCertificationResolutionAdopted", 45, 0, 55, "pass"),
        ("HB496", "Motion to Adopt - Adopted Roll Call 902", 50, 0, 55, "pass"),
        # "Lost" with more yeas than nays and abstains: stored "pass" before OPEN-563
        (
            "HB460",
            "Motion to Read a Third Time and Pass - Lost Roll Call 520",
            55,
            0,
            49,
            "fail",
        ),
        (
            "SB303",
            "Motion to Read a Third Time and Pass - Lost Roll Call 1225",
            43,
            44,
            11,
            "fail",
        ),
        ("HB583", "BIR Lost in House of Origin", 47, 37, 18, "fail"),
        ("SB361", "Ensler motion to Table - Lost Roll Call 1277", 46, 53, 0, "fail"),
        (
            "HB360",
            "Lee motion to Previous Question adopted - Adopted Roll Call 524",
            72,
            29,
            0,
            "pass",
        ),
        # no outcome word: yeas > nays decides, abstains do not count against the motion
        ("HB2", "Third Reading in House of Origin", 74, 30, 0, "pass"),
        # budget isolation third readings: stored "fail" before the yeas > nays fallback
        ("HB193", "Third Reading in House of Origin", 50, 0, 50, "pass"),
        ("HB367", "Third Reading in House of Origin", 43, 0, 57, "pass"),
        ("SB339", "Third Reading in Second House", 47, 0, 55, "pass"),
        # written here, not stored rows (no stored no-outcome row has yeas <= nays): a tie
        # and a defeat by nays still fail
        ("written", "Third Reading in House of Origin", 40, 40, 20, "fail"),
        ("written", "Third Reading in House of Origin", 30, 50, 20, "fail"),
    ],
)
def test_vote_result_from_alison_outcome_text(
    bill_id, matter, yeas, nays, abstains, expected
):
    assert al_bills.vote_result(matter, yeas, nays) == expected


def member_row(name, vote):
    return {"vote": vote, "member": {"fullName": name, "lastNameFirstInitial": name}}


def test_scraped_vote_takes_the_adopted_text_over_the_count():
    # HB 365, House roll call 369: 13 yeas, 0 nays, 89 abstains, 3 passes (replica counts);
    # the member list below is written here to those totals
    scraper = make_scraper()
    row = dict(
        [r for r in hb2_histories() if r["rollCallNbr"] == 536][0],
        matter="Motion to Read a Third Time and Pass - Adopted Roll Call 369",
        rollCallNbr=369,
    )
    members = (
        [member_row(f"Y{i}", "Y") for i in range(13)]
        + [member_row(f"A{i}", "A") for i in range(89)]
        + [member_row(f"P{i}", "P") for i in range(3)]
    )
    reply = {"yeas": 13, "nays": 0, "abstains": 89, "passes": 3, "votes": members}
    scraper.post = lambda *a, **k: mock.Mock(
        content=json.dumps(
            {"data": {"instrumentHistory": {"voteSummary": reply}}}
        ).encode()
    )
    (vote,) = scraper.scrape_votes(make_bill("HB365"), [row])
    assert vote.result == "pass"
    assert counts(vote) == {"yes": 13, "no": 0, "abstain": 89, "not voting": 3}


# ---------------------------------------------------------------------------
# OPEN-644 (PLAN-companion-lineage §5.3): Alabama's own companion field keeps the legislature's word as its
# label. ALISON lists these links on its "Companion Bills" page, and its action lines call each one "a Companion
# Bill" (2026RS HB 243: "Wilcox Motion to Substitute SB169 for HB243 a Companion Bill - Adopted Voice Vote").
# The list reply is HB2's real one (above), with its companionInstrumentNbr set as ALISON sets it for HB 243
# ("SB169"; HB2 itself has none).
# ---------------------------------------------------------------------------


def scrape_list_row(companion):
    scraper = make_scraper()
    page = json.loads(load("list_page0_B_HB2_only.json"))
    page["data"]["instruments"]["data"][0]["companionInstrumentNbr"] = companion
    body = json.dumps(page).encode()
    empty = b'{"data": {"instruments": {"count": 0, "data": []}}}'
    served = scraper.post

    def post(url, headers=None, json=None, **kw):
        if "limit" not in json["variables"]:
            return served(url, headers=headers, json=json, **kw)
        return mock.Mock(content=body if json["variables"]["offset"] == 0 else empty)

    scraper.post = post
    out = list(scraper.scrape_bill_type("2026rs", "B", 0, 50))
    return out[-1]


def test_companion_keeps_the_legislatures_word():
    bill = scrape_list_row("SB169")
    assert bill.related_bills == [
        {
            "identifier": "SB 169",
            "legislative_session": "2026rs",
            "relation_type": "companion",
            "ddp_relation_label": "Companion Bill",
        }
    ]


def test_no_companion_no_link():
    assert scrape_list_row(None).related_bills == []
