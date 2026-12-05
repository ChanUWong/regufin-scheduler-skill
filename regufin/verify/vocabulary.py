"""The two vocabularies, kept apart on purpose (HF-3, D-035).

Layer 1 is the producer's record: `status` is one of MODEL_NOTE §11.4's five outcome codes, a committed
contract from RF-4-001. Layer 2 is this checker's verdict. The two layers now spell infeasibility
*deliberately differently* — the producer says `INFEASIBLE_PROVEN`, the checker says
`INFEASIBILITY_CORROBORATED` — because the words assert different things and the homonym is what made a
consumer unable to tell a claim from a conclusion.

Because the spellings diverged, the two objects are distinguished by a **field this module names**, not by
whether a code string happens to be legal in both vocabularies: an object this checker emits carries
`"layer": "verdict"`. Anything offered to the checker as a verdict without that marker, and anything offered
to it as a result record that carries it, is refused rather than read across the boundary.

This module exists so both sides of the boundary can name the same constants without a cycle: `inputs.py`
(which parses layer 1) and `__init__.py` (which emits layer 2) both import it, and it imports nothing.
"""

# The marker field and its one legal value for a verdict object.
LAYER_FIELD = "layer"
LAYER_VERDICT = "verdict"

VERDICT_CODES = (
    "PASS",
    "INCUMBENT_VERIFIED",
    "FAIL",
    "RECORD_MALFORMED",
    "INFEASIBILITY_CORROBORATED",
    "INFEASIBILITY_ASSERTED_UNPROVEN",
    "TIMEOUT_NO_INCUMBENT",
    "INVALID_INPUT",
)

# Machine-readable cause classes, one per verdict family. A consumer switches on this, not on English.
REASON_CLASSES = {
    "PASS": "accepted_optimal",
    "INCUMBENT_VERIFIED": "accepted_feasible",
    "FAIL": "schedule_violation",
    "RECORD_MALFORMED": "evidence_inconsistent",
    "INFEASIBILITY_CORROBORATED": "infeasibility_proven",
    "INFEASIBILITY_ASSERTED_UNPROVEN": "infeasibility_asserted",
    "TIMEOUT_NO_INCUMBENT": "no_candidate",
    "INVALID_INPUT": "input_unusable",
}


# `FAIL` has a second class, used when the refuted claim was an infeasibility claim rather than a schedule:
# the remedy is "withdraw the claim", not "reschedule", so a consumer must not receive the same class for both.
CLAIM_REFUTED = "claim_refuted"


def is_verdict_word(word) -> bool:
    """True when `word` is a verdict code. Used to refuse a verdict where a producer status belongs."""
    return isinstance(word, str) and word in VERDICT_CODES
