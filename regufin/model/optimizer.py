"""COPT MILP build + solve for the ReguFin-Agent scheduling model.

Implements exactly the formulation of `MODEL_NOTE.md` §5-§7 and the COPT design of §11.  No
simplification, no relaxation, no re-indexing, no extra cost term:

    min   Z = sum_{e in E_ot} sum_{d in D} rate_ot[e] * o[e,d]
            + sum_{j in J} sum_{r in R*_j} p[j,r] * z[j,r]
    s.t.  (A) sum_e sum_d x[j,e,d] + sum_{r in R*_j} z[j,r] = 1          for every j
          (D2) sum_j hours[j]*x[j,e,d] - o[e,d] <= cap_reg[e]            for every (e,d)
          (F1) o[e,d] <= cap_ot[e]*avail[e,d]                            for every (e,d)
          (G)  sum rate_ot[e]*o[e,d] + sum p[j,r]*z[j,r] <= B

B, C, E and the availability half of F are masks: `x[j,e,d]` exists only for
`elig[e,j] and avail[e,d] and rel[j] <= d <= dl[j]`, and `z[j,r]` only for `r in R*_j`
(§7, §11.2, §11.3 - "why no big-M").  H is structural: `dl[j]` appears only as a bound and as
route admissibility, and there is no lateness, slack or penalty variable anywhere.

Status handling follows §11.4 / D-020: MIP status and solution status are read separately, and
the result carries one of five outcome codes.  A feasible incumbent is never reported as an
optimum and a time limit is never reported as infeasibility.
"""

from __future__ import annotations

import datetime as _dt
import os
import platform
import tempfile
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Tuple

import sys

import coptpy
from coptpy import COPT

from .adapter import AdaptedSpec, Task, D
from . import result as R

#: MIP status code -> name, measured in this environment (COPT 8.0.7) rather than assumed.
MIP_STATUS_NAMES = {
    COPT.UNSTARTED: "UNSTARTED",
    COPT.OPTIMAL: "OPTIMAL",
    COPT.INFEASIBLE: "INFEASIBLE",
    COPT.UNBOUNDED: "UNBOUNDED",
    COPT.INF_OR_UNB: "INF_OR_UNB",
    COPT.NUMERICAL: "NUMERICAL",
    COPT.NODELIMIT: "NODELIMIT",
    COPT.IMPRECISE: "IMPRECISE",
    COPT.TIMEOUT: "TIMEOUT",
    COPT.UNFINISHED: "UNFINISHED",
    COPT.INTERRUPTED: "INTERRUPTED",
    COPT.ITERLIMIT: "ITERLIMIT",
    COPT.LOCAL_OPTIMAL: "LOCAL_OPTIMAL",
    COPT.LOCAL_INFEASIBLE: "LOCAL_INFEASIBLE",
}

#: Parameter name -> value applied to every model.  Recorded verbatim in the result (§11.2).
DEFAULT_PARAMETERS: Dict[str, Any] = {
    "TimeLimit": 60.0,
    "RelGap": 0.0,
    "Threads": 1,
    "Logging": 1,
    "LogToConsole": 0,
}


def _set_param(model: Any, name: str, value: Any) -> Optional[str]:
    """Set a COPT parameter, returning the name as applied or None if the binding lacks it."""
    try:
        model.setParam(getattr(COPT.Param, name), value)
        return name
    except Exception:
        return None


def _rate(emp) -> float:
    """Overtime rate in HKD/hour, refusing to substitute a number that was not supplied.

    `emp.rate_ot or 0.0` would read a missing rate as free overtime -- the failure is silent and
    points the wrong way (it makes overtime look attractive).  The adapter refuses such an input
    before a model is built; this accessor is the second gate, so no arithmetic path can quietly
    invent a zero.
    """
    if emp.rate_ot is None:
        if emp.cap_ot > 0:
            raise RuntimeError(
                "employee %s permits overtime but has no rate: refusing to model overtime at an "
                "invented rate" % emp.employee_id)
        return 0.0                                   # cap_ot == 0: overtime is fixed at zero (F1)
    return float(emp.rate_ot)


def _solver_version() -> str:
    """COPT library version, from `GetLibVersion(i)` part by part.

    Measured in this environment: `coptpy.__version__` does not exist, and `GetLibVersion()`
    with no argument raises `TypeError`, so the parts are read one index at a time and the
    sequence ends at the first negative value (8, 0, 7, -1 -> "8.0.7").
    """
    parts = []
    for index in range(6):
        try:
            part = coptpy.GetLibVersion(index)
        except Exception as exc:                               # pragma: no cover
            return "unavailable (%s: %s)" % (type(exc).__name__, exc)
        if part is None or part < 0:
            break
        parts.append(str(part))
    return "COPT library %s (read via coptpy.GetLibVersion(i))" % (".".join(parts) or "unknown")


@dataclass
class ModelBundle:
    """The built model plus the index sets, kept so the report can be traced back to the rows."""

    model: Any
    x: Dict[Tuple[str, str, int], Any] = field(default_factory=dict)
    z: Dict[Tuple[str, str], Any] = field(default_factory=dict)
    o: Dict[Tuple[str, int], Any] = field(default_factory=dict)
    constraint_names: List[str] = field(default_factory=list)
    structural: List[str] = field(default_factory=list)
    apply_mask_counts: Dict[str, int] = field(default_factory=dict)
    #: D-188 / RF-6A-001: the four Z terms exactly as they were put into the objective and (G), kept so the
    #: tie-break and the report cannot rebuild a slightly different expression.
    z_terms: Dict[str, Any] = field(default_factory=dict)


def _z_terms(spec: AdaptedSpec, bundle: "ModelBundle") -> Dict[str, Any]:
    """The four terms of Z, built once and reused by the objective, row (G), the tie-break and the report.

        Z = overtime + outsourcing at the effective price + outsourcing surcharge + internal processing

    Three of the four are direct sums over existing columns. The internal term is written

        rate[j] * hours[j] * (1 - sum_{r in R*_j} z[j,r])

    which is linear in the **existing** binaries: no new decision variable, no new staffing category. Row
    (A) forces `sum_e sum_d x[j,e,d] + sum_r z[j,r] = 1`, so the factor `(1 - sum_r z)` is 1 exactly when
    the task is done in house and 0 when it is outsourced — the term vanishes for an outsourced package,
    which is what "0 when outsourced" means. With `routes = []` the inner sum is empty, the task can only
    be internal, and the expression already gives `rate * hours` with no special case.

    The outsourcing term uses `task.effective_price(route)`, the single accessor that implements D-188's
    "the override replaces, never adds". If it were added anywhere else, the two numbers would drift.
    """
    overtime = coptpy.quicksum(
        _rate(emp) * bundle.o[(emp.employee_id, day)]
        for emp in spec.employees
        for day in range(1, spec.N + 1))

    outsourcing = coptpy.quicksum(
        task.effective_price(route) * bundle.z[(task.task_id, route.route_id)]
        for task in spec.tasks for route in task.routes)

    surcharge = coptpy.quicksum(
        route.surcharge() * bundle.z[(task.task_id, route.route_id)]
        for task in spec.tasks for route in task.routes)

    internal = coptpy.quicksum(
        task.internal_cost_hkd() * (1.0 - coptpy.quicksum(
            bundle.z[(task.task_id, route.route_id)] for route in task.routes))
        for task in spec.tasks if task.has_internal_cost())

    return {"overtime": overtime, "outsourcing": outsourcing,
            "surcharge": surcharge, "internal": internal}


def build_model(spec: AdaptedSpec, env: Any = None, name: str = "regufin_schedule") -> ModelBundle:
    """Create every variable and row of (A), (D2), (F1), (G) from the adapted spec."""
    env = env if env is not None else coptpy.Envr()
    model = env.createModel(name)
    bundle = ModelBundle(model=model)

    # ---- variables ---------------------------------------------------------------------
    for task in spec.tasks:
        for emp in spec.employees:
            if not emp.eligible_for(task.task_id):
                continue                                   # (E) mask
            available = set(emp.available_day_indices)
            for day in range(1, spec.N + 1):
                if day not in available:
                    continue                               # (F2) mask
                if not (task.rel <= day <= task.dl):
                    continue                               # (C2) and (B1) masks
                bundle.x[(task.task_id, emp.employee_id, day)] = model.addVar(
                    lb=0.0, ub=1.0, vtype=COPT.BINARY,
                    name="x[%s,%s,%d]" % (task.task_id, emp.employee_id, day))
        for route in task.routes:                          # r in R*_j only
            bundle.z[(task.task_id, route.route_id)] = model.addVar(
                lb=0.0, ub=1.0, vtype=COPT.BINARY,
                name="z[%s,%s]" % (task.task_id, route.route_id))

    for emp in spec.employees:
        available = set(emp.available_day_indices)
        for day in range(1, spec.N + 1):
            ub = emp.cap_ot * (1.0 if day in available else 0.0)   # (F1) at creation
            bundle.o[(emp.employee_id, day)] = model.addVar(
                lb=0.0, ub=ub, vtype=COPT.CONTINUOUS,
                name="o[%s,%d]" % (emp.employee_id, day))

    # ---- (A) exact assignment, one equality per task -----------------------------------
    never = model.addVar(lb=0.0, ub=0.0, vtype=COPT.BINARY, name="never")
    for task in spec.tasks:
        terms = [var for (tid, _e, _d), var in bundle.x.items() if tid == task.task_id]
        terms += [var for (tid, _r), var in bundle.z.items() if tid == task.task_id]
        if terms:
            model.addConstr(coptpy.quicksum(terms) == 1, name="A[%s]" % task.task_id)
        else:
            # No representable assignment exists at all: (A) cannot hold.  The row is written
            # against a fixed-zero column so the solver, not this code, reports the empty set.
            bundle.structural.append(
                "task %s has no admissible (employee, day) and no admissible route: (A) is "
                "unsatisfiable by construction (letters: B/C/E/F and D or E)" % task.task_id)
            model.addConstr(never <= -1, name="A[%s]" % task.task_id)
        bundle.constraint_names.append("A[%s]" % task.task_id)

    # ---- (D2) capacity and (F1) overtime bound, per employee-day ------------------------
    for emp in spec.employees:
        for day in range(1, spec.N + 1):
            workload = coptpy.quicksum(
                task.hours * bundle.x[(task.task_id, emp.employee_id, day)]
                for task in spec.tasks
                if (task.task_id, emp.employee_id, day) in bundle.x)
            o_var = bundle.o[(emp.employee_id, day)]
            model.addConstr(workload - o_var <= emp.cap_reg,
                            name="D2[%s,%d]" % (emp.employee_id, day))
            model.addConstr(o_var <= emp.cap_ot * (1.0 if day in set(emp.available_day_indices) else 0.0),
                            name="F1[%s,%d]" % (emp.employee_id, day))
            bundle.constraint_names.append("D2[%s,%d]" % (emp.employee_id, day))
            bundle.constraint_names.append("F1[%s,%d]" % (emp.employee_id, day))

    # ---- (W) per-person weekly overtime cap, one ROW per (employee, week) ----------------
    # RF-4A-030. This is deliberately a row and never a variable bound: `o`'s `ub` is set once, per day
    # (`:155`, `cap_ot * available`), so putting a weekly limit there would silently replace the daily cap
    # with a weekly one and leave `D2`/`F1` describing a model that no longer exists -- with no error.
    # `D_w` is copied from the document's own week partition; no date arithmetic happens here, so no week
    # is ever inferred. An employee whose `cap_week` is None gets no row (the report must then disclose
    # that the weekly cap is unmodelled).
    week_rows = 0
    for emp in spec.employees:
        if emp.cap_week is None:
            continue
        for week_id, day_indices in spec.weeks:
            terms = [bundle.o[(emp.employee_id, day)] for day in day_indices
                     if (emp.employee_id, day) in bundle.o]
            name = "W[%s,%s]" % (emp.employee_id, week_id)
            if not terms:
                bundle.structural.append(
                    "employee %s has no overtime column in week %s, so W[%s,%s] would read "
                    "0 <= %r and carry no information; no row was written"
                    % (emp.employee_id, week_id, emp.employee_id, week_id, emp.cap_week))
                continue
            model.addConstr(coptpy.quicksum(terms) <= emp.cap_week, name=name)
            bundle.constraint_names.append(name)
            week_rows += 1

    # ---- (G) one budget row over the whole horizon --------------------------------------
    # D-188 / RF-6A-001: (G) bounds the **full** incremental cost, not the old two terms. A schedule that
    # adds a surcharge or an internal rate but leaves (G) describing only overtime + list price would let
    # an over-budget schedule look affordable, which is the one failure this row exists to prevent.
    terms = _z_terms(spec, bundle)
    incremental_cost = (terms["overtime"] + terms["outsourcing"]
                        + terms["surcharge"] + terms["internal"])
    model.addConstr(incremental_cost <= spec.budget_hkd, name="G")
    bundle.constraint_names.append("G")
    bundle.z_terms = terms

    # ---- objective: the same four terms as (G), built from the same helper -----------------
    # One definition, so the row and the objective cannot drift apart. Fixed salaries and statutory filing
    # fees are still outside Z (§6.2/§6.3): they are constants, not columns.
    model.setObjective(incremental_cost, COPT.MINIMIZE)
    bundle.apply_mask_counts = {
        "x_columns": len(bundle.x),
        "x_columns_before_masking": len(spec.tasks) * len(spec.employees) * spec.N,
        "z_columns": len(bundle.z),
        "z_columns_before_masking": sum(len(t.routes) for t in spec.tasks),
        "o_columns": len(bundle.o),
        "week_rows": week_rows,
        "rows": len(bundle.constraint_names),
    }
    return bundle


def _cost_components(spec: AdaptedSpec, chosen_z, overtime) -> Dict[str, Decimal]:
    """Recompute Z from the **reported schedule**, in `Decimal`, as four separate components.

    One function for the tie-break's Z check and for the final report, so the figure a reader is shown is
    derived once. `chosen_z` is the set/dict of `(task_id, route_id)` pairs the solver set to 1; `overtime`
    is its `(employee_id, day) -> hours` map.

    Row (A) guarantees at most one of the two modes per task, so "no chosen route" means in house — and the
    internal term is then `rate * hours` exactly as the objective's `(1 - sum_r z)` term evaluates there.
    """
    chosen: Dict[str, str] = {}
    for key in chosen_z:
        chosen[key[0]] = key[1]

    overtime_total = Decimal("0")
    for (employee_id, _day), hours in overtime.items():
        overtime_total += _dec(_rate(spec.employee(employee_id))) * hours

    outsourcing_total = Decimal("0")
    surcharge_total = Decimal("0")
    internal_total = Decimal("0")
    for task in spec.tasks:
        route_id = chosen.get(task.task_id)
        if route_id is None:
            internal_total += D(task.internal_cost_hkd())
            continue
        route = next(r for r in task.routes if r.route_id == route_id)
        outsourcing_total += D(task.effective_price(route))
        surcharge_total += D(route.surcharge())

    return {
        "overtime_total_hkd": overtime_total,
        "outsourcing_total_hkd": outsourcing_total,
        "surcharge_total_hkd": surcharge_total,
        "internal_processing_total_hkd": internal_total,
        "objective_total_hkd": (overtime_total + outsourcing_total + surcharge_total + internal_total),
    }


def _parse_log_field(log_path: Optional[str], field: str) -> Optional[str]:
    """Read one `field : value` line from COPT's own log, unmodified.

    coptpy 8.0.7 exposes the MIP status as an attribute but not the solution status (measured:
    `getAttr('MipSolStatus')` -> `Invalid attribute name`), so the second field is read from the
    log the solver writes rather than inferred from the first.  The log and the attribute do not
    always use the same words -- for a presolve-closed solve the log prints `MIP status : stopped`
    while the attribute reads `1` (OPTIMAL) -- so both are recorded verbatim and the mapping is
    left auditable instead of summarised.
    """
    if not log_path or not os.path.exists(log_path):
        return None
    text = ""
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return None
    wanted = field.strip().lower()
    for line in reversed(text.splitlines()):
        name, sep, value = line.partition(":")
        if sep and name.strip().lower() == wanted:      # COPT pads the field name with spaces
            return value.strip()
    return None


def _structural_diagnostics(spec: AdaptedSpec, bundle: ModelBundle) -> List[str]:
    """Letter-level candidate causes, computed from the index sets the model actually has.

    These are candidates, not a certificate: the certificate is COPT's.  They exist so an
    infeasible verdict can name an entity and the arithmetic that excludes it (§9).
    """
    notes: List[str] = list(bundle.structural)
    for task in spec.tasks:
        cols = [k for k in bundle.x if k[0] == task.task_id]
        zcols = [k for k in bundle.z if k[0] == task.task_id]
        if not cols and not zcols:
            continue                                        # already reported above
        if not zcols:
            notes.append("task %s: no admissible outsourcing route (R*_j empty) - outsourcing "
                         "unavailable, not by itself infeasible" % task.task_id)
        if not cols and zcols:
            notes.append("task %s: no eligible, available employee-day in [rel=%d, dl=%d] "
                         "(letters B/C/E/F); only outsourcing remains"
                         % (task.task_id, task.rel, task.dl))
        if cols:
            ceilings = []
            for (_t, e_id, _d) in cols:
                emp = spec.employee(e_id)
                ceilings.append(emp.cap_reg + emp.cap_ot)
            if ceilings and task.hours > max(ceilings):
                notes.append(
                    "task %s: hours %.6g exceed the day ceiling cap_reg+cap_ot = %.6g of every "
                    "eligible available employee (letter D); atomicity forbids splitting"
                    % (task.task_id, task.hours, max(ceilings)))
    notes.append(
        "(G) couples every day to every other day; when it is the only binding row, the "
        "certificate is the solver's, not a per-task argument")
    return notes


def _iis_text(bundle: ModelBundle) -> Tuple[Optional[str], Optional[str]]:
    """Ask COPT for an IIS and return (path, text) for the evidence record when possible."""
    model = bundle.model
    path = os.path.join(tempfile.mkdtemp(prefix="regufin_iis_"), "infeasible.iis")
    try:
        model.computeIIS()
        model.writeIIS(path)
    except Exception as exc:
        return None, "computeIIS/writeIIS unavailable: %s: %s" % (type(exc).__name__, exc)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return path, handle.read()
    except OSError as exc:
        return path, "IIS written but unreadable: %s" % exc


def _dec(value: Any) -> Decimal:
    return D(value) if value is not None else Decimal("0")


def _money(value: Optional[Decimal]) -> Optional[float]:
    # Every figure this name carries is money, so it is published at cent precision (see `_cents`).
    return None if value is None else _cents(value)


# Boundary defect (AUD-3): the solver hands back binary floats, so a day carrying 9.99 h against 8.00 h of
# regular time produced `overtime_hours = 1.9900000000000002` and `objective_value = 398.00000000000006`.
# The record was then refused by its own checker, which recomputes 1.99 h and 398.00 exactly and -- correctly,
# D-019 allows no tolerance -- reported four findings whose printed values were identical. The model is
# untouched: money is a whole number of cents and derived hours are decimal business quantities, so the two
# are published at the precision they are actually defined to.
def _cents(value) -> float:
    """A money amount as a float at cent precision. Rendering, not a decision: the objective is unchanged."""
    # An infeasible instance reports an unbounded or infinite bound. Quantising it either exceeds the 28-digit
    # context (1e300 needs 303 digits at cent precision) or hits an infinity, and either would turn a proof of
    # infeasibility into a crash, so anything that cannot be expressed in cents is passed through as it is.
    try:
        return float(D(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except (ArithmeticError, ValueError):
        return float(D(value))


def _hours(value) -> float:
    """A derived hour figure at micro-hour precision, which removes float noise without loss."""
    try:
        return float(D(value).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
    except (ArithmeticError, ValueError):
        return float(D(value))


def solve(
    spec: AdaptedSpec,
    time_limit: Optional[float] = None,
    rel_tolerance: float = 0.0,
    threads: Optional[int] = None,
    tie_break: bool = True,
) -> R.SolveResult:
    """Build, solve, and report.  One confirmed spec version, one model, one result."""
    parameters = dict(DEFAULT_PARAMETERS)
    if time_limit is not None:
        parameters["TimeLimit"] = float(time_limit)
    if threads is not None:
        parameters["Threads"] = int(threads)
    parameters["RelGap"] = float(rel_tolerance)

    env = coptpy.Envr()
    try:
        bundle = build_model(spec, env=env)
        model = bundle.model
        applied: Dict[str, Any] = {}
        for key, value in parameters.items():
            if _set_param(model, key, value) is not None:
                applied[key] = value

        log_dir = tempfile.mkdtemp(prefix="regufin_copt_log_")
        log_path = os.path.join(log_dir, "copt.log")
        try:
            model.setLogFile(log_path)
        except Exception:
            log_path = None

        diagnostics: List[str] = []
        model.solve()

        status_code = int(model.status)
        status_name = MIP_STATUS_NAMES.get(status_code, "UNKNOWN(%s)" % status_code)
        has_incumbent = False
        best_bound: Optional[float] = None
        best_gap: Optional[float] = None
        objval: Optional[float] = None
        runtime: Optional[float] = None
        try:
            has_incumbent = bool(model.getAttr("HasMipSol"))
        except Exception as exc:
            diagnostics.append("HasMipSol unreadable: %s" % exc)
        for attr, target in (("BestBnd", "best_bound"), ("BestGap", "best_gap")):
            try:
                value = float(model.getAttr(attr))
            except Exception:
                value = None
            if target == "best_bound":
                best_bound = value
            else:
                best_gap = value
        try:
            runtime = float(model.getAttr("SolvingTime"))
        except Exception:
            runtime = None
        if has_incumbent:
            try:
                objval = float(model.objval)
            except Exception as exc:
                diagnostics.append("objval unreadable with an incumbent present: %s" % exc)

        # -- two distinct gap quantities, both named -------------------------------------------
        # `copt_best_gap` is COPT's own `BestGap` attribute, kept verbatim under COPT's name.
        # `abs_gap` / `rel_gap` are derived here from objval and BestBnd (MODEL_NOTE §11.5).  With
        # best_bound = 0 the derived relative gap has no denominator and is *undefined*, while
        # COPT still returns a finite ratio against |Z|.  Conflating the two is how one row came to
        # print "rel gap undefined" beside a reason quoting "gap 1" (RF-3-001 follow-up, 19:23).
        # Only `gap_compared` -- with its kind -- drives the classification; None never becomes 0.
        copt_best_gap = best_gap
        abs_gap: Optional[float] = None if objval is None or best_bound is None else abs(objval - best_bound)
        rel_gap: Optional[float] = None if abs_gap is None or not best_bound else abs_gap / abs(best_bound)
        gap_compared, gap_kind = R.comparison_gap(rel_gap, abs_gap)

        outcome, reason = R.classify(status_name, has_incumbent, gap_compared, rel_tolerance,
                                     gap_kind)
        solution_status_text = _parse_log_field(log_path, "Solution status")
        log_mip_status = _parse_log_field(log_path, "MIP status")
        diagnostics.append(
            "raw COPT log: 'MIP status : %s'; raw COPT log: 'Solution status : %s' "
            "(recorded verbatim; the log's wording is the solve state, not the enum)"
            % (log_mip_status, solution_status_text))
        diagnostics.append(
            "raw COPT attributes: m.status = %d, HasMipSol = %s, BestBnd = %r, BestGap = %r, "
            "objval = %r" % (status_code, has_incumbent, best_bound, copt_best_gap, objval))
        diagnostics.append(
            "gap quantities, named: COPT BestGap (solver's own attribute) = %r; derived abs_gap "
            "(|Z - best_bound|) = %r; derived rel_gap (abs_gap / |best_bound|) = %r (%s); the "
            "tolerance decision used the %s gap %r"
            % (copt_best_gap, abs_gap, rel_gap,
               "undefined, best_bound = 0" if rel_gap is None else "defined", gap_kind,
               gap_compared))

        # VD-04 / D-030 ruling 4: the claim must name what proves the outcome, and must not imply
        # any layer-2 corroboration.  Condition (a) of MODEL_NOTE §11.4 -- the instance passed
        # validation -- holds by construction here, because `solve` consumes the ParameterSet that
        # `adapt` only builds for an ACCEPTED document.  It is stated in the diagnostics rather
        # than assumed by a reader.
        diagnostics.append(
            "permitted claim source: MODEL_NOTE §11.4's layer-3 table. Validation gate (condition "
            "(a)): PASSED -- this model was built by adapt() from a document validate_document "
            "ACCEPTED at stages 1-4, so a proven infeasibility may be called solver-certified. No "
            "field of this record claims independent corroboration: that requires a distinct "
            "method (layer 2, the checker) and is not the producer's to assert")
        status = R.SolverStatus(
            outcome=outcome,
            outcome_reason=reason,
            permitted_claim=R.permitted_claim_for(outcome, validation_gate_passed=True),
            objective_value=None if objval is None else _cents(objval),
            best_bound=None if best_bound is None else _cents(best_bound),
            abs_gap=abs_gap,
            rel_gap=rel_gap,
            gap_compared=gap_compared,
            gap_compared_kind=gap_kind,
            copt_reported_gap=copt_best_gap,
            has_incumbent=has_incumbent,
            mip_status_code=status_code,
            mip_status_name=status_name,
            solution_status_text=solution_status_text,
            time_limit_seconds=parameters.get("TimeLimit"),
            runtime_seconds=runtime,
            parameter_settings=applied,
            solver_version=_solver_version(),
            python_version="%s (%s) at %s" % (
                platform.python_version(), platform.python_implementation(), sys.executable),
            run_at=_dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            spec_version=spec.spec_version,
            content_hash=spec.content_hash,
            diagnostics=diagnostics,
        )

        if outcome == R.INFEASIBLE_PROVEN:
            status.diagnostics.extend(_structural_diagnostics(spec, bundle))
            iis_path, iis_text = _iis_text(bundle)
            if iis_path:
                status.diagnostics.append("COPT IIS written to %s" % iis_path)
            if iis_text:
                status.diagnostics.extend(["IIS: " + line for line in iis_text.splitlines() if line.strip()])

        if not has_incumbent:
            # No schedule is emitted: nothing is synthesised, and no empty assignment list is
            # filled with a plausible answer (§11.4 outcomes 3-5, "Z reported? No").
            return R.SolveResult(
                status=status,
                schedule=[],
                utilisation=[],
                cost_report=_cost_report(spec, None, None),
                excludes_schedule=True,
            )

        # ---- extract ---------------------------------------------------------------------
        values_x = {key: var.x for key, var in bundle.x.items()}
        values_z = {key: var.x for key, var in bundle.z.items()}
        values_o = {key: var.x for key, var in bundle.o.items()}

        deviations = [k for k, v in list(values_x.items()) + list(values_z.items())
                      if abs(v - round(v)) > 1e-6]
        if deviations:
            status.diagnostics.append(
                "non-integral binary values returned: %s (reported, not rounded away)" % deviations[:5])
        if any(v < -1e-9 for v in values_o.values()):
            status.diagnostics.append("negative overtime returned by the solver; reported as measured")

        chosen_x = {k: int(round(v)) for k, v in values_x.items() if round(v) == 1}
        chosen_z = {k: int(round(v)) for k, v in values_z.items() if round(v) == 1}
        overtime = {k: (Decimal("0") if v <= 1e-9 else D(v)) for k, v in values_o.items()}

        tie_note = None
        if tie_break and outcome == R.OPTIMAL_PROVEN:
            chosen_x, chosen_z, overtime, tie_note = _tie_break(
                spec, bundle, objval, rel_tolerance, chosen_x, chosen_z, overtime)
            status.diagnostics.append(tie_note)
        elif tie_break:
            status.diagnostics.append(
                "tie-break: not applied for outcome %s (it is only defined among Z*-optimal "
                "schedules); the reported schedule is the incumbent the solver returned" % outcome)

        schedule, utilisation, recomputed = _report_schedule(spec, chosen_x, chosen_z, overtime)

        status.diagnostics.append(
            "objective recomputed from the reported schedule: %s" % recomputed["objective_total_hkd"])
        if objval is not None and abs(float(recomputed["objective_total_hkd"]) - objval) > 1e-6 * max(1.0, abs(objval)):
            status.diagnostics.append(
                "MISMATCH: solver objective %.10g vs recomputed %.10g -- reported as a defect"
                % (objval, float(recomputed["objective_total_hkd"])))
        return R.SolveResult(
            status=status,
            schedule=schedule,
            utilisation=utilisation,
            cost_report=_cost_report(spec, recomputed, None),
            excludes_schedule=False,
        )
    finally:
        try:
            env.close()
        except Exception:
            pass


def _tie_break(spec, bundle, objval, rel_tol, chosen_x, chosen_z, overtime):
    """Second stage: among Z*-optimal schedules pick the lexicographically first.

    Documented rule (§11.6): minimise `sum_j sum_(e,d) (day_index * 1000 + employee_index) *
    x[j,e,d] + sum_j route_index * z[j,r]` subject to `Z <= Z* + tol` and the original rows.  The
    cost constraint is what makes this a tie-break and not a second objective: if the caller's `Z`
    moves, the first solution is kept and the attempt is recorded as not applied.
    """
    model = bundle.model
    try:
        terms = _z_terms(spec, bundle)
        z_expr = (terms["overtime"] + terms["outsourcing"]
                  + terms["surcharge"] + terms["internal"])
        model.addConstr(z_expr <= objval + max(rel_tol, 1e-6), name="Z_fixed")
        emp_order = {e.employee_id: i for i, e in enumerate(spec.employees)}
        tie = coptpy.quicksum((d * 1000 + emp_order[e]) * var
                              for (j, e, d), var in bundle.x.items())
        tie += coptpy.quicksum((i + 1) * bundle.z[(t.task_id, r.route_id)]
                               for t in spec.tasks for i, r in enumerate(t.routes))
        model.setObjective(tie, COPT.MINIMIZE)
        print("[tie-break stage] SECOND solve. Its objective is a lexicographic index "
              "(day_index*1000 + employee_index, plus route index), NOT money: the number COPT "
              "prints for this stage is not comparable with Z and is not the cost. Z is held by "
              "the row Z_fixed <= Z* + tolerance. The run's cost figure is the one computed from "
              "the returned schedule.", flush=True)
        model.solve()
        if int(model.status) != COPT.OPTIMAL or not model.getAttr("HasMipSol"):
            return chosen_x, chosen_z, overtime, (
                "tie-break: second stage did not solve to optimality (raw MIP status %d); the "
                "first solution is kept and its overtime map is unchanged"
                % int(model.status))
        x2 = {k: int(round(v.x)) for k, v in bundle.x.items() if round(v.x) == 1}
        z2 = {k: int(round(v.x)) for k, v in bundle.z.items() if round(v.x) == 1}
        o2 = {k: (Decimal("0") if v.x <= 1e-9 else D(v.x)) for k, v in bundle.o.items()}
        cost = _cost_components(spec, z2, o2)["objective_total_hkd"]
        second_status = int(model.status)
        second_obj = float(model.objval) if model.getAttr("HasMipSol") else None
        if abs(float(cost) - objval) <= max(rel_tol, 1e-6) * max(1.0, abs(objval)):
            return x2, z2, o2, (
                "tie-break: lexicographic (day_index, employee_id, route_id) applied; "
                "second-solve raw MIP status %d, second-solve objective %r in index units (not "
                "money, not comparable with Z); recomputed Z unchanged at %.6f"
                % (second_status, second_obj, float(cost)))
        return chosen_x, chosen_z, overtime, (
            "tie-break: second stage changed Z to %.6f; first solution kept" % float(cost))
    except Exception as exc:
        return chosen_x, chosen_z, overtime, (
            "tie-break: failed (%s: %s); first solution kept with its own overtime map"
            % (type(exc).__name__, exc))


def _z_objective(spec, bundle):
    """The Z expression, from the one helper that also builds row (G) and the objective."""
    terms = _z_terms(spec, bundle)
    return terms["overtime"] + terms["outsourcing"] + terms["surcharge"] + terms["internal"]


def _report_schedule(spec: AdaptedSpec, chosen_x, chosen_z, overtime):
    """Turn index sets into the §11.7 records, attributing overtime by the documented rule."""
    by_task: Dict[str, Dict[str, Any]] = {}
    for (task_id, emp_id, day) in chosen_x:
        by_task[task_id] = {"mode": "in_house", "employee_id": emp_id, "day_index": day}
    for (task_id, route_id) in chosen_z:
        by_task[task_id] = {"mode": "outsourced", "route_id": route_id}

    # Overtime attribution (display only, §5.1): regular hours first, then overtime, ascending
    # task_id, per employee-day.  It never changes a day total and never changes Z.
    day_tasks: Dict[Tuple[str, int], List[str]] = {}
    for task_id, choice in by_task.items():
        if choice["mode"] == "in_house":
            day_tasks.setdefault((choice["employee_id"], choice["day_index"]), []).append(task_id)
    attributed: Dict[str, Decimal] = {t: Decimal("0") for t in by_task}
    for (emp_id, _day), task_ids in day_tasks.items():
        emp = spec.employee(emp_id)
        remaining_regular = D(emp.cap_reg)
        for task_id in sorted(task_ids):
            hours = D(spec.task(task_id).hours)
            regular_part = min(remaining_regular, hours)
            remaining_regular -= regular_part
            attributed[task_id] = hours - regular_part

    schedule: List[Dict[str, Any]] = []
    for task in spec.tasks:
        choice = by_task.get(task.task_id)
        if choice is None:
            continue
        common = {
            "task_id": task.task_id,
            "client_id": task.client_id,
            "deadline_basis": task.deadline_basis,
            "deadline_date": task.deadline_date,
            "deadline_snapped": task.deadline_snapped,
            "deadline_snap_days": task.deadline_snap_days,
        }
        if task.statutory_deadline_date is not None:
            common["statutory_deadline_date"] = task.statutory_deadline_date
        if task.deadline_buffer_days is not None:
            common["deadline_buffer_days"] = task.deadline_buffer_days
        if choice["mode"] == "in_house":
            emp = spec.employee(choice["employee_id"])
            internal_cost = task.internal_cost_hkd()
            record = dict(common)
            record.update({
                "mode": "in_house",
                "employee_id": choice["employee_id"],
                "day_index": choice["day_index"],
                "work_date": spec.day_date(choice["day_index"]),
                "hours": task.hours,
                "overtime_hours_attributed": _hours(attributed[task.task_id]),
                # D-188: the four Z components stay separable per task. `cost_contribution_hkd` keeps its
                # meaning -- this task's contribution to Z -- so it now includes the internal term when the
                # rate is stated, and every component it is made of is also named on the record.
                "overtime_cost_hkd": _cents(attributed[task.task_id] * D(_rate(emp))),
                "internal_cost_per_hour_hkd": task.internal_cost_per_hour_hkd,
                "internal_cost_hkd": internal_cost,
                "internal_cost_activated": task.has_internal_cost(),
                "surcharge_hkd": 0.0,
                "surcharge_activated": False,
                "cost_contribution_hkd": _cents(attributed[task.task_id] * D(_rate(emp)) + D(internal_cost)),
            })
            schedule.append(record)
        else:
            route = next(r for r in task.routes if r.route_id == choice["route_id"])
            effective = task.effective_price(route)
            surcharge = route.surcharge()
            record = dict(common)
            record.update({
                "mode": "outsourced",
                "route_id": route.route_id,
                "provider_id": route.provider_id,
                # The list price stays on the record as the document's own figure; the price that actually
                # enters Z is named separately so a reader can see whether an override applied.
                "package_price_hkd": route.package_price_hkd,
                "effective_outsourcing_price_hkd": effective,
                "price_override_applied": task.has_price_override(),
                "surcharge_hkd": surcharge,
                "surcharge_activated": route.surcharge_hkd is not None,
                "internal_cost_hkd": 0.0,
                "internal_cost_activated": False,
                "intake_date": route.intake_date,
                "promised_completion_date": route.promised_completion_date,
                "day_index": route.done_index,
                "hours": 0.0,
                "overtime_hours_attributed": 0.0,
                "overtime_cost_hkd": 0.0,
                "cost_contribution_hkd": _cents(D(effective) + D(surcharge)),
            })
            schedule.append(record)

    workload: Dict[Tuple[str, int], Decimal] = {}
    for task_id, choice in by_task.items():
        if choice["mode"] == "in_house":
            key = (choice["employee_id"], choice["day_index"])
            workload[key] = workload.get(key, Decimal("0")) + D(spec.task(task_id).hours)

    utilisation: List[Dict[str, Any]] = []
    for emp in spec.employees:
        for day in range(1, spec.N + 1):
            w = workload.get((emp.employee_id, day), Decimal("0"))
            o = overtime.get((emp.employee_id, day), Decimal("0"))
            utilisation.append({
                "employee_id": emp.employee_id,
                "day_index": day,
                "work_date": spec.day_date(day),
                "available": day in set(emp.available_day_indices),
                "workload_hours": _hours(w),
                "regular_hours_used": _hours(min(w, D(emp.cap_reg))),
                "overtime_hours": _hours(o),
                "cap_reg": emp.cap_reg,
                "cap_ot": emp.cap_ot,
                "rate_ot": emp.rate_ot,
                "overtime_cost_hkd": _cents(_dec(_rate(emp)) * o),
            })

    components = _cost_components(spec, chosen_z, overtime)
    recomputed = {name: _money(value) for name, value in components.items()}
    return schedule, utilisation, recomputed


def _activated(spec: AdaptedSpec) -> Dict[str, bool]:
    """Which of the four Z terms this instance can make non-zero, read from the document's own facts.

    `False` means "this instance has no such column or no such leaf", not "the term happened to be 0 in the
    schedule": a surcharge of 0.00 that the document states is `activated: true` with a zero contribution,
    and an absent surcharge leaf is `activated: false`. Keeping the two apart is the point — one is a fact
    about the document, the other would be a fact about one particular optimum.
    """
    return {
        "overtime": any(emp.cap_ot > 0 for emp in spec.employees),
        "outsourcing": any(task.routes for task in spec.tasks),
        "outsourcing_surcharge": any(route.surcharge_hkd is not None
                                     for task in spec.tasks for route in task.routes),
        "internal_processing": any(task.internal_cost_per_hour_hkd is not None for task in spec.tasks),
    }


def _declared_leaves(spec: AdaptedSpec) -> Dict[str, int]:
    """How many of the optional cost leaves the document actually states (0 = every extension is off)."""
    return {
        "routes_with_surcharge": sum(1 for task in spec.tasks for route in task.routes
                                    if route.surcharge_hkd is not None),
        "tasks_with_internal_cost_rate": sum(1 for task in spec.tasks
                                             if task.internal_cost_per_hour_hkd is not None),
        "tasks_with_price_override": sum(1 for task in spec.tasks
                                        if task.price_override_hkd is not None),
    }


def _cost_report(spec: AdaptedSpec, recomputed: Optional[Dict[str, Any]], note: Optional[str]):
    """Three reporting lines, never merged (§6.3) -- and no saving attributed to scheduling."""
    salaries = [D(e.salary_hkd_per_period) for e in spec.employees if e.salary_hkd_per_period is not None]
    fees_with = [t for t in spec.tasks if t.statutory_filing_fee_hkd is not None]
    fees_without = [t for t in spec.tasks if t.statutory_filing_fee_hkd is None]
    fees_subtotal = sum((D(t.statutory_filing_fee_hkd) for t in fees_with), Decimal("0"))
    report: Dict[str, Any] = {
        "committed_salary": {
            "amount_hkd": (float(sum(salaries, Decimal("0"))) if salaries else None),
            "employee_count_with_supplied_salary": len(salaries),
            "treatment": "committed cost, reported unchanged; not in Z, not a saving created by "
                         "scheduling (MODEL_NOTE §6.2)",
        },
        "fixed_statutory_filing_fees": {
            # FT-17 item D: partial information is reported AS partial. The subtotal of what the document
            # supplied is always shown, the tasks whose fee is missing are named, the coverage is stated, and
            # the COMPLETE total stays UNCHECKED. A fee nobody supplied is never counted as 0 -- that would
            # silently claim "no fee applies" -- so `amount_hkd` is None whenever one task is missing.
            "amount_hkd": (float(fees_subtotal) if fees_with and not fees_without else None),
            "complete_total_state": ("SUPPLIED" if not fees_without else "UNCHECKED"),
            "supplied_subtotal_hkd": float(fees_subtotal),
            "tasks_with_supplied_fee": len(fees_with),
            "tasks_with_unsupplied_fee": len(fees_without),
            "tasks_with_unsupplied_fee_ids": [t.task_id for t in fees_without],
            "coverage": {
                "tasks_total": len(spec.tasks),
                "tasks_with_supplied_fee": len(fees_with),
                "text": "%d of %d task(s) supplied" % (len(fees_with), len(spec.tasks)),
            },
            "treatment": "fixed per filing, non-differential; not in Z, not a saving.  Where no fee "
                         "was supplied the value stays UNVERIFIED and is not totalled as zero (R4 / "
                         "owner decision P-3). Where SOME were supplied, `supplied_subtotal_hkd` is the "
                         "subtotal of those and `amount_hkd` remains null with "
                         "`complete_total_state: UNCHECKED` (FT-17 item D)",
        },
        "incremental_scheduling_cost": {
            "objective_total_hkd": (recomputed or {}).get("objective_total_hkd"),
            "overtime_total_hkd": (recomputed or {}).get("overtime_total_hkd"),
            "outsourcing_total_hkd": (recomputed or {}).get("outsourcing_total_hkd"),
            "surcharge_total_hkd": (recomputed or {}).get("surcharge_total_hkd"),
            "internal_processing_total_hkd": (recomputed or {}).get("internal_processing_total_hkd"),
            "components_activated": _activated(spec),
            "declared_leaves": _declared_leaves(spec),
            "definition": "Z = overtime cost + outsourcing cost at the effective price + outsourcing "
                          "surcharge + variable internal processing cost. Four terms (D-188, RF-6A-001): "
                          "the outsourcing term is `routes[].package_price_hkd`, replaced by "
                          "`tasks[].outsourcing.price_override_hkd` when that is stated (replaced, never "
                          "added); the surcharge is charged only for the selected route; the internal term "
                          "is `internal_cost_per_hour_hkd x duration_hours` and is charged only when the "
                          "task is done in house. Fixed salaries and statutory filing fees stay outside Z "
                          "and are reported separately below (MODEL_NOTE §6.1-§6.3)",
            "absent_field_semantics": "An absent optional leaf is the extension switched off at exactly "
                                      "0.00 HKD. That is declared behaviour of D-188, not a default filled "
                                      "in by this layer: the document states no value, so no value is "
                                      "charged, and no `_sources` pointer is required for a leaf that does "
                                      "not exist. A leaf that IS stated must be well formed, in range, "
                                      "2 dp and cited (M-BLK-12 / M-BLK-16).",
        },
        "budget_hkd": spec.budget_hkd,
        "residual_budget_hkd": (
            None if not recomputed or recomputed.get("objective_total_hkd") is None
            else float(D(spec.budget_hkd) - D(recomputed["objective_total_hkd"]))),
    }
    if note:
        report["note"] = note
    return report
