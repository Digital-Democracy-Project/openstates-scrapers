"""Tests for classify_motion() and config/motion_classification.yaml integrity."""
import logging
import re
import sys
import os

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))
from classify_motion import needs_two_thirds, yes_is_against, classify_motion, KNOWN_JURISDICTIONS, _config, _PREPROCESSORS


# ---------------------------------------------------------------------------
# YAML config integrity
# ---------------------------------------------------------------------------

def test_yaml_loads_without_error():
    assert "jurisdictions" in _config


def test_all_expected_jurisdiction_keys_present():
    expected = {"us", "az", "ut", "fl", "mi", "ma", "wa", "va", "pa", "ne", "la", "al", "nc", "nv", "ga", "or", "wy", "nd", "id", "ri", "ok", "ky", "mo", "ms", "hi", "ia", "mt", "me", "md", "sd", "ks", "co", "ak", "ny", "dc", "oh", "sc", "nj", "ca", "vt", "wv", "tx", "de", "tn", "mn", "nh", "wi", "in", "il", "ct", "ar"}
    assert expected == KNOWN_JURISDICTIONS


def test_all_preprocess_values_are_known():
    for jur, cfg in _config["jurisdictions"].items():
        preprocess = cfg.get("preprocess")
        if preprocess:
            assert preprocess in _PREPROCESSORS, (
                f"{jur}: unknown preprocessor {preprocess!r}"
            )


def test_all_patterns_are_valid_regex():
    for jur, cfg in _config["jurisdictions"].items():
        for key in ("not_passage", "passage", "committee_passage", "two_thirds", "lost_motion"):
            for pattern in cfg.get(key, []):
                try:
                    re.compile(pattern)
                except re.error as e:
                    raise AssertionError(
                        f"{jur}.{key}: invalid regex {pattern!r}: {e}"
                    )
        for pattern in cfg.get("bill_action", {}).get("committee_passage", []):
            re.compile(pattern)


# ---------------------------------------------------------------------------
# Loader behaviour
# ---------------------------------------------------------------------------

def test_unknown_jurisdiction_returns_empty_and_warns(caplog):
    with caplog.at_level(logging.WARNING):
        result = classify_motion("xx", "some motion text")
    assert result == []
    assert "unknown jurisdiction" in caplog.text


def test_unknown_preprocessor_raises():
    _config["jurisdictions"]["_test"] = {"preprocess": "nonexistent"}
    try:
        with pytest.raises(ValueError, match="unknown preprocessor"):
            classify_motion("_test", "text")
    finally:
        del _config["jurisdictions"]["_test"]


def test_preprocessor_strips_sequence_number():
    assert classify_motion("wa", "3rd Reading & Final Passage (#7)") == ["passage"]
    assert classify_motion("wa", "Final Passage (#3)") == ["passage"]
    assert classify_motion("wa", "Final Passage as Amended (#3)") == ["passage"]


def test_va_bill_action_drives_committee_passage():
    assert classify_motion("va", "some motion", bill_action="Reported from Finance") == ["committee-passage"]
    assert classify_motion("va", "some motion", bill_action="Subcommittee recommends reporting") == ["committee-passage"]
    assert classify_motion("va", "some motion", bill_action=None) == []


def test_fl_default_catches_unknown_floor_text():
    assert classify_motion("fl", "Third Reading En Bloc") == ["passage"]
    assert classify_motion("fl", "Second Reading") == []


# ---------------------------------------------------------------------------
# Per-jurisdiction true positives
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("On Passage", ["passage"]),
    ("On motion to suspend the rules and pass HR 1", ["passage"]),
    ("Passed Senate by Unanimous Consent", ["passage"]),
    ("On the Cloture Motion (S.1234)", ["passage"]),
    ("Passage, Senate Amendment", ["passage"]),
])
def test_us_passage(text, expected):
    assert classify_motion("us", text) == expected


@pytest.mark.parametrize("text", [
    "On Cloture on the Motion to Proceed (S.1234)",
    "Measure laid before Senate",
    "Resolving differences",
    "Postponed Proceedings",
    "Ordered to be reported",
])
def test_us_not_passage(text):
    assert classify_motion("us", text) == []


@pytest.mark.parametrize("text,expected", [
    ("Passed", ["passage"]),
    ("failed to pass", ["passage"]),
    ("do pass", ["committee-passage"]),
    ("do pass amended", ["committee-passage"]),
])
def test_az_classification(text, expected):
    assert classify_motion("az", text) == expected


@pytest.mark.parametrize("text", [
    "Retained on the Calendar",
    "Tabled",
])
def test_az_not_passage(text):
    assert classify_motion("az", text) == []


@pytest.mark.parametrize("text,expected", [
    ("House/ passed 3rd reading", ["passage"]),
    ("Senate/ passed 3rd reading", ["passage"]),
    ("House/ passed on 3rd reading", ["passage"]),
    ("Senate/ passed on 3rd reading", ["passage"]),
    # The shapes below were once blocked by not_passage and are passage since 807fa5785 (2026-07-03):
    # a chamber's concurrence, a conference report's final passage, a combined 2nd-and-3rd-reading
    # passage under suspension of the rules, and a failed passage vote. Each shape is in the replica.
    ("Senate/ passed 2nd & 3rd readings/ suspension", ["passage"]),
    ("House/ concurs with Senate amendment", ["passage"]),
    ("Senate/ concurs with House amendment", ["passage"]),
    ("House Conference Committee - Final Passage", ["passage"]),
    ("Senate Conference Committee - Final Passage", ["passage"]),
    # "passage" says what the vote was about (a vote on passage), not how it came out: a failed
    # passage vote is still the bill's up-or-down vote and the broker scores it. Do not "fix"
    # these to []; the result field carries pass/fail.
    ("House/ failed", ["passage"]),
    ("Senate/ failed", ["passage"]),
    # OPEN-875 (Ramon, 2026-11-24): a 2nd-reading roll call is a full up-or-down vote and is passage here;
    # ut/bills.py clears it when a later passage roll call of the same chamber follows.
    ("House/ passed 2nd reading", ["passage"]),
    ("Senate/ passed 2nd reading", ["passage"]),
])
def test_ut_passage(text, expected):
    assert classify_motion("ut", text) == expected


@pytest.mark.parametrize("text", [
    "House/ second reading",
    "Senate/ 2nd reading",  # the reading itself, not a roll call that passed it
    "House/ substitute adoption failed",  # ends in "failed" but is not the bare "House/ failed"
    "House/ floor amendment",
    # Bare "Final Passage" is not a Utah text (0 of 1,917 stored votes; the real one is
    # "... Conference Committee - Final Passage" above), and the rule that matched it was removed in 807fa5785.
    "Final Passage",
])
def test_ut_not_passage(text):
    assert classify_motion("ut", text) == []


@pytest.mark.parametrize("text,expected", [
    ("Third Reading", ["passage"]),
    ("Passage on Third Reading", ["passage"]),
    ("Third Reading En Bloc", ["passage"]),
    # OPEN-945 (BROKER-630): a resolution's adoption and the Senate's conference-report vote are passage
    ("Adoption, Second Reading", ["passage"]),
    ("Adoption, Third Reading", ["passage"]),
    ("Amendment, Conference Committee Report", ["passage"]),
    ("Conference Committee Report, Passage", ["passage"]),
])
def test_fl_passage(text, expected):
    assert classify_motion("fl", text) == expected


@pytest.mark.parametrize("text", [
    "Second Reading Amendment",
    "2nd Reading",
    "Placed on Calendar",
    "Amendment No. 1",
    # OPEN-945: an AMENDMENT's adoption has its id in front and is not passage
    "A - 160583, Adoption, Second Reading",
    "AA - 389103, Adoption, Second Reading",
    # OPEN-945: adding a co-introducer or cosponsor is not a vote on the bill
    "Motion to Co-Introduce",
    "Motion to co-introduce",
    "Motion to Co-Introduce, Third Reading",
    "Motion to Co-Introduce, Second Reading",
    "Cosponsorship, Third Reading",
    # OPEN-945: a line-item veto vote is not a whole-bill veto override
    "Veto Message, Line Item 2802",
    "Specific appropriation 1732A of HB 5001 (2024), Motion to Override",
    "HB 5001 (2024) \u2013 Line Item 2803, Page 412, Motion to Override",
    # an amendment that is not the conference report stays unlabelled
    "Amendment, Conference Committee Report No. 2",
])
def test_fl_not_passage(text):
    assert classify_motion("fl", text) == []


@pytest.mark.parametrize("text,expected", [
    ("PASSED ROLL CALL # 120 YEAS 107 NAYS 0", ["passage"]),
    ("The bill passed", ["passage"]),
    ("PASSAGE ROLL CALL # 88 YEAS 62 NAYS 40", ["passage"]),
    ("Passed as Amended ROLL CALL # 5 YEAS 57 NAYS 50", ["passage"]),
    # A chamber's concurrence and a conference report's adoption are passage since 807fa5785
    # (2026-07-03): real, tallied votes the old "concur"/"conference report" blocks hid.
    ("HOUSE AMENDMENT(S) CONCURRED IN ROLL CALL # 116 YEAS 100 NAYS 3", ["passage"]),
    ("Senate amendment(s) concurred in Roll Call #248 Yeas 102 Nays 7 Excused 0 Not Voting 1", ["passage"]),
    ("Conference Report adopted ROLL CALL # 5", ["passage"]),
    ("SENATE ADOPTED CONFERENCE REPORT WITH IMMEDIATE EFFECT ROLL CALL # 3", ["passage"]),
])
def test_mi_passage(text, expected):
    assert classify_motion("mi", text) == expected


# The other side of the boundary: Michigan roll calls that are not the bill's passage vote.
@pytest.mark.parametrize("text", [
    "Amendment adopted ROLL CALL # 12 YEAS 60 NAYS 40",
    "Substitute (S-1) adopted ROLL CALL # 9",
    "Motion to reconsider ROLL CALL # 4",
    "Referred to Committee on Appropriations ROLL CALL # 2",
])
def test_mi_not_passage(text):
    assert classify_motion("mi", text) == []


@pytest.mark.parametrize("text,expected", [
    ("Passed to be engrossed", ["passage"]),
    ("Enacted", ["passage"]),
    ("Adopted", ["passage"]),
    ("Committee of conference report accepted", ["passage"]),
])
def test_ma_passage(text, expected):
    assert classify_motion("ma", text) == expected


@pytest.mark.parametrize("text", [
    "Amendment #1 (Tarr) rejected",
    "Amendment #22 adopted",
    "Item 7004-0109 passed over veto",
])
def test_ma_not_passage(text):
    assert classify_motion("ma", text) == []


@pytest.mark.parametrize("text,expected", [
    ("3rd Reading & Final Passage (#7)", ["passage"]),
    ("Final Passage as Amended (#3)", ["passage"]),
    ("3rd Reading & Final Passage (#12)", ["passage"]),
])
def test_wa_passage(text, expected):
    assert classify_motion("wa", text) == expected


@pytest.mark.parametrize("text", [
    # The classic WA false-positive — starts with "Motion", not "3rd" or "final"
    "Motion to Place Measure on 3rd Reading & Final Passage (#1)",
    "Amendment (H-1234.1)",
    "2nd Reading",
])
def test_wa_not_passage(text):
    assert classify_motion("wa", text) == []


# OPEN-1685 (Ramon, 2026-12-13): a "Concur in" roll call is not passage in Washington; only the Final passage roll
# call counts. The five stored 'Concur in' vote events (Mac copy of prod, read 2026-12-13) have FOUR distinct wordings
# ("(#1)" is HB 1409's and HB 1217's); they are first four below, verbatim. Then a stored "Do Not Concur" (never
# labelled passage, a negative control: not one of the five) and one made-up form.
@pytest.mark.parametrize("text", [
    "Concur in Senate Amendment(s) (#1)",     # HB 1409 and HB 1217 (the failed one, House, 2025-04-23, 48-50)
    "Concur in Senate Amendment(s) (#12)",    # HB 1296
    "Concur in Senate Amendment(s) (#3)",     # HB 1651
    "Concur in House amendment(s) (#13)",     # SB 6346 (Senate)
    "Do Not Concur in House Amendment(s) (#5)",  # SB 5041
    "Concur in House Amendment(s) (#2)",      # made up: the House-amendment form in the other capitalisation
])
def test_wa_concur_in_is_not_passage(text):
    assert classify_motion("wa", text) == []


@pytest.mark.parametrize("text", [
    "Final Passage as Amended by the Senate (#13)",                      # HB 1296: the roll call after the concurrence
    "Final Passage As Amended by the House (#14)",                       # SB 6346
    "3rd Reading & Final Passage as Amended by the Senate (#25)",       # HB 1217
    "Final Passage as Recommended by the Conference Committee (#5)",     # HB 1217
    # Ramon 2026-12-11: conference adoption stays passage (the four stored, plus HR 4607's "Adoption as Amended")
    "Adoption as Recommended by the Conference Committee (#4)",          # HB 1217, SB 5167, SB 5041
    "Adoption as Recommended by the Conference Committee (#10)",         # SB 5161
    "Adoption as Amended (#3)",                                          # HR 4607
])
def test_wa_the_other_passage_wordings_still_count(text):
    assert classify_motion("wa", text) == ["passage"]


@pytest.mark.parametrize("text,expected", [
    ("Passage  R", ["passage"]),
    ("H VOTE:", ["passage"]),
    ("S VOTE:", ["passage"]),
    ("Passage-Enrolled Bill  R", ["passage"]),
    # "Agree to R" was never matched: the pattern's \b was a backspace inside double quotes.
    # OPEN-919: it is also "Agree to" on a joint resolution (SJ 140's Senate 40-0), which counts.
    ("Agree to  R", ["passage"]),
    # OPEN-416: LIS now sends the bill's own action text (with the tally) as the motion
    ("Read third time and passed House (96-Y 0-N 0-A)", ["passage"]),
    ("Read third time and passed House Block Vote (96-Y 0-N 0-A)", ["passage"]),
    ("Read third time and defeated by House (3-Y 95-N 0-A)", ["passage"]),
    ("Passed Senate (21-Y 19-N 0-A)", ["passage"]),
    ("Passed House (98-Y 0-N 0-A)", ["passage"]),
    ("Passed Senate with substitute (22-Y 18-N 0-A)", ["passage"]),
    ("Passed Senate with amendments Block Vote (40-Y 0-N 0-A)", ["passage"]),
    ("Defeated by Senate (18-Y 21-N 0-A)", ["passage"]),
    ("Agreed to by House (96-Y 0-N 0-A)", ["passage"]),
    ("Agreed to by Senate (39-Y 0-N 0-A)", ["passage"]),
    ("Conference report agreed to by Senate (21-Y 18-N 0-A)", ["passage"]),
    ("Conference report agreed to by House (60-Y 38-N 0-A)", ["passage"]),
    # OPEN-919: the vote that adopts the conference report is still passage; acceding is not (below)
    ("Adopt Conference Committee Report  R", ["passage"]),
    # OPEN-1832: a conference report rejected still counts (Ramon 12-11: adoption AND rejection)
    ("Conference report rejected by House (42-Y 52-N 0-A)", ["passage"]),
    ("Conference report rejected by Senate (17-Y 22-N 0-A)", ["passage"]),
    # OPEN-934: the final vote on a resolution, a lost floor vote, and a floor-substitute number in front
    ("Read third time and agreed to by Senate (40-Y 0-N 0-A)", ["passage"]),
    ("Read third time and agreed to by House (99-Y 0-N 0-A)", ["passage"]),
    ("VOTE: Agreed to by House (99-Y 0-N 0-A) (99-Y 0-N 0-A)", ["passage"]),
    ("(S5020) Passed Senate with amendment Block Vote (38-Y 0-N 0-A)", ["passage"]),
    ("(H1234) Passed House with substitute (60-Y 38-N 0-A)", ["passage"]),
    ("Failed to pass House (40-Y 59-N 0-A)", ["passage"]),
    ("Failed to pass Senate (18-Y 21-N 0-A)", ["passage"]),
])
def test_va_passage(text, expected):
    assert classify_motion("va", text) == expected


@pytest.mark.parametrize("text", [
    "Constitutional reading dispensed (on 2nd reading)",
    "Constitutional reading dispensed Block Vote (on 2nd reading) (96-Y 0-N 0-A)",
    "Continued to next session in Finance and Appropriations (11-Y 3-N)",
    # a vote ABOUT passage is not a vote on passage
    "Reconsideration of Senate passage agreed to by Senate (21-Y 19-N 0-A)",
    "Reconsideration of Defeated action agreed to by Senate",
    "Passed by indefinitely in Finance and Appropriations (10-Y 4-N)",
    "Senate insisted on substitute (21-Y 19-N 0-A)",
    # OPEN-934: the new lead-ins must not sweep in votes that are not on the bill itself
    "VOTE: Waive reading of report (97-Y 0-N 0-A)",
    "Subcommittee failed to recommend reporting (5-Y 3-N)",
    "Failed to report (defeated) in Privileges and Elections (6-Y 8-N)",
    "(S5020) Senate substitute rejected (10-Y 28-N 0-A)",
    "Senate insisted on substitute Block Vote (21-Y 19-N 0-A)",
    # amendments, elections, reading waivers and committee referrals are not passage
    "Floor Amendment Item 4-14 #2h offered by Delegate McNamara passed by (64-Y 33-N 0-A)",
    "Contested committee amendment Item 4-5.04 #1h agreed to (64-Y 32-N 0-A)",
    "Committee amendment agreed to (21-Y 19-N 0-A)",
    "Senator Jordan Amendment rejected (18-Y 21-N 0-A)",
    "Elected by House (98-Y 0-N 0-A)",
    "Reading waived (35-Y 0-N 0-A)",
    "Stricken from docket by Appropriations (12-Y 8-N)",
    "Rereferred from Education and Health and rereferred to Commerce and Labor (9-Y 4-N)",
    "Failed to report from Transportation with substitute (6-Y 7-N)",
    "Subcommittee failed to recommend reporting with amendment(s) (4-Y 6-N)",
    # subcommittee votes that kill or park a bill
    "Subcommittee recommends laying on the table (5-Y 0-N)",
    "Subcommittee recommends striking from the docket (5-Y 0-N)",
    "Subcommittee recommends continuing to 2027 (5-Y 0-N)",
    "Subcommittee recommends incorporating into HB 1 (5-Y 0-N)",
    # look-alike actions LIS logs that are not votes on passage
    "Governor's recommendation received by House",
    "Governor's Action Deadline 11:59 p.m., April 13, 2026",
    "Governor's Veto Received by Senate",
    "Conference Report released",
    "House requested conference committee",
    "Failed to Pass from conference",
    # OPEN-919 (Ramon, 2026-11-26): acceding to a conference committee is procedural, not passage
    "Accede Conference Committee   R",
    "Accede Second Conference Committee  R",
    "Senate acceded to request (40-Y 0-N 0-A)",
    "Senate acceded to request  Block Vote (40-Y 0-N 0-A)",
    "House acceded to request (98-Y 0-N 0-A)",
    # OPEN-1832 (Ramon, 2026-12-27, "Apply the 12-11 rules to Virginia before Jan 1"): a vote on the other house's
    # amendment or substitute is a vote on the changes, not on the bill, whether agreed or rejected ...
    "Senate substitute agreed to by House (98-Y 0-N 0-A)",
    "Senate substitute rejected by House (3-Y 95-N 0-A)",
    "Senate amendments agreed to by House (71-Y 28-N 0-A)",
    "Senate substitute with amendment rejected by House (40-Y 55-N 0-A)",
    "House amendment rejected by Senate (0-Y 40-N 0-A)",
    "House substitute agreed to by Senate (21-Y 19-N 0-A)",
    # ... and so is a vote on the Governor's recommendations
    "House concurred in Governor's recommendation (60-Y 38-N 0-A)",
    "Senate concurred in Governor's recommendation nos 1 - 3 (21-Y 18-N 0-A)",
    "Governor's amendment nos. 1 - 3 agreed to (96-Y 0-N 0-A)",
    "Governor's recommendation adopted (96-Y 0-N 0-A)",
    "Governor's recommendation nos. 1 - 3 passed by House (60-Y 38-N 0-A)",
    "Governor's recommendation rejected by Senate (10-Y 29-N 0-A)",
    # ... and so are the LIS "concur" / "adopt governor" action forms of the vote
    "Concur House Amendment  R",
    "Concur Senate Amendment  R",
    "Adopt Governor's Recommendation  R",
])
def test_va_not_passage(text):
    assert classify_motion("va", text) == []
    # the bill_action override must not turn these into committee passage either (the scraper
    # now hands classify_motion the same text as bill_action)
    assert classify_motion("va", text, bill_action=text) == []


# OPEN-1832: the chamber's own passage vote of a bill amended or substituted by that chamber stays passage (it is
# the chamber's whole-bill vote), and so do the conference-report votes; only the votes on the OTHER house's
# changes and on the Governor's recommendations left the passage list.
@pytest.mark.parametrize("text", [
    "Passed Senate with substitute (22-Y 18-N 0-A)",
    "Passed House with amendments (60-Y 38-N 0-A)",
    "Read third time and passed House (96-Y 0-N 0-A)",
    "Read third time and defeated by House (3-Y 95-N 0-A)",
    "Adopt Conference Committee Report  R",
    "Conference report agreed to by House (60-Y 38-N 0-A)",
    "Conference report rejected by Senate (17-Y 22-N 0-A)",
])
def test_va_own_passage_and_conference_reports_still_count(text):
    assert classify_motion("va", text) == ["passage"]


def test_va_first_matching_section_wins():
    # evaluation order is bill_action -> not_passage -> committee_passage -> passage
    # bill_action decides before the motion text is looked at
    assert classify_motion(
        "va", "Passed Senate (21-Y 19-N 0-A)", bill_action="Reported from Finance"
    ) == ["committee-passage"]
    # not_passage beats passage: a vote about passage is not a vote on passage
    assert classify_motion("va", "Reconsideration of Senate passage agreed to by Senate") == []
    # committee_passage beats passage
    assert classify_motion("va", "Reported from Courts of Justice and passed by") == ["committee-passage"]


@pytest.mark.parametrize("text", [
    "Reported from Finance and Appropriations",
    "Reported from Courts of Justice with substitute (22-Y 0-N)",
    "Reported from Counties, Cities and Towns with amendment(s) (15-Y 2-N)",
    "Subcommittee recommends reporting",
    "Subcommittee recommends reporting with substitute and rereferred to Appropriations (9-Y 0-N)",
    "Subcommittee recommends reporting with amendment(s) (8-Y 0-N)",
])
def test_va_committee_passage(text):
    assert classify_motion("va", text) == ["committee-passage"]
    assert classify_motion("va", text, bill_action=text) == ["committee-passage"]


# ---------------------------------------------------------------------------
# OPEN-478/479/480: Pennsylvania, Nebraska, Louisiana (pilot #2)
# Texts are the real motion texts from each state's first full production scrape (2026-11-06).
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    # floor: final passage, including the reconsidered re-votes
    ("FINAL PASSAGE", ["passage"]),
    ("FINAL PASSAGE - RECONSIDERATION", ["passage"]),
    ("FINAL PASSAGE-RECONSIDERED", ["passage"]),
    # committee reports (floor-vote texts are upper-cased by the scraper; committee texts are not)
    ("Committee vote (Appropriations): Re-report Bill As Committed", ["committee-passage"]),
    ("Committee vote (Judiciary): Report Bill As Committed", ["committee-passage"]),
    ("Committee vote (Health & Human Services): Reported as Committed", ["committee-passage"]),
    ("Committee vote (Appropriations): Re-Reported as Committed", ["committee-passage"]),
    ("Committee vote (Judiciary): Report Bill As Amended", ["committee-passage"]),
    ("Committee vote (Judiciary): Reported as Amended", ["committee-passage"]),
    ("Committee vote (Appropriations): Re-Reported as Amended", ["committee-passage"]),
    ("Committee vote (Tourism, Recreation & Economic Development): Report Bill As Committed", ["committee-passage"]),
    # not passage of any kind
    ("Committee vote (Rules): Re-refer Bill To Another Committee", []),
    ("Committee vote (Judiciary): Adopt Resolution", []),
    ("Committee vote (Judiciary): Adopt Amendment A1101", []),
    ("Committee vote (Judiciary): Vote To Table", []),
    ("MOTION TO TABLE", []),
    ("MOTION TO SUSPEND RULES", []),
    ("MOTION TO APPEAL RULING OF THE CHAIR", []),
    ("MOTION TO CONSIDER BILL ON SECOND CONSIDERATION", []),
    ("CONSTITUTIONALITY", []),
    ("RE-REFERRED TO THE COMMITTEE ON APPROPRIATIONS", []),
    ("RECOMMIT TO THE COMMITTEE ON RULES", []),
    ("A1363", []),
    ("House Bill 1663", []),
    # OPEN-582: a resolution's floor adoption vote, stored under the resolution's own name
    ("House Resolution 401", ["passage"]),
    ("Senate Resolution 94", ["passage"]),
    ("MOTION TO TABLE HOUSE RESOLUTION 401", []),
    ("House Resolution 401 A1363", []),
    # OPEN-617: a concurrence in the other chamber's amendments is passage. The first four are the
    # stored 2025-2026 texts (House: bare CONCURRENCE; Senate: names the amendments); the last three
    # are the same motions from the other chamber, supported on purpose (SB 315's history has "House
    # concurred in Senate amendments to House amendments"; the old scraper branch took any chamber)
    ("CONCURRENCE", ["passage"]),
    ("CONCUR IN HOUSE AMENDMENTS", ["passage"]),
    ("CONCUR IN HOUSE AMENDMENTS TO SENATE AMENDMENTS", ["passage"]),
    ("CONCURRENCE IN HOUSE AMENDMENTS AS AMENDED", ["passage"]),
    ("CONCUR IN SENATE AMENDMENTS", ["passage"]),
    ("CONCUR IN SENATE AMENDMENTS TO HOUSE AMENDMENTS", ["passage"]),
    ("CONCURRENCE IN SENATE AMENDMENTS AS AMENDED", ["passage"]),
    # other concur texts and procedure on a concurrence are not
    ("MOTION TO CONCUR", []),
    ("MOTION TO TABLE CONCURRENCE", []),
    ("CONCURRENCE - RECONSIDERATION", []),
    ("NONCONCURRENCE", []),
    ("CONCUR IN HOUSE AMENDMENTS TO HOUSE AMENDMENTS", []),
    ("CONCUR IN HOUSE AMENDMENTS TO SENATE AMENDMENTS AS AMENDED", []),
    # BROKER-579: the House's whole-bill veto override (HB 2388 of 2019-2020, roll call 1340) counts;
    # a procedural motion still does not
    ("MOT OVERRIDE", ["passage"]),                 # HB 2388, roll call 1340
    ("MOT OVERRIDE BENNINGHOFF", ["passage"]),     # HB 2513, roll call 1688 (mover's name joined on)
    ("MOTION TO OVERRIDE THE RULING OF THE CHAIR", []),
    ("MOTION TO TABLE", []),
])
def test_pa(text, expected):
    # the pa scraper upper-cases floor motions before classifying
    motion = text if text.startswith("Committee vote") else text.upper()
    assert classify_motion("pa", motion) == expected


@pytest.mark.parametrize("text,expected", [
    ("Passed on Final Reading 49-0-0", ["passage"]),
    ("Passed on Final Reading 47-1*-1", ["passage"]),
    ("Passed on Final Reading with Emergency Clause 49-0-0", ["passage"]),
    ("Passed on Final Reading with Emergency Clause stricken 40-9-0", ["passage"]),
    ("Failed on Final Reading 20-25-4", ["passage"]),                     # a lost vote on passage
    ("Failed on Final Reading with Emergency Clause 30-15-4", ["passage"]),
    # OPEN-876 (Ramon, 2026-11-24): General File / Select File advancement roll calls are votes on the bill
    ("Advanced to Enrollment and Review Initial", ["passage"]),                 # General File
    ("Advanced to Enrollment and Review for Engrossment", ["passage"]),         # Select File
    ("Advanced to Enrollment and Review for Reengrossment", ["passage"]),       # Select File, after a return
    ("Readvanced to Enrollment and Review for Engrossment", ["passage"]),
    ("Failed to advance to Enrollment and Review Initial", ["passage"]),        # a lost vote on the bill
    ("Failed to advance to Enrollment and Review for Engrossment", ["passage"]),
    # a motion to return a bill to Select File is procedure, not a vote on the bill
    ("Returned to Select File for specific amendment", []),
    ("Motion to return to Select File failed", []),
    ("Adopted", []),
    ("Hansen AM1097 lost", []),
    ("Arch AM1312 adopted", []),
    ("Raybould FA27 lost", []),
    ("Cavanaugh, M. MO207 prevailed", []),
    # BROKER-579: the whole-bill veto override counts, lost or carried (LB 319 of 2025: 24-24-1)
    ("Failed to become law notwithstanding the objections of the Governor 24-24-1", ["passage"]),
    ("Failed to become law notwithstanding the objections of the Governor 25-24-0", ["passage"]),
    # an override's motion row is labelled by the ne scraper, not here (tests/test_ne_veto_override.py)
    ("Cavanaugh, J. MO585 failed", []),
    ("Failed to become law notwithstanding the objections of the Governor on line-item 3", []),
])
def test_ne(text, expected):
    assert classify_motion("ne", text) == expected


@pytest.mark.parametrize("text,expected", [
    ("FINAL PASSAGE (#1023)", ["passage"]),
    ("FINAL PASSAGE (#7)", ["passage"]),
    ("FINAL PASSAGE, SB 444 BY EDMONDS (#12)", ["passage"]),
    ("BY CLOUD, FINAL PASSAGE (#40)", ["passage"]),
    ("MOTION BY EDMONDS, FINAL PASSAGE (#9)", ["passage"]),
    ("SENATOR MILLER, FINAL PASSAGE (#3)", ["passage"]),
    ("FINAL PASSGE (#5)", ["passage"]),                                   # typo present in the source
    ("AMENDMENT # 3891 BY AMEDEE, MOTION TO ADOPT (#14)", []),
    ("AMENDMENT # 4587 BY LUNEAU, HB 1098 BY MCFARLAND (#9)", []),
    ("MOTION TO RECONSIDER (#4)", []),
    # OPEN-583: concurrences, conference reports and resolution adoptions are passage
    ("CONCUR IN SENATE AMENDMENTS (#1674)", ["passage"]),      # HB 313, House, 2026-05-29
    ("CONCUR IN SENATE AMENDMENTS (#1224)", ["passage"]),      # HB 675, House, 2026-05-13
    ("ADOPT CONFERENCE REPORT (#1794)", ["passage"]),          # SB 149, House, 2026-05-31
    ("CONCUR (#4)", ["passage"]),                              # Senate concurs in House amendments / an HCR
    ("ADOPT (#4)", ["passage"]),                               # Senate adopts a conference report / a resolution
    ("FINAL CONSIDERATION (#4)", ["passage"]),                 # House adopts a resolution
    # procedure stays unclassified
    ("REJECT SENATE AMENDMENTS (#4)", []),
    ("REJECT (#4)", []),
    ("CO-AUTHORS (#4)", []),
    ("ADD CO-AUTHORS (#4)", []),
    ("MODIFY TIME LIMITS (#4)", []),
    ("ADOPT AMENDMENTS (#4)", []),                             # only the exact texts above are passage
    ("MOTION TO CONCUR (#4)", []),
    ("SUSPEND THE RULES (#1)", []),
    ("LAY ON THE TABLE (#1)", []),
    ("SB 243 BY KLEINPETER (#1)", []),
    # BROKER-579: a veto override (HB 648 of 2023, legis.la.gov) counts
    ("PASS BILL SUBSEQUENT TO VETO (#40)", ["passage"]),          # House
    ("PASS SUBSEQUENT TO VETO (#5)", ["passage"]),                # Senate
])
def test_la(text, expected):
    assert classify_motion("la", text) == expected


def test_pa_ne_la_scrapers_use_classify_motion():
    """The three scrapers must classify through the shared rules, not on their own."""
    root = os.path.join(os.path.dirname(__file__), "..", "scrapers")
    for state, call in (("pa", 'classify_motion("pa"'), ("ne", 'classify_motion("ne"'), ("la", 'classify_motion("la"')):
        src = open(os.path.join(root, state, "bills.py")).read()
        assert "from classify_motion import classify_motion" in src, state
        assert call in src, state
    ne_src = open(os.path.join(root, "ne", "bills.py")).read()
    assert 'classification="passage"' not in ne_src   # NE used to call every vote passage


# ---------------------------------------------------------------------------
# OPEN-527: Alabama. Real ALISON action texts of 2026rs roll calls (Mac replica and ALISON,
# 2026-11-10), with their "- Adopted/Lost Roll Call N" endings as the scraper sends them.
# Amendment adoptions are labelled "amendment" by the al scraper before this is called
# (tests/test_al_votes.py); here a bare "Motion to Adopt" is a resolution's adoption.
# ---------------------------------------------------------------------------

AL_CASES = [
    # final passage, including as amended and a lost passage vote
    ("Motion to Read a Third Time and Pass - Adopted Roll Call 1009", ["passage"]),
    ("Motion to Read a Third Time and Pass as Amended - Adopted Roll Call 536", ["passage"]),
    ("Motion to Read a Third Time and Pass - Lost Roll Call 1225", ["passage"]),
    ("Waggoner motion to Read a Third Time and Pass - Adopted Roll Call 1304", ["passage"]),
    # a resolution's adoption (SR 96) and HB 201's final Senate vote
    ("Waggoner motion to Adopt - Adopted Roll Call 950", ["passage"]),
    ("Motion to Adopt - Adopted Roll Call 101", ["passage"]),
    # BROKER-592 (Ramon, 2026-12-11): a concurrence in the other house's / the governor's amendments is not
    # passage; a conference report adoption is
    ("Gudger Motion to Concur In and Adopt Executive Amendment - Adopted Roll Call 1229", []),
    ("Moore (M) Motion to Concur In and Adopt Senate Amendment - Adopted Roll Call 1251", []),
    ("Warren motion to Concur In and Adopt Senate Amendment - Adopted Roll Call 1349", []),
    ("Ingram motion to Concur In and Adopt Conference Committee Report - Adopted Roll Call 1355", ["passage"]),
    ("Kirkland motion to Concur In and Adopt in Conference Committee - Adopted Roll Call 1341", ["passage"]),
    ("Gudger Concur In and Adopt - Adopted Roll Call 147", []),
    ("Roberts Concur in and Adopt- Adopted Roll Call 801", []),
    ("Reynolds Concur-In and Adopt Executive Amendment Roll Call 159", []),
    # not passage: budget isolation resolutions, conference procedure, procedure
    ("Third Reading in House of Origin", []),
    ("Third Reading in Second House", []),
    ("In Conference Committee", []),
    ("Gudger motion to Non-Concur and Appoint Conference Committee - Adopted Roll Call 1262", []),
    ("Lovvorn motion to Accede - Adopted Roll Call 1333 House appoints Ingram, Reynolds and Lawrence", []),
    ("Kiel motion to Table - Adopted Roll Call 559", []),
    ("Kirkland motion to Table - Lost Roll Call 1221", []),
    ("Lee motion to Previous Question adopted - Adopted Roll Call 528", []),
    ("Brown motion to Previous Question - Adopted Roll Call 446", []),
    ("Petition To Close Debate- Adopted Roll Call 1008", []),
    ("Waggoner Petition to Cease Debate - Adopted Roll Call 1311", []),
    ("Motion to Add Cosponsor - Adopted Roll Call 226", []),
    ("Add Cosponsor - Adopted Roll Call 441", []),
    ("Chambliss Local Certification Resolution - Adopted Roll Call 364", []),
    ("Local Certification Resolution - Adopted Roll Call 671", []),
    # an unknown text stays unclassified
    ("Carried Over to the Call of the Chair", []),
]


@pytest.mark.parametrize("text,expected", AL_CASES)
def test_al(text, expected):
    assert classify_motion("al", text) == expected


@pytest.mark.parametrize("text,expected", AL_CASES[:-1])
def test_al_every_real_text_is_decided_by_a_rule(text, expected):
    # the not-passage texts are named on purpose (the budget isolation resolution above all),
    # so that a later, wider passage pattern cannot pick them up by accident
    cfg = _config["jurisdictions"]["al"]
    key = "passage" if expected else "not_passage"
    assert any(re.search(p, text.lower()) for p in cfg[key])


def test_al_scraper_uses_classify_motion():
    root = os.path.join(os.path.dirname(__file__), "..", "scrapers")
    src = open(os.path.join(root, "al", "bills.py")).read()
    assert "from classify_motion import classify_motion" in src
    assert 'classify_motion("al"' in src
    assert "classification=[]" not in src


# OPEN-561: Massachusetts motions that need two thirds (real MA 194th motion texts).
@pytest.mark.parametrize("text", [
    "Item 4000-0051 passed over veto",
    "Motion (Tarr) to suspend the rules does not prevail",
    "Emergency preamble adopted",
    "Rules suspended",
    "H. 4240 Shall item 4000-0051 (Family Resource Centers",
])
def test_ma_needs_two_thirds(text):
    assert needs_two_thirds("ma", text)


@pytest.mark.parametrize("text", [
    "Decision of the Chair sustained on appeal",
    "Amendment 412 (Tarr) rejected",
    "Passed to be engrossed",
    "Enacted",
    "Committee of conference report accepted",
    "Amendment 3 (Tarr), inserting before the enacting clause an emergency preamble, adopted",
    "Passing the bill to be engrossed, the amendment requiring a two-thirds vote of the board",
    "",
])
def test_ma_does_not_need_two_thirds(text):
    assert not needs_two_thirds("ma", text)


def test_jurisdiction_without_a_two_thirds_list_is_never_two_thirds():
    assert not needs_two_thirds("wa", "Item 4000-0051 passed over veto")
    assert not needs_two_thirds("xx", "Item 4000-0051 passed over veto")


# ---------------------------------------------------------------------------
# OPEN-590: Georgia. Real captions from Georgia's vote service (GetVotes, sessions 2025_26 and
# 2026_ss, House and Senate, 1,917 roll calls, read 2026-11-16), as written there (some with a
# trailing space). The House reconsideration of a calendar ("Local Calendar" again) is decided
# by the ga scraper from the bill's status history (tests/test_ga_votes.py); here it is passage.
# ---------------------------------------------------------------------------

GA_CASES = [
    # passage
    ("PASSAGE", ["passage"]),
    ("PASSAGE BY SUBSTITUTE", ["passage"]),
    ("PASSAGE AS AMENDED", ["passage"]),
    ("SBs 234,  235,  & 336 Passage", ["passage"]),
    # concurrence
    ("AGREE TO HOUSE SUBSTITUTE", ["passage"]),
    ("Agree to Senate Substitute", ["passage"]),
    ("Agree to Senate Sub as Am", ["passage"]),
    ("AGREE TO HOUSE SUBSTITUTE AS AMENDED BY AMENDMENT #2", ["passage"]),
    ("Agree to SAm to HSub As HAm", ["passage"]),
    # conference report
    ("ADOPT CONFERENCE COMMITTEE REPORT", ["passage"]),
    ("Adopt CCR", ["passage"]),
    ("Adopt Conference Comm. Report", ["passage"]),
    # resolutions, constitutional amendments
    ("ADOPT", ["passage"]),
    ("ADOPTION", ["passage"]),
    ("ADOPTION BY SUBSTITUTE", ["passage"]),
    ("ADOPTION OF CONSTITUTIONAL AMENDMENT", ["passage"]),
    ("Uncontested House Resolutions", ["passage"]),
    ("CONSENT CALENDAR FOR SENATE STUDY COMMITTEES", ["passage"]),
    # veto override: Ramon, 2026-11-16 (for nc), "Veto overrides count as passage"
    ("Veto Override", ["passage"]),
    # local calendars
    ("Local Calendar", ["passage"]),
    ("Local Calendar ", ["passage"]),
    ("Local Calendar as a Whole", ["passage"]),
    ("Previous Local Calendar", ["passage"]),
    ("Supplemental Local Calendar #2", ["passage"]),
    ("Local Calendar Without HBs 851 & 852", ["passage"]),
    ("LOCAL CONSENT CALENDAR", ["passage"]),
    ("SUPPLEMENTAL LOCAL CONSENT CALENDAR", ["passage"]),
    # amendments
    ("ADOPTION OF AMENDMENT #1 BY THE SENATOR FROM THE 44TH", []),
    ("ADOPTION OF AMEND #1A BY SEN FROM THE 14TH TO AMEND #1 BY SEN FROM THE 14TH", []),
    ("ADOPTION OF THE AMENDMENT BY THE SEN FROM THE 19TH AS AMENDED", []),
    ("AM 62 0077", []),
    # reconsideration
    ("Reconsider", []),
    ("MOTION FOR RECONSIDERATION", []),
    ("MOTION TO RECONSIDER AMENDMENT #1", []),
    ("MOTION TO RECONSIDER LOCAL CONSENT CALENDAR", []),
    ("Recon SB 234,  235,  & 336", []),
    ("SB614 & SB627 RECON", []),
    # procedure
    ("MOTION TO ENGROSS", []),
    ("MOTION TO ENGROSS: SB 31, SB 175", []),
    ("MOTION FOR THE PREVIOUS QUESTION", []),
    ("MOTION TO WITHDRAW AND COMMIT", []),
    ("MOTION TO TABLE", []),
    ("TABLE", []),
    ("MOTION TO REMOVE FROM THE TABLE", []),
    ("MOTION TO TABLE REMAINING LEGISLATION ON THE RULES CALENDAR", []),
    ("SHALL THE RULING OF THE CHAIR BE SUSTAINED", []),
    ("MOTION TO SUSPEND SENATE RULE 7-1-6(b)", []),
    ("Immediately Transmit", []),
    ("MOTION TO IMMEDIATELY TRANSMIT TO GOVERNOR", []),
    ("MOTION TO RESOLVE DEBATE", []),
    ("MOTION TO ADJOURN", []),
    ("Adjournment", []),
    ("RECEDE FROM SENATE AMENDMENT", []),
    ("MOTION TO PRINT", []),
    ("Move from P&CH to Hth", []),
    ("Remove from Local Cal/Vote Separately", []),
]

# left to the default (unclassified) on purpose: none of them is on one bill
GA_DEFAULT = [
    "Attendance",
    "MORNING ROLL CALL",
    "CONFIRMATION OF GOVERNOR'S APPOINTMENTS",
    "MOTION TO CONFIRM WITH ONE ROLL CALL",
    "Speaker of the House",
    "Dispense with Reading of Journal",
]


@pytest.mark.parametrize("text,expected", GA_CASES)
def test_ga(text, expected):
    assert classify_motion("ga", text) == expected


@pytest.mark.parametrize("text,expected", GA_CASES)
def test_ga_every_real_text_is_decided_by_a_rule(text, expected):
    cfg = _config["jurisdictions"]["ga"]
    key = "passage" if expected else "not_passage"
    assert any(re.search(p, text.strip().lower()) for p in cfg[key])


@pytest.mark.parametrize("text", GA_DEFAULT)
def test_ga_default_texts_are_unclassified(text):
    cfg = _config["jurisdictions"]["ga"]
    t = text.lower()
    assert not any(re.search(p, t) for p in cfg["not_passage"] + cfg["passage"])
    assert classify_motion("ga", text) == []


# OPEN-590 follow-up (review 20779): texts not in today's data, written to pin the anchors.
# A caption that only contains the letters of a procedure word keeps its label, an
# "ADOPT AMENDMENT ..." is an amendment, and POSTPONE, DISAGREE and INSIST (in the scraper's
# old label list) are procedure.
GA_FUTURE = [
    ("ADOPT AMENDMENT #1", []),
    ("ADOPT FLOOR AMENDMENT #2 BY REP FROM THE 5TH", []),
    ("ADOPT THE AMENDMENT", []),
    ("MOTION TO POSTPONE", []),
    ("POSTPONE INDEFINITELY", []),
    ("DISAGREE TO SENATE AMENDMENT", []),
    ("MOTION TO DISAGREE", []),
    ("INSIST ON HOUSE SUBSTITUTE", []),
    ("MOTION TO INSIST", []),
    ("SUSPEND THE RULES", []),
    # with a passage word in them, so the procedure rule, not the default, decides
    ("MOTION TO POSTPONE PASSAGE", []),
    ("POSTPONE LOCAL CALENDAR", []),
    ("DISAGREE TO SENATE AMENDMENT TO PASSAGE", []),
    ("INSIST ON HOUSE POSITION ON PASSAGE", []),
    ("PASSAGE OF THE TIMETABLE ACT", ["passage"]),  # "table" inside a word
    ("PASSAGE OF THE BUDGET RECONCILIATION ACT", ["passage"]),  # "recon" inside a word
    ("ADOPTION OF THE ADJOURNMENT RESOLUTION", ["passage"]),  # "adjourn" mid-text
    ("PASSAGE OF THE SUSPENDED LICENSE ACT", ["passage"]),  # "suspend" not at the start
]


@pytest.mark.parametrize("text,expected", GA_FUTURE)
def test_ga_anchored_rules(text, expected):
    assert classify_motion("ga", text) == expected


GA_OVERRIDES = ["Veto Override", "VETO OVERRIDE", "OVERRIDE THE GOVERNOR'S VETO"]


@pytest.mark.parametrize("text", GA_OVERRIDES)
def test_ga_override_needs_two_thirds(text):
    assert needs_two_thirds("ga", text)


@pytest.mark.parametrize("text,expected", GA_CASES)
def test_ga_only_the_override_needs_two_thirds(text, expected):
    # of every real Georgia caption, only "Veto Override" is decided by two thirds
    assert needs_two_thirds("ga", text) == (text == "Veto Override")


def test_ga_tabling_an_override_is_not_two_thirds():
    assert not needs_two_thirds("ga", "MOTION TO TABLE VETO OVERRIDE")
    assert classify_motion("ga", "MOTION TO TABLE VETO OVERRIDE") == []


def test_ga_scraper_uses_classify_motion():
    root = os.path.join(os.path.dirname(__file__), "..", "scrapers")
    src = open(os.path.join(root, "ga", "bills.py")).read()
    assert "from classify_motion import classify_motion" in src
    assert 'classify_motion("ga"' in src
    assert "veto-override" not in src


# ---------------------------------------------------------------------------
# OPEN-572: North Carolina. Every motion text stored for NC (Mac replica, sessions 2025 and 2025E1,
# 781 roll calls, 2026-11-15), as the bill page's vote table writes it. A bare "Second Reading" is
# decided by the nc scraper from the bill's later roll calls (tests/test_nc_votes.py); here it is [].
# ---------------------------------------------------------------------------

NC_CASES = [
    # passage: third readings, conference reports, concurrences, resolution adoptions
    ("Third Reading", ["passage"]),
    ("Third Reading Motion 9 To Concur", ["passage"]),
    ("Conference Rpt Third Reading", ["passage"]),
    ("Conference Report Motion 8 To Adopt", ["passage"]),
    ("Conference Rpt Motion 8 To Adopt", ["passage"]),
    ("C RPT Adoption", ["passage"]),
    ("R3 Ruled Mat'l C RPT Adoption", ["passage"]),
    ("M11 Concur", ["passage"]),
    ("M11 Concur Sen. Amd. 1", ["passage"]),
    ("R3 Ruled Mat'l M11 Concur", ["passage"]),
    ("Motion 9 To Concur", ["passage"]),
    ("Motion 9 To Concur House Amend", ["passage"]),
    ("Motion 8 To Adopt", ["passage"]),
    ("R2 For Adoption", ["passage"]),
    # veto overrides: Ramon, 2026-11-16, "Veto overrides count as passage"
    ("Veto Override", ["passage"]),
    ("Motion 11 Veto Override", ["passage"]),
    # second readings that a third-reading roll call follows
    ("Second Reading", []),
    ("Second Reading Motion 9 To Concur", []),
    ("R2 Ruled Mat'l C RPT Adoption", []),
    ("R2 Ruled Mat'l M11 Concur", []),
    ("Conference Rpt Second Reading", []),
    # amendments
    ("Amendment 1", []),
    ("Amendment 2", []),
    ("A1 Chesser Second Reading", []),
    ("A1 Jones, B. Second Reading", []),
    ("A2 Pierce, R. Second Reading", []),
    ("A2 Par\u00e9 Second Reading", []),
    ("A3 Budd Second Reading", []),
    ("A4 Morey R2 For Adoption", []),
    # OPEN-1795 (Ramon, 2026-12-21, reverses OPEN-920): a refusal to concur sends the bill to conference, it is no vote on the bill
    ("M11 Not Concur", []),
    ("R2 Ruled Mat'l M11 Not Concur", []),
    ("R3 Ruled Mat'l M11 Not Concur", []),
    ("M11 Concur", ["passage"]),
    # OPEN-920: the Senate's second reading of a House bill with unengrossed House amendments; the scraper
    # decides it from the bill's later roll calls, like the bare "Second Reading"
    ("Second Reading with unengrossed H Amends", []),
    # procedure
    ("Amendment 2  Motion 1 To Table", []),
    ("A1 Morey Second Reading M3 To Lay On The Table", []),
    ("Veto Override M4 Previous Question", []),
    ("Second Reading M4 Previous Question", []),
    ("R2 For Adoption M4 Previous Question", []),
    ("M6 Reconsider", []),
    ("Second Reading Motion 12/Appeal Ruling of Chair", []),
    ("Second Reading Motion 12/Divide", []),
    # an unknown text stays unclassified
    ("Motion To Adjourn", []),
]


@pytest.mark.parametrize("text,expected", NC_CASES)
def test_nc(text, expected):
    assert classify_motion("nc", text) == expected


@pytest.mark.parametrize("text,expected", NC_CASES[:-1])
def test_nc_every_real_text_is_decided_by_a_rule(text, expected):
    # the not-passage texts are named on purpose, so a later, wider passage pattern cannot pick them up
    cfg = _config["jurisdictions"]["nc"]
    key = "passage" if expected else "not_passage"
    assert any(re.search(p, text.lower()) for p in cfg[key])


def test_nc_scraper_uses_classify_motion():
    root = os.path.join(os.path.dirname(__file__), "..", "scrapers")
    src = open(os.path.join(root, "nc", "bills.py")).read()
    assert "from classify_motion import classify_motion" in src
    assert 'classify_motion("nc"' in src
    assert 'classification="passage"' not in src


# OPEN-595: real Nevada motion texts (2025 session 83 from the OpenStates API, 2025Special36 from
# govbot-data and the 10-31 probe sample). Every Nevada roll call the scraper reads is a chamber's
# final-passage vote, labelled with the version voted on; the last two are not seen and must not count.
NV_CASES = [
    ("Assembly (As Introduced)", ["passage"]),
    ("Senate (As Introduced)", ["passage"]),
    ("Assembly (1st Reprint)", ["passage"]),
    ("Senate (1st Reprint)", ["passage"]),
    ("Assembly (2nd Reprint)", ["passage"]),
    ("Senate (3rd Reprint)", ["passage"]),
    ("Assembly (4th Reprint)", ["passage"]),
    ("Senate (As Introduced) (2)", ["passage"]),  # AB 591, the same label twice on 2025-05-23
    ("Senate (2nd Reprint) (2)", ["passage"]),  # AB 44
    ("Assembly (Veto)", []),  # not seen
    ("Senate (As Enrolled)", []),  # not seen
]


@pytest.mark.parametrize("text,expected", NV_CASES)
def test_nv(text, expected):
    assert classify_motion("nv", text) == expected


# ---------------------------------------------------------------------------
# OPEN-597: Oregon. Every distinct floor motion text the OpenStates API publishes for 2025R1 and 2026R1
# (one real example per text once sponsor names are set aside; 1,976 floor roll calls, read 2026-11-16).
# Committee roll calls ("Heard and Reported Out", "... with Amendments", "Heard") are labelled
# committee-passage by the or scraper from where they come from (tests/test_or_votes.py), not here.
# ---------------------------------------------------------------------------

OR_CASES = [
    # bill passage: third reading, whatever its outcome (a lost third reading is a lost passage vote)
    ("Third reading. Carried by Nelson. Passed.", ["passage"]),
    ("Rules suspended. Third reading. Carried by Anderson. Passed.", ["passage"]),
    ("Third reading as Special Order of Business. Carried by Boice. Passed.", ["passage"]),
    ("Rules suspended. Third reading as Special Order of Business. Carried by Nosse. Passed.", ["passage"]),
    ("Made Special Order of Business. Third reading. Carried by Sollman. Passed.", ["passage"]),
    ("Made Special Order of Business by voice vote. Third reading. Carried by Lieber. Passed.", ["passage"]),
    ("Third reading. Carried by Gomberg. Failed.", ["passage"]),
    ("Third reading. Carried by Frederick. Bill failed.", ["passage"]),
    # the House's roll call recorded after a separate "Third reading. Carried by X." line
    ("Passed.", ["passage"]),
    ("Carried by Nelson. Passed.", ["passage"]),
    ("Repassed.", ["passage"]),
    # resolution and memorial adoption
    ("Final reading. Carried by Manning Jr. Adopted.", ["passage"]),
    ("Rules suspended. Final reading. Carried by Bonham. Adopted.", ["passage"]),
    ("Special Order of Business. Final reading. Carried by McLane. Adopted.", ["passage"]),
    ("Special Order of Business, Final reading. Carried by Prozanski. Adopted.", ["passage"]),
    ("Made Special Order of Business. Final reading. Carried by Weber. Adopted.", ["passage"]),
    ("Read. Carried by Chotzen. Adopted.", ["passage"]),
    ("Rules suspended. Read. Carried by Bowman. Adopted.", ["passage"]),
    ("Read as Special Order of Business. Carried by Levy B. Adopted.", ["passage"]),
    ("Rules suspended. Read as Special Order of Business. Carried by Bowman. Adopted.", ["passage"]),
    (
        "Under the provisions of the Report of the Committee on Permanent Organization and Order of Business, "
        "read final time. Carried by Jama. Adopted.",
        ["passage"],
    ),
    ("Rules suspended. Resolution adopted in conjunction with the 2025 Rules of the House.", ["passage"]),
    # concurrence and repassage (ut, mi, wa, va, al, nc precedent)
    ("House concurred in Senate amendments and repassed bill.", ["passage"]),
    ("Senate concurred in House amendments and repassed bill.", ["passage"]),
    ("Rules suspended. Senate concurred in House amendments and repassed bill.", ["passage"]),
    ("Rules suspended. House concurred in Senate amendments and repassed bill.", ["passage"]),
    ("House concurred in Senate amendments and readopted measure.", ["passage"]),
    ("Senate concurred in House amendments and readopted Resolution.", ["passage"]),
    # conference report adoption
    ("House adopted Conference Committee Report.", ["passage"]),
    ("Senate adopted Conference Committee Report and repassed bill.", ["passage"]),
    # veto override: counted as passage as in nc (Ramon, 2026-11-16); a decision for Ramon for Oregon
    (
        "Motion to repass bill notwithstanding Governor's veto carried in accordance with Art. V, sec. 15b, "
        "Oregon Constitution. Bill repassed.",
        ["passage"],
    ),
    # refusal to concur
    ("House refused to concur in Senate amendments.", []),
    ("Senate refused to concur in House amendments.", []),
    # procedure: refer, re-refer, withdraw from committee
    ("Motion to refer to Rules failed.", []),
    ("Motion to refer to Committee on Rules failed.", []),
    ("Motion to refer to Committee on Legislative Counsel failed.", []),
    ("Motion to refer to Ways and Means failed.", []),
    ("Motion to re-refer to Judiciary failed.", []),
    ("Motion to re-refer to Revenue failed.", []),
    ("Motion to rerefer to Committee on Human Services carried.", []),
    ("Motion to rerefer to Committee on Rules carried.", []),
    ("Motion to rerefer to Labor and Workplace Standards failed.", []),
    ("Motion to withdraw from Rules failed.", []),
    ("Motion to withdraw from Rules carried.", []),
    ("Motion to withdraw from Judiciary failed.", []),
    ("Motion to withdraw from Revenue failed.", []),
    ("Motion to withdraw from Education failed.", []),
    ("Motion to withdraw from Health Care failed.", []),
    ("Motion to withdraw from Housing and Homelessness failed.", []),
    ("Motion to withdraw from committee on Rules failed.", []),
    ("Motion to withdraw from committee on Judiciary failed.", []),
    ("Motion to withdraw from committee on Health Care failed.", []),
    ("Motion to withdraw from committee on Early Childhood and Behavioral Health failed.", []),
    # procedure: minority report, table, reconsider, postpone, calendar, special order
    ("Motion to substitute Minority Report for Committee Report failed.", []),
    ("Rules suspended. Motion to substitute Minority Report for Committee Report failed.", []),
    ("Motion to table carried.", []),
    ("Motion to table carried. Tabled.", []),
    ("Motion to lay bill, together with Governor's message, on the table carried.", []),
    ("Vote reconsideration carried.", []),
    ("Motion to reconsider carried.", []),
    ("Jama moved for immediate reconsideration. Motion to reconsider carried.", []),
    (
        "Motion to postpone to June 9, 2025 Calendar carried. Ayes, 32; Nays, 20--Boice, Boshart Davis, "
        "Breese-Iverson, Cate; Excused, 7--Andersen, Gamba.",
        [],
    ),
    (
        "Taken from 06-18 Calendar and placed on 06-19 Calendar. Ayes, 18; Nays, 11--Anderson, Bonham; "
        "Excused, 1--Gorsek.",
        [],
    ),
    (
        "Rules suspended. Third reading. Taken from 06-24 Calendar and placed on 06-25 Calendar. Ayes, 29; "
        "Excused, 1--Thatcher.",
        [],
    ),
    ("Rules suspended. Made a Special Order of Business immediately.", []),
    # an unknown text stays unclassified
    ("Motion to adjourn carried.", []),
]


@pytest.mark.parametrize("text,expected", OR_CASES)
def test_or(text, expected):
    assert classify_motion("or", text) == expected


@pytest.mark.parametrize("text,expected", OR_CASES[:-1])
def test_or_every_real_text_is_decided_by_a_rule(text, expected):
    # the not-passage texts are named on purpose, so a later, wider passage pattern cannot pick them up
    cfg = _config["jurisdictions"]["or"]
    key = "passage" if expected else "not_passage"
    assert any(re.search(p, text.lower()) for p in cfg[key])


# ---------------------------------------------------------------------------
# OPEN-677: Wyoming. One real motion text per kind of roll call in the 2026 probe sample (107 roll calls,
# lsoservice.wyoleg.gov, 2026-11-20); the scraper puts the amendment / report / veto number in front. Amendment,
# line-item veto and introduction votes are not passage here (the wy scraper names their kind:
# tests/test_wy_bills.py). The "not seen" texts must not count.
# ---------------------------------------------------------------------------

WY_CASES = [
    ("S 3rd Reading:Passed 20-10-1-0-0", ["passage"]),  # SF 1
    ("H 3rd Reading:Passed 55-2-5-0-0", ["passage"]),  # SF 2
    # not seen: a lost third reading is a lost passage vote
    ("H 3rd Reading:Failed 20-40-2-0-0", ["passage"]),
    ("S Concur:Passed 28-1-2-0-0", ["passage"]),  # SF 4
    # OPEN-1777: a lost concurrence is not passage (a motion on the other chamber's amendments; 8 of 2026 went to
    # conference); the real texts are in tests/test_wy_failed_concurrence.py
    ("H Concur:Failed 20-40-2-0-0", []),
    # conference committee report
    ("SF0001JC001: H Adopted SF0001JC001: 59-1-2-0-0", ["passage"]),
    ("SF0001JC001: S Adopted SF0001JC001: 28-3-0-0-0", ["passage"]),
    ("S01 - Judiciary:Recommend Do Pass 4-0-1-0-0", ["committee-passage"]),  # SF 7
    ("H02 - Appropriations:Recommend Do Pass 7-0-0-0-0", ["committee-passage"]),  # SF 2
    # SF 5
    ("S10 - Labor:Recommend Amend and Do Pass 5-0-0-0-0", ["committee-passage"]),
    # SF 8
    ("H01 - Judiciary:Recommend Amend and Do Pass 8-0-1-0-0", ["committee-passage"]),
    ("SF0001S2001: Amendment adopted 20-11-0-0-0", []),
    ("SF0001S2002: Amendment failed 2-29-0-0-0", []),
    ("SF0004H2001: Amendment failed 22-38-2-0-0", []),
    ("S Introduced and Referred to S02 - Appropriations 31-0-0-0-0", []),  # SF 2
    ("S Introduced and Referred to S10 - Labor 25-6-0-0-0", []),  # SF 4
    ("S Failed Introduction 0-31-0-0-0", []),  # SF 3
    ("SF0001VT001: Line Item Veto Override 23-6-2-0-0", []),
    ("SF0001VT002: Did Not Override Line Item Veto 34-26-1-1-0", []),
    # HB 10 (2026, not in the sample)
    ("S Motion to Suspend Rules to Resolve into COW & Place at the Top of GF", []),
    # not seen: refusing to concur sends the bill to conference
    ("H Did Not Concur 10-50-2-0-0", []),
    ("H01 - Judiciary:Recommend Do Not Pass 3-6-0-0-0", []),  # not seen
]


@pytest.mark.parametrize("text,expected", WY_CASES)
def test_wy(text, expected):
    assert classify_motion("wy", text) == expected


# OPEN-1795: refusals no longer count, so OPEN-926's yes_is_against list is gone: no NC text is marked.
def test_nc_has_no_yes_is_against_text():
    for text in ("M11 Not Concur", "R2 Ruled Mat'l M11 Not Concur", "Motion 9 To Concur", "Third Reading"):
        assert yes_is_against("nc", text) is False


# OPEN-1082: a Michigan tally on its own history row is labelled from the row before it (bill_action); the
# texts are the real stored ones of the 98 unlabelled 2025-2026 votes.
@pytest.mark.parametrize("prev,text,expected", [
    ("HOUSE SUBSTITUTE (H-1) CONCURRED IN", "ROLL CALL: ROLL CALL # 215 YEAS 23 NAYS 13 EXCUSED 2 NOT VOTING 0", ["passage"]),
    ("HOUSE AMENDMENT(S) TO SENATE SUBSTITUTE (S-2) CONCURRED IN AS AMENDED", "ROLL CALL: ROLL CALL # 301 YEAS 35 NAYS 0", ["passage"]),
    ("Senate substitute (S-3) concurred in", "roll call Roll Call #134 Yeas 105 Nays 0 Excused 0 Not Voting 5", ["passage"]),
    ("Senate substitute (S-4) concurred in as substituted (H-3)", "roll call Roll Call #284 Yeas 30 Nays 6", ["passage"]),
    ("Senate amendment(s) to house amendment(s) concurred in", "roll call Roll Call #316 Yeas 56 Nays 50", ["passage"]),
    ("adopted", "roll call Roll Call #117 Yeas 58 Nays 48 Excused 0 Not Voting 4", ["passage"]),
    ("not adopted", "roll call Roll Call #180 Yeas 70 Nays 30 Excused 0 Not Voting 10", ["passage"]),
    # refusing the other chamber's changes does not decide the bill
    ("Senate substitute (S-1) nonconcurred in", "roll call Roll Call #237 Yeas 21 Nays 10", []),
    ("HOUSE SUBSTITUTE (H-1) NONCONCURRED IN", "ROLL CALL: ROLL CALL # 168 YEAS 20 NAYS 10", []),
    ("RULES SUSPENDED", "ROLL CALL: ROLL CALL # 153 YEAS 36 NAYS 1", []),
    ("read a third time", "roll call Roll Call #5 Yeas 56 Nays 50", []),
    # the row before only matters for a bare roll call
    ("adopted", "Amendment adopted ROLL CALL # 12 YEAS 60 NAYS 40", []),
])
def test_mi_bare_roll_call_takes_its_motion_from_the_row_before(prev, text, expected):
    assert classify_motion("mi", text, prev) == expected
    # without the row before, a bare roll call stays unlabelled (the scraper only passes it for a bare one)
    assert classify_motion("mi", text) == []


@pytest.mark.parametrize("text", [
    "defeated Roll Call #167 Yeas 52 Nays 51 Excused 0 Not Voting 7",
    "not adopted Roll Call #79 Yeas 58 Nays 48 Excused 0 Not Voting 4",
    "not adopted by 2/3 vote Roll Call #170 Yeas 52 Nays 54 Excused 0 Not Voting 4",
])
def test_mi_failed_passage_votes_are_passage(text):
    assert classify_motion("mi", text) == ["passage"]
