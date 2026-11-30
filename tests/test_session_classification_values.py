"""OPEN-1042: every session in every state's list is "primary" or "special", the two values core knows.

Texas listed its 88th and 89th regular sessions as "regular". Core's session classification choices are
primary and special (openstates/data/common.py SESSION_CLASSIFICATION_CHOICES), and nothing in the scrape
path rejects another value: the jurisdiction schema names the session key "type", not "classification", the
importer copies the dict onto the stored session as it is, and Django does not enforce a field's choices on
save. So a wrong word is stored as it is and only misleads whatever reads primary versus special later.

The lists are read from each state package's source (not imported, as in test_session_classification.py).
An entry with no classification at all is outside this test (11 states leave it blank; OPEN-557 fills them
state by state).
"""
import ast
import glob
import os

import pytest

SCRAPERS = os.path.join(os.path.dirname(__file__), "..", "scrapers")
CORE_VALUES = {"primary", "special"}


def session_entries(path):
    """(identifier, classification) of every dict in the file that has both keys as plain strings."""
    with open(path) as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            fields = {
                k.value: v.value
                for k, v in zip(node.keys, node.values)
                if isinstance(k, ast.Constant)
                and isinstance(v, ast.Constant)
                and isinstance(k.value, str)
            }
            if "identifier" in fields and "classification" in fields:
                yield fields["identifier"], fields["classification"]


STATE_FILES = sorted(glob.glob(os.path.join(SCRAPERS, "*", "__init__.py")))


def test_the_scan_finds_the_sessions_it_is_meant_to_check():
    entries = [e for path in STATE_FILES for e in session_entries(path)]
    # a scan that read nothing would pass everything
    assert len(entries) > 500
    assert {c for _, c in entries} == CORE_VALUES


@pytest.mark.parametrize("path", STATE_FILES, ids=lambda p: p.split(os.sep)[-2])
def test_every_classified_session_uses_a_value_core_knows(path):
    wrong = [(i, c) for i, c in session_entries(path) if c not in CORE_VALUES]
    assert not wrong


def test_texas_88_and_89_are_primary():
    got = dict(session_entries(os.path.join(SCRAPERS, "tx", "__init__.py")))
    assert got["88"] == got["89R"] == got["86"] == "primary"
