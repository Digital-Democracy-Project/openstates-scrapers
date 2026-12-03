"""OPEN-1247: Ohio's numbered General Assemblies start on the day the Constitution says.

Ohio Constitution Art. II Sec. 8 (codes.ohio.gov, read 2026-12-03): each General Assembly
convenes "on the first Monday of January in the odd-numbered year, or on the succeeding day if
the first Monday of January is a legal holiday". ORC 1.14: New Year's Day is a legal holiday, and
a holiday that falls on a Sunday moves to the next day. So in 2017 and 2023 (January 1 a Sunday)
Monday January 2 was the holiday and the Assembly convened on Tuesday January 3; the legislature's
own Session Journals (legislature.ohio.gov/session/journals/132 and /135) start on those days.

The list is read from the module's source (importing scrapers.oh needs DDP's openstates-core).
"""
import ast
import datetime
import os

import pytest

PATH = os.path.join(os.path.dirname(__file__), "..", "scrapers", "oh", "__init__.py")


def _sessions():
    out = {}
    for node in ast.walk(ast.parse(open(PATH).read())):
        if isinstance(node, ast.Dict):
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            values = dict(zip(keys, node.values))
            ident = values.get("identifier")
            if isinstance(ident, ast.Constant):
                out[ident.value] = {
                    k: v.value for k, v in values.items() if isinstance(v, ast.Constant)
                }
    return out


def _convening_day(year):
    day = datetime.date(year, 1, 1)
    while day.weekday() != 0:  # first Monday of January
        day += datetime.timedelta(days=1)
    # New Year's Day is a holiday; on a Sunday it moves to Monday, which is then the first Monday
    holiday = day == datetime.date(year, 1, 1) or (
        datetime.date(year, 1, 1).weekday() == 6 and day == datetime.date(year, 1, 2)
    )
    return day + datetime.timedelta(days=1) if holiday else day


@pytest.mark.parametrize(
    "identifier,year",
    [
        ("131", 2015),
        ("132", 2017),
        ("133", 2019),
        ("134", 2021),
        ("135", 2023),
        ("136", 2025),
    ],
)
def test_numbered_assembly_starts_on_the_constitutional_day(identifier, year):
    assert _sessions()[identifier]["start_date"] == _convening_day(year).isoformat()


def test_the_two_holiday_years_start_on_january_3():
    assert _convening_day(2017).isoformat() == "2017-01-03"
    assert _convening_day(2023).isoformat() == "2023-01-03"
