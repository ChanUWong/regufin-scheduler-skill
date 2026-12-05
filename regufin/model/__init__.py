"""`src/regufin/model/` -- the trusted adapter and the COPT scheduling engine (Agent 1, D-021).

Pipeline, with exactly one door in:

    confirmed scheduling spec  ->  adapter.adapt  ->  AdaptedSpec  ->  optimizer.solve  ->  SolveResult
                              (validates; refuses unless ACCEPTED)

`adapt` calls the validator in `src/regufin/validate/` and refuses any document that is not
`ACCEPTED`; `solve` builds the MILP of `MODEL_NOTE.md` §5-§7 and reports one of the five outcome
codes of §11.4 / D-020.

Nothing in this package imports an LLM, and no Python is generated at run time: the model is built
from data.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from .adapter import AdaptedSpec, AdapterRefusal, Employee, Route, Task, adapt
from .optimizer import build_model, solve
from .result import (
    FEASIBLE_NOT_PROVEN,
    INFEASIBLE_PROVEN,
    NO_INCUMBENT_OTHER,
    OPTIMAL_PROVEN,
    OUTCOME_CODES,
    TIME_LIMIT_NO_SOLUTION,
    SolveResult,
    SolverStatus,
    classify,
)

__all__ = [
    "AdaptedSpec",
    "AdapterRefusal",
    "Employee",
    "Route",
    "Task",
    "adapt",
    "build_model",
    "solve",
    "solve_document",
    "SolveResult",
    "SolverStatus",
    "classify",
    "OPTIMAL_PROVEN",
    "FEASIBLE_NOT_PROVEN",
    "INFEASIBLE_PROVEN",
    "TIME_LIMIT_NO_SOLUTION",
    "NO_INCUMBENT_OTHER",
    "OUTCOME_CODES",
]


def solve_document(
    doc: Any,
    previous_spec_version: Optional[str] = None,
    time_limit: Optional[float] = None,
    rel_tolerance: float = 0.0,
    threads: Optional[int] = None,
    tie_break: bool = True,
) -> Dict[str, Any]:
    """Convenience: adapt then solve, returning a JSON-ready dict.

    A refusal is returned as data (`{"refused": true, ...}`) rather than raised, so a caller that
    ladder-handles documents cannot mistake "no model" for "an empty schedule".
    """
    try:
        spec = adapt(doc, previous_spec_version=previous_spec_version)
    except AdapterRefusal as refusal:
        return {"refused": True, "input": refusal.to_dict()}
    solved = solve(
        spec,
        time_limit=time_limit,
        rel_tolerance=rel_tolerance,
        threads=threads,
        tie_break=tie_break,
    )
    payload = solved.to_dict()
    payload["refused"] = False
    payload["input"] = {
        "spec_version": spec.spec_version,
        "content_hash": spec.content_hash,
        "schema_version": spec.schema_version,
        "confirmed_at": spec.confirmed_at,
        "confirmed_by": spec.confirmed_by,
        "N": spec.N,
        "budget_hkd": spec.budget_hkd,
        "task_count": len(spec.tasks),
        "employee_count": len(spec.employees),
        "adapted_at": spec.adapted_at,
        "validation_warning_count": len(spec.validation_warnings),
    }
    return payload
