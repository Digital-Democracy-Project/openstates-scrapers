"""OPEN-1545: Alabama's scraper reads ALISON's new GraphQL shapes (the site's 12-2026 schema).

The replies are the saved real 2026RS replies (tests/fixtures/al_2026rs) rewritten into the shapes the
ALISON front end's own queries ask for (instruments / instrument / instrumentHistory); the rewriting
keeps every value. No test makes a live call."""
import json
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from test_al_votes import (  # noqa: E402
    histories,
    load,
    make_bill,
    make_scraper,
)
from openstates.scrape import Bill, VoteEvent  # noqa: E402


def scraped_list(mutate=None):
    scraper = make_scraper()
    page = json.loads(load("list_page0_B_HB2_only.json"))
    if mutate:
        mutate(page["data"]["instruments"]["data"][0])
    body = json.dumps(page).encode()
    empty = b'{"data": {"instruments": {"count": 0, "data": []}}}'
    served = scraper.post

    def post(url, headers=None, json=None, **kw):
        if "limit" not in json["variables"]:
            return served(url, headers=headers, json=json, **kw)
        return mock.Mock(content=body if json["variables"]["offset"] == 0 else empty)

    scraper.post = post
    scraper.warning = mock.Mock()
    return list(scraper.scrape_bill_type("2026rs", "B", 0, 50)), scraper


def test_sponsor_object_is_stored_as_the_short_name():
    # the stored sponsors are ALISON's short names ("Elliott (C)", "Allen (G)"), not honorific full names
    out, _ = scraped_list(
        lambda row: row["sponsor"].update(
            lastNameFirstInitial="Allen (G)",
            honorificFullName="Representative Gary Allen",
        )
    )
    (sponsorship,) = out[-1].sponsorships
    assert sponsorship["name"] == "Allen (G)"
    assert sponsorship["primary"] is True


def test_bill_without_a_sponsor_is_kept_with_no_sponsorship():
    # OPEN-1733: ALISON lists the House's SPECIAL ORDER CALENDAR resolutions with `sponsor: null`
    for sponsor in (None, {}, {"lastNameFirstInitial": "  "}):
        out, scraper = scraped_list(
            lambda row: row.update(
                sponsor=sponsor,
                subject="SPECIAL ORDER CALENDAR",
                currentStatus="Passed by House of Origin",
            )
        )
        (bill,) = [o for o in out if isinstance(o, Bill)]
        assert bill.identifier == "HB2"
        assert bill.sponsorships == []
        assert bill.actions  # the history is still read
        assert bill.versions
        assert scraper.sponsorless == 1
        assert not [
            c for c in scraper.warning.call_args_list if "No sponsors" in c.args[0]
        ]


def test_scrape_logs_one_count_of_sponsorless_bills():
    scraper = make_scraper()
    scraper.jurisdiction = mock.Mock()
    scraper.jurisdiction.get_scraper_ids.return_value = {
        "session_year": "2026",
        "session_type": "2026 Regular Session",
    }
    scraper.info = mock.Mock()

    def one_bill(session, bill_type, offset, limit):
        scraper.count += 1
        scraper.sponsorless += 2
        return iter(())

    scraper.scrape_bill_type = one_bill
    list(scraper.scrape("2026rs"))
    scraper.info.assert_called_once_with(
        "4 bills have no sponsor in ALISON, stored without one"
    )
    # the same scraper object scraping again reports its own count, not a running total
    scraper.info.reset_mock()
    list(scraper.scrape("2026rs"))
    scraper.info.assert_called_once_with(
        "4 bills have no sponsor in ALISON, stored without one"
    )


def test_bill_with_a_sponsor_is_unchanged():
    out, scraper = scraped_list()
    (sponsorship,) = out[-1].sponsorships
    assert sponsorship["name"] and sponsorship["primary"] is True
    assert scraper.sponsorless == 0


def test_list_row_still_supplies_the_version_files_and_the_site_id():
    out, _ = scraped_list()
    bill = out[-1]
    files = {v["note"]: v["links"][0]["url"] for v in bill.versions}
    for note, suffix in (
        ("Introduced", "int"),
        ("Engrossed", "eng"),
        ("Enrolled", "enr"),
    ):
        assert files[note].endswith(f"HB2-{suffix}.pdf")
    assert bill.extras["AL_BILL_ID"] == "22163531"


def test_empty_title_falls_back_to_the_subject():
    out, _ = scraped_list(lambda row: row.update(shortTitle=" "))
    assert out[-1].title == "Government Administration"


def test_history_rows_get_their_session_for_the_roll_call_query():
    # the new history rows carry no sessionAbbreviation; the roll-call query needs it
    scraper = make_scraper()
    bill = Bill("HB2", "2026rs", "A title", chamber="lower", classification="bill")
    rows = scraper.scrape_rest(
        bill,
        {
            "instrumentNbr": "HB2",
            "sessionAbbreviation": "2026RS",
            "prefiledDate": None,
            "body": "House",
        },
    )
    assert rows and all(r["sessionAbbreviation"] == "2026RS" for r in rows)
    votes = [v for v in scraper.scrape_votes(bill, rows) if isinstance(v, VoteEvent)]
    assert len(votes) == 6
    assert {v.dedupe_key.split("#")[0] for v in votes} == {"2026RS"}


def test_a_bill_whose_detail_has_no_instrument_adds_no_history():
    scraper = make_scraper()
    scraper.post = lambda *a, **k: mock.Mock(content=b'{"data": {"instrument": null}}')
    bill = Bill("HB2", "2026rs", "A title", chamber="lower", classification="bill")
    assert (
        scraper.scrape_rest(
            bill, {"instrumentNbr": "HB2", "sessionAbbreviation": "2026RS"}
        )
        == []
    )


def test_voters_are_stored_by_full_name_with_the_short_name_as_fallback():
    scraper = make_scraper()
    row = [r for r in histories("HB2") if r["rollCallNbr"] == 536][0]
    members = [
        {
            "vote": "Y",
            "member": {
                "fullName": "Barbara Drummond",
                "lastNameFirstInitial": "Drummond",
            },
        },
        {
            "vote": "N",
            "member": {"fullName": None, "lastNameFirstInitial": "Allen (G)"},
        },
    ]
    reply = {"yeas": 1, "nays": 1, "abstains": 0, "passes": 0, "votes": members}
    scraper.post = lambda *a, **k: mock.Mock(
        content=json.dumps(
            {"data": {"instrumentHistory": {"voteSummary": reply}}}
        ).encode()
    )
    with mock.patch.object(scraper, "warning") as warning:
        (vote,) = scraper.scrape_votes(make_bill("HB2"), [row])
    assert "1 member(s) have no fullName" in warning.call_args[0][0]
    assert sorted((v["option"], v["voter_name"]) for v in vote.votes) == [
        ("no", "Allen (G)"),
        ("yes", "Barbara Drummond"),
    ]


def test_saved_roll_call_lists_every_member_by_full_name():
    scraper = make_scraper()
    row = [r for r in histories("HB2") if r["rollCallNbr"] == 536][0]
    (vote,) = scraper.scrape_votes(make_bill("HB2"), [row])
    names = {v["voter_name"] for v in vote.votes}
    assert len(vote.votes) > 90 and all(" " in n for n in names)


def test_fiscal_notes_are_documents_of_the_bill():
    scraper = make_scraper()
    bill = Bill("HB2", "2026rs", "A title", chamber="lower", classification="bill")
    scraper.scrape_rest(
        bill,
        {
            "instrumentNbr": "HB2",
            "sessionAbbreviation": "2026RS",
            "prefiledDate": None,
            "body": "House",
        },
    )
    notes = {d["note"] for d in bill.documents}
    assert {"Fiscal Note: Enacted", "Fiscal Note: Introduced"} <= notes


def test_list_request_names_the_session_the_way_the_site_does():
    # scrape() sets session_type from Alabama.get_scraper_ids; the site's list filters on that name
    from al import Alabama

    for session, name in (
        ("2026rs", "2026 Regular Session"),
        ("2023s1", "2023 First Special Session"),
    ):
        scraper = make_scraper()
        scraper.session_identifier = session
        scraper.session_type = Alabama().get_scraper_ids(session)["session_type"]
        sent = []

        def post(url, headers=None, json=None, **kw):
            sent.append(json)
            return mock.Mock(
                content=b'{"data": {"instruments": {"count": 0, "data": []}}}'
            )

        scraper.post = post
        list(scraper.scrape_bill_type(session, "R", 0, 50))
        assert sent[0]["variables"]["where"] == {"sessionName": {"in": [name]}}
        assert sent[0]["variables"]["instrumentType"] == "R"
