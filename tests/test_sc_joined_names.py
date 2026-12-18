"""OPEN-1469: South Carolina roll-call names that the column cut leaves joined.

A long name ("Henderson-Myers,, Rosalyn D., Ph.D.") fills its column and leaves ONE space before the next column; when no other
line of the page shows a third column start, the cut keeps both names in one voter string. The two PDFs are the real saved
roll calls (public documents): S 238 House 2026-05-06 and H 3927 House 2025-04-02.
"""
import os
import re
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

from sc import bills  # noqa: E402
from sc.bills import SCBillScraper, split_columns, split_joined_names  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "sc_open1469")
S238 = os.path.join(FIX, "s238_house_20260506.pdf")
H3927 = os.path.join(FIX, "h3927_house_20250402.pdf")


class FakeVote:
    def __init__(self):
        self.rows = []

    def yes(self, name):
        self.rows.append(("yes", name))

    def no(self, name):
        self.rows.append(("no", name))

    def vote(self, option, voter):
        self.rows.append((option, voter))


def rollcall(pdf, tmp_path):
    s = SCBillScraper.__new__(SCBillScraper)

    def urlretrieve(url):
        path = str(tmp_path / "rc.pdf")
        shutil.copy(pdf, path)  # scrape_rollcall removes the file it is given
        return path, None

    s.urlretrieve = urlretrieve
    vote = FakeVote()
    s.scrape_rollcall(vote, "https://example/rc.pdf")
    return vote.rows


def old_split_columns(pages):
    """The splitter as it was before OPEN-1469 (copied, for the old-vs-new comparison)."""
    for lines in pages:
        offsets = sorted(
            {
                match.start()
                for line in lines
                for match in re.finditer(r"(?:^|(?<=\s{2}))\S", line)
            }
        )
        for line in lines:
            for start, end in zip(offsets, offsets[1:] + [len(line)]):
                name = line[start:end].strip()
                if name:
                    yield name


def test_s238_not_voting_line_is_four_names_not_three(tmp_path):
    rows = rollcall(S238, tmp_path)
    for name in (
        "Bannister, Bruce W.",
        "Henderson-Myers,, Rosalyn D., Ph.D.",
        "Jones, Wendell K.",
        "Montgomery, W. Scott, IV",
        "Moore, JA",
    ):
        assert ("excused", name) in rows
    assert not [r for r in rows if "Ph.D. Jones" in r[1]]


def test_h3927_rose_line_is_split(tmp_path):
    rows = rollcall(H3927, tmp_path)
    assert ("excused", "Henderson-Myers,, Rosalyn D., Ph.D.") in rows
    assert ("excused", "Rose, Seth") in rows
    assert not [r for r in rows if "Ph.D. Rose" in r[1]]


@pytest.mark.parametrize("pdf", [S238, H3927])
def test_only_the_intended_lines_differ_from_the_old_splitter(pdf, tmp_path):
    new_rows = rollcall(pdf, tmp_path)
    # run the old splitter through the same reader
    original = bills.split_columns
    try:
        bills.split_columns = old_split_columns
        old_rows = rollcall(pdf, tmp_path)
    finally:
        bills.split_columns = original
    # the old rows with the one merged row replaced by its two names, in place
    expected = []
    for option, name in old_rows:
        if "Ph.D. " in name:
            first, _, second = name.partition("Ph.D. ")
            expected += [(option, first + "Ph.D."), (option, second)]
        else:
            expected.append((option, name))
    assert new_rows == expected
    assert len(new_rows) == len(old_rows) + 1


@pytest.mark.parametrize(
    "text",
    [
        "Montgomery, W. Scott, IV",
        "Brittain, T. Case, Jr.",
        "Smith, G. Murrell, Jr.",
        "McCravy, John R., III",
        "Henderson-Myers,, Rosalyn D., Ph.D.",
        "Moore, JA",
        "Bannister, Bruce W.",
        "Van Der Meer, Anna",
        "O'Neal, Jr Tim",
        "",
    ],
)
def test_a_single_name_is_never_split(text):
    assert list(split_joined_names(text)) == [text]


def test_a_suffix_in_the_middle_of_a_column_followed_by_two_spaces_stays_two_columns():
    lines = [
        "Montgomery, W. Scott, IV   Moore, JA",
        "Brittain, T. Case, Jr.     Smith, John",
    ]
    assert list(split_columns([lines])) == [
        "Montgomery, W. Scott, IV",
        "Moore, JA",
        "Brittain, T. Case, Jr.",
        "Smith, John",
    ]


@pytest.mark.parametrize(
    "joined, names",
    [
        ("Smith, Al, Jr. Jones, Bo", ["Smith, Al, Jr.", "Jones, Bo"]),
        ("Smith, Al, III Van Dyke, Bo", ["Smith, Al, III", "Van Dyke, Bo"]),
        (
            "A, B, Sr. C, D, IV E-F,, G, Ph.D. H, I",
            ["A, B, Sr.", "C, D, IV", "E-F,, G, Ph.D.", "H, I"],
        ),
    ],
)
def test_two_names_joined_by_one_space_after_a_suffix_are_split(joined, names):
    assert list(split_joined_names(joined)) == names


def test_a_suffix_followed_by_something_that_is_not_a_name_start_is_kept():
    # no comma after the next token: not a "Surname," start
    assert list(split_joined_names("Smith, Al, Jr. Jones Bo")) == [
        "Smith, Al, Jr. Jones Bo"
    ]
    # lower-case follower
    assert list(split_joined_names("Smith, Al, Jr. and, more")) == [
        "Smith, Al, Jr. and, more"
    ]
