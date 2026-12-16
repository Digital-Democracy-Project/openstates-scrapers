"""Tests for OPEN-1739: the Rhode Island people scraper reads the roster workbooks.

tests/fixtures/ri_open1739/ holds the two real files, saved 2026-12-16 from
webserver.rilegislature.gov/HVotes/representatives.xlsx (House, .xlsx; seat 31 is printed
"vacant") and webserver.rilegislature.gov/SVotes/senators.xls (Senate, old .xls). The old member
lists (the .asp pages) answer 404 and the SiteAssets Excel files are from 2024.
"""
import importlib.util
import os
import types
from collections import Counter

# loaded by path: other tests put scrapers/ on sys.path, where a different package is also named "ri"
_spec = importlib.util.spec_from_file_location(
    "ri_people_next",
    os.path.join(os.path.dirname(__file__), "..", "scrapers_next", "ri", "people.py"),
)
ri_people = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ri_people)
AssemblyList, SenList = ri_people.AssemblyList, ri_people.SenList

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "ri_open1739")


def read(page_class, filename):
    page = page_class()
    with open(os.path.join(FIXTURES, filename), "rb") as f:
        page.response = types.SimpleNamespace(content=f.read())
    page.postprocess_response()
    return list(page.process_page())


def test_house_roster_xlsx():
    people = read(AssemblyList, "representatives.xlsx")
    assert len(people) == 74  # 75 seats, seat 31 vacant
    assert {p.chamber for p in people} == {"lower"}
    by_district = {p.district: p for p in people}
    assert "31" not in by_district
    assert sorted(by_district, key=int) == [str(i) for i in range(1, 76) if i != 31]
    first = by_district["1"]
    assert first.name == "Edith H. Ajello"
    assert first.party == "Democratic"
    assert first.email == "rep-ajello@rilegislature.gov"
    assert first.extras["City/Town Represented"] == "Providence"
    assert first.sources[0].url.endswith("/HVotes/representatives.xlsx")
    assert Counter(p.party for p in people) == {
        "Democratic": 63,
        "Republican": 10,
        "Independent": 1,
    }
    # a suffix is kept as the workbook prints it, as the old HTML-list reader did
    assert by_district["22"].name == "Joseph J. Solomon, Jr."
    assert by_district["26"].name == "Earl A. Read, III"


def test_senate_roster_xls():
    people = read(SenList, "senators.xls")
    assert len(people) == 38
    assert {p.chamber for p in people} == {"upper"}
    by_district = {p.district: p for p in people}
    assert sorted(by_district, key=int) == [str(i) for i in range(1, 39)]
    second = by_district["2"]
    assert second.name == "Ana B. Quezada"
    assert second.party == "Democratic"
    assert second.email == "sen-quezada@rilegislature.gov"
    assert not any(p.name.startswith("Senator") for p in people)
    assert Counter(p.party for p in people) == {"Democratic": 34, "Republican": 4}
    assert by_district["10"].name == "Walter S. Felag Jr."
