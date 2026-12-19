import logging
import re
import yaml
from pathlib import Path

logger = logging.getLogger(__name__)

_config = yaml.safe_load(
    (Path(__file__).parent / "config" / "motion_classification.yaml").read_text()
)

_PREPROCESSORS = {
    "strip_sequence_number": lambda t: re.sub(r"\s*\(#\d+\)\s*$", "", t),
}

# Exact jurisdiction keys expected by scrapers — asserted in the test suite.
KNOWN_JURISDICTIONS = frozenset(_config["jurisdictions"].keys())


def _normalise(jurisdiction: str, cfg: dict, motion_text: str) -> str:
    t = (motion_text or "").strip().lower()
    if preprocess := cfg.get("preprocess"):
        preprocessor = _PREPROCESSORS.get(preprocess)
        if preprocessor is None:
            raise ValueError(
                f"classify_motion: unknown preprocessor {preprocess!r} for jurisdiction {jurisdiction!r}"
            )
        t = preprocessor(t)
    return t


def needs_two_thirds(jurisdiction: str, motion_text: str) -> bool:
    """True when the motion needs two thirds of those present and voting.

    OPEN-561: a veto override, a suspension of the rules or an emergency preamble can win a
    majority and still fail, so its pass/fail cannot be yeas > nays. Patterns are the
    jurisdiction's `two_thirds` list in config/motion_classification.yaml; a jurisdiction
    without one returns False.
    """
    cfg = _config["jurisdictions"].get(jurisdiction)
    if not cfg or not cfg.get("two_thirds"):
        return False
    t = _normalise(jurisdiction, cfg, motion_text)
    return any(re.search(p, t) for p in cfg["two_thirds"])


def yes_is_against(jurisdiction: str, motion_text: str) -> bool:
    """True when a YES on the motion is a vote against the bill.

    BROKER-564: accepting Maine's "Ought Not to Pass" committee report is passage (it
    decides the bill), but a YES on it opposes the bill (Ramon, OPEN-698). Patterns are the
    jurisdiction's `yes_is_against` list in config/motion_classification.yaml; a
    jurisdiction without one returns False.
    """
    cfg = _config["jurisdictions"].get(jurisdiction)
    if not cfg or not cfg.get("yes_is_against"):
        return False
    t = _normalise(jurisdiction, cfg, motion_text)
    return any(re.search(p, t) for p in cfg["yes_is_against"])


def is_lost_motion(jurisdiction: str, motion_text: str) -> bool:
    """True when the motion's wording says the vote LOST although the source reports it as passed.

    OPEN-1754: Ohio's "Objection of the Governor sustained" is a failed veto-override vote (the veto
    stands), recorded by the API with the result "Passed". Patterns are the jurisdiction's
    `lost_motion` list in config/motion_classification.yaml; a jurisdiction without one returns False.
    """
    cfg = _config["jurisdictions"].get(jurisdiction)
    if not cfg or not cfg.get("lost_motion"):
        return False
    t = _normalise(jurisdiction, cfg, motion_text)
    return any(re.search(p, t) for p in cfg["lost_motion"])


def classify_motion(
    jurisdiction: str,
    motion_text: str,
    bill_action: str = None,
    tally_action: str = None,
    count_action: str = None,
    rescinded_action: str = None,
    concurrence_counts: bool = False,
    concurrence_action: str = None,
) -> list:
    """Return an OpenStates motion_classification list for a vote event.

    Args:
        jurisdiction: Two-letter key matching a jurisdictions entry in
                      config/motion_classification.yaml (e.g. "us", "az").
        motion_text:  The raw motion text from the legislature source.
        bill_action:  Optional secondary field used by Virginia to distinguish
                      committee-passage from floor-passage via the
                      LegislationActionDescription field. Vermont (OPEN-1393) passes
                      the action just before the roll call, for a conference report.
        tally_action: Optional (California, OPEN-1595): the bill's same-day action whose own
                      vote count equals this roll call's, found by the scraper; None when no
                      action has the same count. Patterns under tally_action.passage are
                      matched on "<action>: <motion>", before not_passage.
        count_action: Optional (California, OPEN-1593): the bill's same-day passage action whose
                      vote count equals this roll call's (any, not only after a reconsideration);
                      None when no action has the same count. Patterns under count_action.passage
                      are matched on "<action>: <motion>", before not_passage.
        rescinded_action: Optional (California, OPEN-1621): the bill's LATER action that undid this
                      chamber's floor passage; None when there is none. When it matches a
                      rescinded_action pattern, a "passage" result becomes [] (the chamber has
                      no standing passage vote).
        concurrence_counts: Optional (California, OPEN-1668): True only when the scraper has
                      found the vote passed AND the measure is a bill (AB/SB). Patterns under
                      the jurisdiction's `concurrence.passage` list (a floor concurrence) are
                      then matched before not_passage. The motion text does not say whether
                      the vote passed, so a failed concurrence, or any resolution's, never
                      gets it and stays under not_passage.
        concurrence_action: Optional (California, OPEN-1693): the bill's same-day, same-chamber
                      "amendments concurred in." action, passed only for a PASSED vote on an AB/SB.
                      Patterns under the jurisdiction's `concurrence_action.passage` list match
                      "<action>: <motion>" (a "Special Consent" or "W/O REF. TO FILE" concurrence).

    Returns:
        A list such as ["passage"], ["committee-passage"], or [].
        Unknown jurisdictions log a warning and return [].
    """
    result = _classify_motion(
        jurisdiction,
        motion_text,
        bill_action,
        tally_action,
        count_action,
        concurrence_counts,
        concurrence_action,
    )
    cfg = _config["jurisdictions"].get(jurisdiction) or {}
    if rescinded_action and "passage" in result:
        a = rescinded_action.strip().lower()
        if any(re.search(p, a) for p in cfg.get("rescinded_action", [])):
            return []
    return result


def _classify_motion(
    jurisdiction,
    motion_text,
    bill_action,
    tally_action,
    count_action,
    concurrence_counts=False,
    concurrence_action=None,
) -> list:
    cfg = _config["jurisdictions"].get(jurisdiction)
    if cfg is None:
        logger.warning(
            "classify_motion: unknown jurisdiction %r — returning []", jurisdiction
        )
        return []

    t = _normalise(jurisdiction, cfg, motion_text)

    if bill_action and (ba_cfg := cfg.get("bill_action")):
        a = bill_action.strip().lower()
        if any(re.search(p, a) for p in ba_cfg.get("committee_passage", [])):
            return ["committee-passage"]
        # OPEN-1393: patterns on "<bill action>: <motion>" for a motion whose own text cannot say what it
        # decides; checked before not_passage, so one can win back a text that not_passage would drop
        if any(re.search(p, f"{a}: {t}") for p in ba_cfg.get("passage", [])):
            return ["passage"]

    if tally_action and (ta_cfg := cfg.get("tally_action")):
        a = tally_action.strip().lower()
        if any(re.search(p, f"{a}: {t}") for p in ta_cfg.get("passage", [])):
            return ["passage"]

    if count_action and (ca_cfg := cfg.get("count_action")):
        a = count_action.strip().lower()
        if any(re.search(p, f"{a}: {t}") for p in ca_cfg.get("passage", [])):
            return ["passage"]

    if concurrence_counts and (cc_cfg := cfg.get("concurrence")):
        if any(re.search(p, t) for p in cc_cfg.get("passage", [])):
            return ["passage"]

    if concurrence_action and (cca_cfg := cfg.get("concurrence_action")):
        a = concurrence_action.strip().lower()
        if any(re.search(p, f"{a}: {t}") for p in cca_cfg.get("passage", [])):
            return ["passage"]

    if any(re.search(p, t) for p in cfg.get("not_passage", [])):
        return []

    if any(re.search(p, t) for p in cfg.get("committee_passage", [])):
        return ["committee-passage"]

    if any(re.search(p, t) for p in cfg.get("passage", [])):
        return ["passage"]

    return ["passage"] if cfg.get("default") == "passage" else []
