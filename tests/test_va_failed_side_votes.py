"""OPEN-1385: the "va" block of config/motion_classification.yaml keeps three failed Senate side votes out of passage.

Ramon, 2026-12-08: HB 19, SB 342 and SB 764 failed votes are not bill-passage votes ("No, none of them"). The rows are the
real stored texts (Mac replica, 2026-12-07). The passage rows below them are neighbours the va block must keep labelling.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scrapers"))

import pytest  # noqa: E402

from classify_motion import classify_motion  # noqa: E402


@pytest.mark.parametrize(
    "text",
    [
        "Recede from Senate substitute defeated by Senate (18-Y 22-N 0-A)",  # HB 19, 2026-03-06
        "Senate rejected Governor's recommendation (10-Y 29-N 0-A)",  # SB 342, 2026-04-22
        "Motion to pass in enrolled form rejected (9-Y 28-N 0-A)",  # SB 764, 2026-04-22
    ],
)
def test_the_three_failed_side_votes_are_not_passage(text):
    assert classify_motion("va", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "Conference report agreed to by Senate (27-Y 11-N 0-A)",
        "Passed House with amendment (65-Y 34-N 0-A)",
        "Read third time and passed Senate (37-Y 2-N 0-A)",
    ],
)
def test_neighbouring_passage_wordings_are_unchanged(text):
    assert classify_motion("va", text) == ["passage"]


@pytest.mark.parametrize(
    "text",
    [
        "Senate substitute rejected by House (2-Y 94-N 0-A)",  # HB 19 03-04
        "House Amendment rejected by Senate (0-Y 40-N 0-A)",  # SB 764 03-10
        "Senate concurred in Governor's recommendation (30-Y 10-N 0-A)",
    ],
)
def test_votes_on_the_other_houses_changes_and_the_governors_recommendations_are_no_longer_passage(text):
    """OPEN-1832 (Ramon, 2026-12-27): these three wordings were passage until the 12-11 rules were applied to Virginia."""
    assert classify_motion("va", text) == []


def test_the_rule_is_written_down_in_the_va_block():
    """The labels above are empty either way (nothing labels these texts passage today); this fails if a pattern is removed."""
    import re

    import yaml

    with open(
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "scrapers",
            "config",
            "motion_classification.yaml",
        )
    ) as f:
        config = yaml.safe_load(f)
    patterns = (config.get("jurisdictions") or config)["va"]["not_passage"]
    for text in (
        "recede from senate substitute defeated by senate (18-y 22-n 0-a)",
        "senate rejected governor's recommendation (10-y 29-n 0-a)",
        "motion to pass in enrolled form rejected (9-y 28-n 0-a)",
    ):
        assert any(re.search(p, text) for p in patterns), text


@pytest.mark.parametrize(
    "text",
    [
        "recede from house substitute defeated by house (1-y 2-n 0-a)",  # other chamber: not decided
        "recede from senate amendment defeated by senate (1-y 2-n 0-a)",  # other object: not decided
        "recede from senate substitute agreed to by senate (22-y 18-n 0-a)",  # other outcome
        "house rejected governor's recommendation (1-y 2-n 0-a)",
        "senate rejected governor's amendment (1-y 2-n 0-a)",
        "senate rejected governor (1-y 2-n 0-a)",
        "motion to pass in enrolled form defeated (1-y 2-n 0-a)",
    ],
)
def test_the_new_patterns_do_not_reach_other_wordings(text):
    import re

    import yaml

    with open(
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "scrapers",
            "config",
            "motion_classification.yaml",
        )
    ) as f:
        config = yaml.safe_load(f)
    ours = [
        p
        for p in (config.get("jurisdictions") or config)["va"]["not_passage"]
        if "enrolled form" in p or "recede" in p or "governor" in p
    ]
    assert len(ours) == 3
    assert not any(re.search(p, text) for p in ours), text
