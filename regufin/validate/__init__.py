"""Public entry point.

    from regufin.validate import validate_document
    result = validate_document(doc)
    result.accepted            # bool
    result.violations          # list[Violation], each with .rule_id / .path / .reason
    result.rule_ids            # sorted rule ids of BLOCKING findings only
    result.warning_rule_ids    # sorted rule ids of non-blocking findings (e.g. M-BLK-14)
    result.raised_rule_ids     # the union, for coverage reporting
    result.derived             # stage-4 view, or None when the document was rejected

The validator is deterministic and side-effect free.  It performs no I/O, opens no network
connection and reads no clock: the same document always produces the same result.  Nothing is
defaulted and nothing is repaired -- an absent required value is a block naming the field.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from . import checks, derive
from .result import (
    ACCEPTED,
    BLOCK,
    INFEASIBLE,
    INFEASIBLE_PROVEN,
    REJECTED_INPUT,
    ValidationResult,
    Violation,
)

__all__ = [
    "validate_document",
    "validate",
    "validate_input",
    "Validator",
    "ValidationResult",
    "Violation",
]

RULES_IMPLEMENTED = (
    # Agent 2's specification-level conditions carried into the adapter
    "BLK-01", "BLK-02", "BLK-03", "BLK-04", "BLK-05", "BLK-06", "BLK-07", "BLK-08",
    "BLK-09", "BLK-10", "BLK-11", "BLK-12", "BLK-13", "BLK-14", "BLK-16",
    # adapter-local
    "M-BLK-01", "M-BLK-02", "M-BLK-04", "M-BLK-05", "M-BLK-06", "M-BLK-07", "M-BLK-08",
    "M-BLK-09", "M-BLK-10", "M-BLK-11", "M-BLK-12", "M-BLK-13", "M-BLK-14", "M-BLK-15",
    # RF-6A-001 / D-188: the three optional cost leaves (surplus surcharge, internal processing rate,
    # task-level outsourcing price override) — a present one must be well formed, in range and 2 dp.
    # Id minted as M-BLK-17: the earlier budget-provenance id is withdrawn by D-025/D-048 and may not be
    # reinstated, so it is neither used nor named here.
    "M-BLK-17",
)

#: Rule ids that are *not* implemented here, with the reason (see the RF-2-002 report and
#: `docs/INPUT_SCHEMA.md` §7.1, which now declares both so the ids are accountable).
RULES_NOT_IMPLEMENTED = {
    "BLK-15": (
        "ambiguous, conflicting or unquantified instruction -- declared in INPUT_SCHEMA.md §7.1 "
        "as a condition on Agent 2's extraction layer, not on a parsed document (severity BLOCK "
        "*there*).  By definition a document that reached this validator has already resolved "
        "'Thursday' to a date, so re-testing ambiguity here would duplicate Agent 2's layer and "
        "could never fire on a well-typed input.  Named, never raised -- and a test may assert "
        "exactly that."
    ),
    "M-BLK-03": (
        "overtime rate reported as a blended full wage with no stated deduction of the "
        "committed regular portion (INPUT_SCHEMA.md §7 row, declared in §7.1).  Not decidable "
        "from the schema: nothing in the document records the basis of the rate, so the check "
        "would have to inspect prose in _sources.locator.  Named gap, not implemented."
    ),
}


def validate_document(
    doc: Any,
    previous_spec_version: Optional[str] = None,
    reference_date: Optional[str] = None,
) -> ValidationResult:
    """Run stages 1-4 over one parsed document.

    `previous_spec_version` is the last version the adapter consumed, if any; a document
    carrying an older version is flagged rather than silently accepted.
    `reference_date` is accepted for interface symmetry and **unused**: no rule depends on
    today's date, and a validator that silently read the clock would not be reproducible.
    """
    del reference_date
    result, ctx, blocking = checks.run(doc, previous_spec_version=previous_spec_version)

    has_block = any(v.severity == BLOCK for v in result.violations)
    has_infeasible = any(v.severity == INFEASIBLE for v in result.violations)

    if blocking:
        result.accepted = False
        if has_block:
            result.classification = REJECTED_INPUT
        elif has_infeasible:
            result.classification = INFEASIBLE_PROVEN
        else:
            result.classification = REJECTED_INPUT
        result.derived = None
        return result

    derived = derive.build(ctx)
    if derived is None:
        # The window or calendar never became usable; stage 1 should have blocked, but
        # guard anyway rather than returning a half-built view.
        result.accepted = False
        result.classification = REJECTED_INPUT
        result.derived = None
        return result

    result.stages_run.append(4)
    result.accepted = True
    result.classification = ACCEPTED
    result.derived = derived
    return result


#: Alias kept so a caller may spell it either way.
validate = validate_document
validate_input = validate_document


class Validator:
    """Thin callable wrapper, for callers that prefer an object."""

    def __init__(self, previous_spec_version: Optional[str] = None) -> None:
        self.previous_spec_version = previous_spec_version

    def __call__(self, doc: Any) -> ValidationResult:
        return validate_document(doc, previous_spec_version=self.previous_spec_version)

    def validate(self, doc: Any) -> ValidationResult:
        return self(doc)

    @staticmethod
    def rules() -> Dict[str, Any]:
        return {
            "implemented": list(RULES_IMPLEMENTED),
            "not_implemented": dict(RULES_NOT_IMPLEMENTED),
        }
