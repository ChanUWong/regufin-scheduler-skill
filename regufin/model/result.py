"""Structured solve result and the D-020 status classification.

Layer 1 of D-020: *solver status*, owned here.  The five outcome codes are never collapsed --
in particular an incumbent is never an optimum, and a time limit is never infeasibility.

`classify` is deliberately free of any `coptpy` import so it can be unit-tested (and reviewed)
without a licence: it takes the MIP status **name**, whether an incumbent exists, and the gap.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# -- the five outcome codes (MODEL_NOTE §11.4) ------------------------------------------------
OPTIMAL_PROVEN = "OPTIMAL_PROVEN"
FEASIBLE_NOT_PROVEN = "FEASIBLE_NOT_PROVEN"
INFEASIBLE_PROVEN = "INFEASIBLE_PROVEN"
TIME_LIMIT_NO_SOLUTION = "TIME_LIMIT_NO_SOLUTION"
NO_INCUMBENT_OTHER = "NO_INCUMBENT_OTHER"
OUTCOME_CODES = (
    OPTIMAL_PROVEN,
    FEASIBLE_NOT_PROVEN,
    INFEASIBLE_PROVEN,
    TIME_LIMIT_NO_SOLUTION,
    NO_INCUMBENT_OTHER,
)

#: Layer-3 wording D-020 permits for each outcome.  Quoted from MODEL_NOTE §11.4's table, not
#: invented here; where a status has no permitted phrase the honest output is the code itself.
#:
#: VD-04 / D-030 ruling 4: `INFEASIBLE_PROVEN` beside "infeasibility asserted by the solver" is a
#: self-contradiction.  MODEL_NOTE §11.4 resolves it by splitting the phrase on the **validation
#: gate**: when the instance passed validation (condition (a)) *and* COPT returned outcome 3
#: (condition (b)), the permitted phrase is "solver-certified infeasible"; when the solve ran outside
#: the adapter or on an unvalidated document, only "infeasibility asserted by the solver" is
#: available.  Both are layer-1 claims.  Neither is "independently corroborated" -- that requires a
#: distinct method (layer 2, the checker) and no solver record may imply it.
PERMITTED_CLAIM = {
    OPTIMAL_PROVEN: "cost-optimal to the declared gap tolerance",
    FEASIBLE_NOT_PROVEN: "feasible, optimality not proven",
    INFEASIBLE_PROVEN: "solver-certified infeasible",
    TIME_LIMIT_NO_SOLUTION: "unresolved",
    NO_INCUMBENT_OTHER: "unresolved",
}

#: The weaker phrase for the same outcome when condition (a) of MODEL_NOTE §11.4 does not hold.
INFEASIBLE_ASSERTED = "infeasibility asserted by the solver"


def permitted_claim_for(outcome: str, validation_gate_passed: bool = True) -> str:
    """The phrase a record may carry for `outcome`, given whether the validation gate held.

    `validation_gate_passed=True` is the default because the only production path is `adapt()`,
    which refuses anything the validator did not ACCEPT.  A caller building a model without that
    gate must pass `False`, and then a proven infeasibility is reported as asserted rather than
    certified (MODEL_NOTE §11.4, D-020 condition (a)).
    """
    if outcome == INFEASIBLE_PROVEN and not validation_gate_passed:
        return INFEASIBLE_ASSERTED
    return PERMITTED_CLAIM[outcome]

#: MIP status names that mean "search stopped by a limit", not "the feasible set was exhausted".
LIMIT_STOPS = frozenset({"TIMEOUT", "NODELIMIT", "ITERLIMIT"})

#: The two kinds of gap a tolerance decision can be made on.  Named, never implied, because a row
#: that prints one kind in a column and another in its explanation is the defect this constant
#: exists to prevent (RF-3-001 follow-up, 19:23).
GAP_RELATIVE = "relative"
GAP_ABSOLUTE = "absolute"

#: Float identity tolerance for "the absolute gap is zero".  This is not a business tolerance and
#: is never compared against `rel_tol`; see `classify`.
_ZERO = 1e-12


def comparison_gap(
    rel_gap: Optional[float], abs_gap: Optional[float]
) -> "tuple[Optional[float], str]":
    """The single quantity the tolerance decision is made on, **with its kind named**.

    The declared tolerance (`RelGap`) is a *relative* tolerance.  When `best_bound = 0` the
    relative gap has no denominator (MODEL_NOTE §11.5), so it is undefined rather than zero.  The
    decision then falls back to the absolute gap and says so: `classify` is handed the absolute
    number together with `GAP_ABSOLUTE`, and its reason string names the absolute gap rather than
    quoting a ratio the table prints as undefined.

    Consequence enforced in `classify`: with a relative gap undefined, an absolute gap of zero is
    still a proof (the objective equals its own bound, so no improvement is possible at any
    tolerance), but a positive absolute gap can never be certified against a *relative* tolerance,
    so it is reported as an incumbent and not as an optimum.
    """
    if rel_gap is not None:
        return rel_gap, GAP_RELATIVE
    if abs_gap is not None:
        return abs_gap, GAP_ABSOLUTE
    return None, GAP_ABSOLUTE


def classify(
    mip_status_name: str,
    has_incumbent: bool,
    best_gap: Optional[float],
    rel_tol: float,
    gap_kind: str = GAP_RELATIVE,
) -> "tuple[str, str]":
    """Map (MIP status, incumbent?, gap, gap kind) onto exactly one outcome code.

    The rule that this function exists to enforce: the string *stopped* says nothing.  Outcome 1
    requires an incumbent **and** `OPTIMAL` **and** a gap inside tolerance; an incumbent with a
    stop-limit status is outcome 2; no incumbent with a limit stop is outcome 4; no incumbent with
    `INFEASIBLE` is outcome 3; everything else is outcome 5 with its technical cause named.

    The second rule: the reason string may only quote the quantity named by `gap_kind`, and that
    must be the same quantity the caller reports in its gap column.  Callers obtain the pair from
    `comparison_gap`, so an undefined relative gap can never come back with a finite number in the
    explanation.
    """
    name = (mip_status_name or "UNKNOWN").upper()
    kind = (gap_kind or GAP_RELATIVE).lower()

    if has_incumbent:
        if kind == GAP_RELATIVE:
            gap = best_gap if best_gap is not None else float("inf")
            if name in ("OPTIMAL", "LOCAL_OPTIMAL") and gap <= rel_tol:
                return OPTIMAL_PROVEN, (
                    "incumbent found, MIP status %s, relative gap %.6g <= tolerance %.6g"
                    % (name, gap, rel_tol))
            if name == "OPTIMAL" and gap > rel_tol:
                # A complete solve whose reported gap still exceeds the declared tolerance cannot
                # be a proof at that tolerance; it is reported as an incumbent, not as an optimum.
                return FEASIBLE_NOT_PROVEN, (
                    "incumbent found and the solve completed, but the reported relative gap "
                    "%.6g exceeds the declared tolerance %.6g, so optimality is not proven at "
                    "this tolerance" % (gap, rel_tol))
            return FEASIBLE_NOT_PROVEN, (
                "incumbent found but the search stopped by %s with relative gap %.6g > "
                "tolerance %.6g" % (name, gap, rel_tol))

        # -- relative gap undefined (best_bound = 0): decide on the absolute gap, and say so -----
        if best_gap is None:
            return FEASIBLE_NOT_PROVEN, (
                "incumbent found, but the relative gap is undefined (best_bound = 0) and the "
                "absolute gap is unavailable, so no tolerance decision was made: optimality is "
                "not proven")
        if name in ("OPTIMAL", "LOCAL_OPTIMAL") and abs(best_gap) <= _ZERO:
            return OPTIMAL_PROVEN, (
                "incumbent found, MIP status %s, absolute gap 0 with best_bound = 0: the "
                "objective equals its own bound, so no improvement is possible. The relative gap "
                "is undefined (denominator 0) and is not quoted; the proof is stated in absolute "
                "terms" % name)
        return FEASIBLE_NOT_PROVEN, (
            "incumbent found, MIP status %s; the relative gap is undefined (best_bound = 0), so "
            "a relative tolerance of %.6g cannot certify optimality, and the decision was made "
            "on the absolute gap %.6g instead: optimality is not proven"
            % (name, rel_tol, best_gap))

    if name == "INFEASIBLE":
        return INFEASIBLE_PROVEN, "no incumbent, MIP status INFEASIBLE after presolve"
    if name in LIMIT_STOPS:
        return TIME_LIMIT_NO_SOLUTION, (
            "no incumbent; the search stopped by %s. A limit bounds the search, not the feasible "
            "set: this is not a proof of infeasibility" % name)
    if name == "UNBOUNDED":
        return NO_INCUMBENT_OTHER, (
            "no incumbent, MIP status UNBOUNDED -- a model defect, never a business outcome")
    if name == "INF_OR_UNB":
        return NO_INCUMBENT_OTHER, (
            "no incumbent, MIP status INF_OR_UNB: the infeasibility/unboundedness distinction was "
            "not established")
    return NO_INCUMBENT_OTHER, (
        "no incumbent, MIP status %s: named technical cause, escalated rather than interpreted"
        % name)


#: The record's bound/gap names (D-029).  A no-incumbent record carries **all** of them as null --
#: D-030 ruling 3.  `1e+30` is COPT's infinity and may appear in `diagnostics` as provenance, never
#: where a consumer is expected to subtract it (VD-02).
GAP_FIELDS = ("best_bound", "gap_absolute", "gap_relative", "gap_kind_used", "copt_reported_gap")


def normalise_gap_report(report: Dict[str, Any], has_incumbent: bool) -> Dict[str, Any]:
    """Apply D-030 rulings 1 and 3 to an emitted record, in exactly one place.

    Two rules, both about not stating more than the solver measured:

    * **No incumbent, no bound, no gap** (ruling 3).  `best_bound`, `gap_absolute`, `gap_relative`,
      `gap_kind_used` and `copt_reported_gap` are all `None`.  A proven infeasibility has no
      incumbent to measure a gap from, so any number there is an artefact of the solver's infinity
      sentinel or of a ratio against nothing.
    * **The kind follows the value it names** (ruling 1).  `gap_kind_used` is `relative` only when a
      relative gap exists to be read; otherwise `absolute` if an absolute gap exists; and `None`
      when there is no gap at all.  A kind without a gap describes a comparison that never happened.

    A feasible incumbent keeps its objective **and** its bound as separate fields so that
    `|Z - best_bound|` is the solver's real gap; nothing here substitutes `None` for a measured 0.
    """
    if not has_incumbent:
        for name in GAP_FIELDS:
            report[name] = None
        return report
    if report.get("gap_absolute") is None:
        report["gap_relative"] = None
        report["gap_kind_used"] = None
    elif report.get("gap_relative") is None:
        report["gap_kind_used"] = GAP_ABSOLUTE
    else:
        report["gap_kind_used"] = GAP_RELATIVE
    return report


@dataclass
class SolverStatus:
    """Everything a reader needs to reproduce and to avoid over-claiming (MODEL_NOTE §11.5)."""

    outcome: str
    outcome_reason: str
    permitted_claim: str
    objective_value: Optional[float] = None
    best_bound: Optional[float] = None
    abs_gap: Optional[float] = None
    rel_gap: Optional[float] = None
    rel_gap_denominator: str = (
        "|Z - best_bound| / |best_bound|; when best_bound = 0 the gap is reported in absolute "
        "terms only and this ratio is not computed")
    #: The quantity `classify` actually decided on, and which kind it is.  Kept beside `rel_gap`
    #: so a reader can never see "undefined" in the ratio and an unexplained finite number in the
    #: reason for the same run.
    gap_compared: Optional[float] = None
    gap_compared_kind: str = GAP_RELATIVE
    #: COPT's own `BestGap` attribute, recorded verbatim under COPT's name.  It is **not** the
    #: `rel_gap` column: with best_bound = 0 COPT still returns a ratio against |Z|, so the two
    #: legitimately differ.
    copt_reported_gap: Optional[float] = None
    #: NOTE (D-030 ruling 2): the declared tolerance is **not** a record field.  It is
    #: `parameter_settings["RelGap"]`, which is emitted below; a second copy under its own name was
    #: the eighth top-level name that ruling withdrew.  `classify` still takes it as an argument,
    #: so the decision it drove remains reproducible from the record without being restated.
    has_incumbent: bool = False
    mip_status_code: Optional[int] = None
    mip_status_name: str = ""
    solution_status_text: Optional[str] = None   # parsed from the solver log; see optimizer
    solution_status_source: str = (
        "parsed from the COPT log line 'Solution status : ...' because coptpy 8.0.7 exposes no "
        "queryable attribute for it (measured: getAttr('MipSolStatus') -> Invalid attribute name)")
    time_limit_seconds: Optional[float] = None
    runtime_seconds: Optional[float] = None
    parameter_settings: Dict[str, Any] = field(default_factory=dict)
    solver_version: str = ""
    python_version: str = ""
    run_at: str = ""
    spec_version: str = ""
    content_hash: str = ""
    diagnostics: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Internal grouping only -- **not** the serialised contract.

        D-029 fixes the report shape: `status` is the code string and `best_bound` / the gaps are
        its siblings.  `SolveResult.to_dict()` is the contract; this method exists so the mapping
        from the longer internal names to the ruled ones lives in exactly one module, and it is
        never what a consumer receives.
        """
        return {
            "outcome": self.outcome,
            "outcome_reason": self.outcome_reason,
            "permitted_claim": self.permitted_claim,
            "has_incumbent": self.has_incumbent,
            "objective_value": self.objective_value,
            "best_bound": self.best_bound,
            "abs_gap": self.abs_gap,
            "rel_gap": self.rel_gap,
            "rel_gap_denominator": self.rel_gap_denominator,
            "gap_compared": self.gap_compared,
            "gap_compared_kind": self.gap_compared_kind,
            "copt_reported_gap": self.copt_reported_gap,
            "mip_status_code": self.mip_status_code,
            "mip_status_name": self.mip_status_name,
            "solution_status_text": self.solution_status_text,
            "solution_status_source": self.solution_status_source,
            "time_limit_seconds": self.time_limit_seconds,
            "runtime_seconds": self.runtime_seconds,
            "parameter_settings": self.parameter_settings,
            "solver_version": self.solver_version,
            "python_version": self.python_version,
            "run_at": self.run_at,
            "spec_version": self.spec_version,
            "content_hash": self.content_hash,
            "diagnostics": self.diagnostics,
        }


@dataclass
class SolveResult:
    """The whole report: status + schedule + utilisation + the three cost lines.

    The report is **flat** (D-029).  `MODEL_NOTE.md` §11.6(d) makes the status *value* one of the
    five codes and `best_bound` / the gaps its siblings, so `SolveResult.to_dict()` promotes the
    `SolverStatus` fields to report level and renames the two gaps to the names the decision fixes.
    The dataclass stays nested because it is a convenient internal grouping; the serialised
    contract is what a consumer sees, and that contract is one level deep.
    """

    status: SolverStatus
    schedule: List[Dict[str, Any]] = field(default_factory=list)
    utilisation: List[Dict[str, Any]] = field(default_factory=list)
    cost_report: Dict[str, Any] = field(default_factory=dict)
    excludes_schedule: bool = True

    def to_dict(self) -> Dict[str, Any]:
        # D-029 field names, exactly.  `gap_kind_used` is the discriminator that made the 0.01 s
        # row readable; `gap_compared` is deliberately NOT emitted because it is fully determined
        # by `gap_kind_used` plus whichever of the two named gaps that kind selects -- emitting a
        # third copy is how a row starts being read two ways again.
        st = self.status
        report: Dict[str, Any] = {
            "status": st.outcome,
            "permitted_claim": st.permitted_claim,
            "outcome_reason": st.outcome_reason,
            "objective_value": st.objective_value,
            "best_bound": st.best_bound,
            "gap_absolute": st.abs_gap,
            "gap_relative": st.rel_gap,
            "gap_kind_used": st.gap_compared_kind,
            "copt_reported_gap": st.copt_reported_gap,
            "gap_relative_denominator": st.rel_gap_denominator,
            "has_incumbent": st.has_incumbent,
            "mip_status_code": st.mip_status_code,
            "mip_status_name": st.mip_status_name,
            "solution_status_text": st.solution_status_text,
            "solution_status_source": st.solution_status_source,
            "time_limit_seconds": st.time_limit_seconds,
            "runtime_seconds": st.runtime_seconds,
            "parameter_settings": st.parameter_settings,
            "solver_version": st.solver_version,
            "python_version": st.python_version,
            "run_at": st.run_at,
            "spec_version": st.spec_version,
            "content_hash": st.content_hash,
            "diagnostics": st.diagnostics,
        }
        report.update({
            "schedule": self.schedule,
            "outsourcing_decisions": [
                dict(t) for t in self.schedule if t.get("mode") == "outsourced"],
            "employee_day_overtime": [
                {"employee_id": u["employee_id"], "day_index": u["day_index"],
                 "work_date": u["work_date"], "overtime_hours": u["overtime_hours"]}
                for u in self.utilisation],
            "utilisation": self.utilisation,
            "cost_report": self.cost_report,
            "schedule_present": bool(self.schedule),
        })
        return normalise_gap_report(report, st.has_incumbent)
