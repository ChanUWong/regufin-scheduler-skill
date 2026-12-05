"""Structured validation result types.

Every rejection carries a **rule id** so that an independent test can assert on the rule
rather than on an exception type.  A violation has exactly one primary `rule_id`; where a
second published identifier also describes the same trigger, it is carried in `also` so the
union is available (`ValidationResult.rule_ids`) without duplicating the finding.

Severity vocabulary (deliberately not one bucket):

  ``block``        the document is not a usable specification -- the run must not start.
  ``infeasible``   the document is well formed but provably infeasible *before* any model
                   exists (M-BLK-06 ready > deadline; BLK-07 one-day fit; M-BLK-07 no
                   eligible employee).  This is a business finding, not an input defect.
  ``inadmissible`` something was silently removed (M-BLK-14 unrecorded approval): the run
                   continues, the affected route is excluded, and a warning is emitted.

Only ``block`` and ``infeasible`` make ``accepted`` false.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

BLOCK = "block"
INFEASIBLE = "infeasible"
INADMISSIBLE = "inadmissible"

ACCEPTED = "ACCEPTED"
REJECTED_INPUT = "REJECTED_INPUT"
INFEASIBLE_PROVEN = "INFEASIBLE_PROVEN"


@dataclass
class Violation:
    """One finding, attributed to one rule id."""

    rule_id: str
    stage: int
    path: str
    reason: str
    severity: str = BLOCK
    also: Tuple[str, ...] = ()
    detail: Dict[str, Any] = field(default_factory=dict)

    @property
    def rule_ids(self) -> Tuple[str, ...]:
        return (self.rule_id,) + tuple(self.also)

    def to_dict(self) -> Dict[str, Any]:
        out = {
            "rule_id": self.rule_id,
            "stage": self.stage,
            "path": self.path,
            "reason": self.reason,
            "severity": self.severity,
        }
        if self.also:
            out["also"] = list(self.also)
        if self.detail:
            out["detail"] = self.detail
        return out

    def __str__(self) -> str:  # pragma: no cover - display only
        also = (" / " + ", ".join(self.also)) if self.also else ""
        return "[%s%s] %s: %s" % (self.rule_id, also, self.path, self.reason)


@dataclass
class ValidationResult:
    """What the validator returns: accepted or not, plus every finding."""

    accepted: bool = False
    classification: str = REJECTED_INPUT
    violations: List[Violation] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    derived: Optional[Dict[str, Any]] = None
    stages_run: List[int] = field(default_factory=list)

    # -- conveniences the tests may reasonably reach for ---------------------
    @property
    def ok(self) -> bool:
        return self.accepted

    @property
    def is_valid(self) -> bool:
        return self.accepted

    @property
    def errors(self) -> List[Violation]:
        return self.violations

    @property
    def rule_ids(self) -> List[str]:
        """Rule ids carried by **blocking** findings (violations) only."""
        ids = set()
        for v in self.violations:
            ids.update(v.rule_ids)
        return sorted(ids)

    @property
    def warning_rule_ids(self) -> List[str]:
        """Rule ids carried by non-blocking findings (warnings), e.g. `M-BLK-14` exclusions.

        Kept separate from `rule_ids` on purpose: a reader must be able to tell a rule that
        *refused* the input from a rule that only *disclosed* something and let the run
        continue (VD-09 / D-024.2).
        """
        ids = set()
        for w in self.warnings:
            rid = w.get("rule_id")
            if rid:
                ids.add(rid)
        return sorted(ids)

    @property
    def raised_rule_ids(self) -> List[str]:
        """Every rule id this run raised, in either channel (coverage reporting)."""
        return sorted(set(self.rule_ids) | set(self.warning_rule_ids))

    def has(self, rule_id: str) -> bool:
        return rule_id in self.rule_ids

    def by_stage(self, stage: int) -> List[Violation]:
        return [v for v in self.violations if v.stage == stage]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "accepted": self.accepted,
            "classification": self.classification,
            "stages_run": self.stages_run,
            "violation_count": len(self.violations),
            "violations": [v.to_dict() for v in self.violations],
            "rule_ids": self.rule_ids,
            "warning_rule_ids": self.warning_rule_ids,
            "warnings": self.warnings,
            "derived": self.derived,
        }
