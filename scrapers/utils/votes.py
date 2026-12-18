import logging
import re
from collections import defaultdict

from openstates.scrape import VoteEvent

logger = logging.getLogger("openstates")


def safe_lookup(mapping, key, *, what, context=None):
    """Look up `key` in a hardcoded classification `mapping` (a vote-result or vote-choice
    enum sourced from a legislature's own site). These sites don't publish a schema or
    enumerated list of valid values for this kind of field -- new phrasing only turns up by
    encountering it in real data -- so a bare `mapping[key]` crashes the whole scrape the
    first time a legislature uses a string the mapping doesn't have yet (OPEN-306).

    On a miss, logs a clear warning naming `what` and the exact unmapped value instead of
    raising, and returns None so the caller can skip just the affected row (one vote_event, or
    one voter's row within it) rather than losing everything scraped after that point.
    """
    if key in mapping:
        return mapping[key]
    msg = f"Unmapped {what}: {key!r}"
    if context:
        msg += f" ({context})"
    logger.warning(msg)
    return None


def check_counts(vote, raise_error=False):
    expected_counts = defaultdict(int)
    actual_counts = defaultdict(int)

    for item in vote.counts:
        expected_counts[item["option"]] = item["value"]
    for item in vote.votes:
        actual_counts[item["option"]] += 1

    for how in set(expected_counts.keys()) | set(actual_counts.keys()):
        expected = expected_counts[how]
        actual = actual_counts[how]
        if expected != actual:
            names = [v["voter_name"] for v in vote.votes if v["option"] == how]
            msg = f"{vote}: {how} count mismatch, expected={expected} actual={actual} (names: {names})"
            if raise_error:
                raise ValueError(msg)
            else:
                logger.warning(msg)


# OPEN-1749: the words the broker reads as "everyone said yes" when they sit next to "pass"
# (openstates_service.detect_voice_vote_in_motion). A count-only event has no names to say who
# voted, so its text must never carry them.
_VOICE_WORDS_RE = re.compile(
    r"voice[\s-]*vot|unanimous[\s-]*consent|without[\s-]+objection",
    re.IGNORECASE,
)


def count_only_vote(
    bill,
    chamber,
    start_date,
    yes,
    no,
    result,
    *,
    text=None,
    abstain=None,
    other=None,
    committee=False,
    source_key=None,
    identifier=None,
    occurrence=1,
    source_url=None,
    extras=None,
):
    """OPEN-1749: a vote the source publishes with a tally and no member list, as a VoteEvent that
    carries the counts and nothing else. Every state that stores such a vote builds it here so the
    broker's rules (BU's read, 2026-12-18) hold in one place:

    * never tagged `passage` (a passage-tagged event with no voters would win its chamber's slot on
      a scorecard and read "na" for every member): classification is [] or, when `committee` is
      true, ["committee-passage"]; there is no way to ask for anything else;
    * `chamber` is "lower" or "upper" (None / "legislature" would file it where the broker cannot read it);
    * `votes` stays empty and the tally goes in `counts`;
    * `start_date` is required;
    * `motion_text` is never empty: the source's own `text` when it has no voice-vote wording,
      else the neutral "Vote (count only): 30 yes, 9 no";
    * `result` ("pass" or "fail") comes from the source and is required: yes > no is not a
      result (a supermajority vote can fail with more yes than no);
    * `dedupe_key` is the source's own key when given (`source_key`, so a later scrape that adds the
      names replaces this event instead of doubling it), else bill + date + chamber + text +
      counts + occurrence;
    * an all-zero tally is never built (BROKER-891 guards only events with a non-zero printed tally);
    * `extras["ddp_count_only"] = True` marks it for later reads.

    Returns None (and logs why) when a rule cannot be met, so the caller skips just that vote.
    """
    ident = getattr(bill, "identifier", bill)
    if chamber not in ("lower", "upper"):
        logger.warning(
            f"count-only vote on {ident}: chamber {chamber!r} is not lower/upper"
        )
        return None
    if not start_date:
        logger.warning(f"count-only vote on {ident}: no date")
        return None
    if result not in ("pass", "fail"):
        logger.warning(
            f"count-only vote on {ident}: the source gave no pass/fail ({result!r})"
        )
        return None
    if yes is None or no is None:
        logger.warning(f"count-only vote on {ident}: no yes/no counts")
        return None

    if not any((yes, no, abstain, other)):
        # BROKER-891 guards only an event with a non-zero printed tally; an all-zero one prints nothing
        logger.warning(f"count-only vote on {ident}: all counts are zero")
        return None

    neutral = f"Vote (count only): {yes} yes, {no} no"
    if abstain:
        neutral += f", {abstain} abstain"
    motion_text = " ".join(str(text or "").split())
    if not motion_text or _VOICE_WORDS_RE.search(motion_text):
        motion_text = neutral

    vote = VoteEvent(
        bill=bill,
        start_date=start_date,
        chamber=chamber,
        motion_text=motion_text,
        result=result,
        classification=["committee-passage"] if committee else [],
    )
    if identifier:
        vote.identifier = str(identifier)
    vote.set_count("yes", yes)
    vote.set_count("no", no)
    if abstain is not None:
        vote.set_count("abstain", abstain)
    if other is not None:
        vote.set_count("other", other)
    if source_key:
        vote.dedupe_key = str(source_key)[:500]
    else:
        parts = (
            "count-only",
            str(ident).strip(),
            str(start_date),
            chamber,
            motion_text,
            f"{yes}-{no}-{abstain or 0}-{other or 0}",
            str(occurrence),
        )
        vote.dedupe_key = "|".join(parts)[:500]
    vote.extras["ddp_count_only"] = True
    for k, v in (extras or {}).items():
        vote.extras[k] = v
    if source_url:
        vote.add_source(source_url)
    return vote
