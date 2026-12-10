"""Loading and gating the two documents the checker is allowed to see (VERIFICATION_SPEC §2.1).

Two inputs, nothing else: the confirmed specification and a candidate schedule. No flag, environment
variable or keyword argument can weaken, disable or reorder a check, and there is no "assume valid" mode.
Anything the checker needs that neither document supplies is `INVALID_INPUT`, never a default.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from datetime import timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from .derive import InputError, ParameterSet, decimal_of, parse_date
from .vocabulary import LAYER_FIELD, LAYER_VERDICT, is_verdict_word

GAP_KINDS = ("absolute", "relative")

# D-029 fixed the gap key names because no document ever defined them. These spellings were previously
# accepted as aliases; accepting them still would defeat the point of a contract check.
GAP_ALIASES = {
    "gap": "gap_absolute",
    "gap_abs": "gap_absolute",
    "relative_gap": "gap_relative",
    "tolerance": "gap_tolerance",
    "declared_tolerance": "gap_tolerance",
}

COST_FIELDS = (
    "overtime_total_hkd",
    "outsourcing_total_hkd",
    "incremental_total_hkd",
    "committed_salary_hkd",
    "statutory_fees_hkd",
)

# F-12 / D-184: the shipped result document reports its incremental cost block under
# `cost_report.incremental_scheduling_cost`, whose total field is `objective_total_hkd` (defined there as
# "Z = overtime cost + approved outsourcing cost; exactly two terms"). It is a *claimed* total, so it is
# reconciled against the recomputation like the other two terms -- it is never used as one.
INCREMENTAL_COST_FIELDS = (
    "objective_total_hkd",
    "overtime_total_hkd",
    "outsourcing_total_hkd",
    # D-188: the two extension terms. Read when a record states them, so a claimed figure is reconciled
    # against the recomputation instead of being ignored; absent in every two-term record.
    "surcharge_total_hkd",
    "internal_processing_total_hkd",
)

STATUS_CODES = (
    "OPTIMAL_PROVEN",
    "FEASIBLE_NOT_PROVEN",
    "INFEASIBLE_PROVEN",
    "TIME_LIMIT_NO_SOLUTION",
    "NO_INCUMBENT_OTHER",
)


def _hashable(value):
    """Render the document back into the JSON shapes the hash is defined over.

    `load_json` parses numbers as `Decimal` so that comparisons are exact; the *hash* however is defined
    over the document's JSON numbers, so a `Decimal` is rendered through the same shortest-round-trip form
    `json` uses for a float. Doing it here keeps one loader (exact) and one canonical form (comparable).
    """
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return dict((key, _hashable(item)) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return [_hashable(item) for item in value]
    return value


def canonical_json(document: Dict) -> str:
    """Canonical form used for hashing: sorted keys, no insignificant whitespace, UTF-8.

    Re-implemented here rather than imported: the hash is the checker's only coupling to the producer, and
    it has to be computed by code the checker owns (VERIFICATION_SPEC §2.6).
    """
    return json.dumps(_hashable(document), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(document: Dict) -> str:
    body = dict((key, value) for key, value in document.items() if key != "content_hash")
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def load_json(path: str) -> Dict:
    with open(path, "r") as handle:
        # parse_float=Decimal keeps `9.4` exactly 9.4 instead of the nearest binary double, which is what
        # makes the exact comparisons of §11.8 achievable rather than idealistic.
        return json.load(handle, parse_float=Decimal)


# --------------------------------------------------------------------------------------------------


class GateFailure(Exception):
    """The document is not usable. Carries the reason so the verdict can name it."""

    def __init__(self, reason: str, detail: str) -> None:
        Exception.__init__(self, "%s: %s" % (reason, detail))
        self.reason = reason
        self.detail = detail


def gate_spec(spec: Dict) -> ParameterSet:
    """Checks the specification is what it claims to be, then reads it (VERIFICATION_SPEC §2.1).

    Deliberately a *second* implementation of these rules rather than a call into the adapter's validator:
    a candidate schedule may arrive from a baseline or from a hand, and the gate must not depend on the code
    that produced the schedule being checked.
    """
    if not isinstance(spec, dict):
        raise GateFailure("SCHEMA_INVALID", "the specification is not a JSON object")
    status = spec.get("status")
    if status != "confirmed":
        raise GateFailure("UNCONFIRMED_INPUT", "status is %r; only 'confirmed' is processed" % (status,))
    stated = spec.get("content_hash")
    if not isinstance(stated, str) or len(stated) != 64:
        raise GateFailure("UNCONFIRMED_INPUT", "content_hash is missing or not a SHA-256 digest")
    recomputed = content_hash(spec)
    if recomputed != stated.lower():
        raise GateFailure(
            "HASH_MISMATCH",
            "stated content_hash %s does not recompute; recomputed %s means the document changed after "
            "confirmation" % (stated[:12], recomputed[:12]),
        )
    clients = [task.get("client_id") for task in spec.get("tasks") or []]
    duplicates = sorted(set(client for client in clients if clients.count(client) > 1))
    if duplicates:
        raise GateFailure("DUPLICATE_CLIENT", "client_id repeated across tasks: %r" % (duplicates,))
    try:
        parameters = ParameterSet(spec)
    except InputError as error:
        raise GateFailure("SCHEMA_INVALID", str(error))
    for task_id in parameters.task_order:
        task = parameters.tasks[task_id]
        if task.statutory is not None and task.buffer is not None:
            allowed = task.statutory - timedelta(days=task.buffer)
            if task.deadline > allowed:
                raise GateFailure(
                    "DEADLINE_RELAXED",
                    "task %s: deadline_date %s is later than statutory_deadline_date − buffer = %s"
                    % (task_id, task.deadline.isoformat(), allowed.isoformat()),
                )
    return parameters


# --------------------------------------------------------------------------------------------------


def _pick(record: Dict, names: Tuple[str, ...]) -> Tuple[Optional[Any], Optional[str]]:
    for name in names:
        if name in record and record[name] is not None:
            return record[name], name
    return None, None


class Assignment(object):
    """One per-task entry of a candidate schedule (MODEL_NOTE §11.7a), read defensively."""

    def __init__(self, record: Dict, position: int) -> None:
        if not isinstance(record, dict):
            raise GateFailure("SCHEMA_INVALID", "schedule[%d] is not an object" % position)
        self.raw = record
        self.task_id = record.get("task_id")
        if not isinstance(self.task_id, str) or not self.task_id:
            raise GateFailure("SCHEMA_INVALID", "schedule[%d] has no task_id" % position)
        mode = record.get("mode")
        if mode not in ("in_house", "outsourced"):
            raise GateFailure(
                "SCHEMA_INVALID",
                "schedule[%s].mode is %r; MODEL_NOTE §11.7 admits exactly 'in_house' or 'outsourced'"
                % (self.task_id, mode),
            )
        self.mode = mode
        if mode == "in_house":
            self.employee_id = record.get("employee_id")
            if not isinstance(self.employee_id, str) or not self.employee_id:
                raise GateFailure("SCHEMA_INVALID", "schedule[%s].employee_id is missing" % self.task_id)
            self.work_date: Optional[date] = parse_date(
                record.get("work_date"), "schedule[%s].work_date" % self.task_id
            )
            self.hours = decimal_of(record.get("hours"), "schedule[%s].hours" % self.task_id)
            attributed = record.get("overtime_hours_attributed")
            self.overtime_attributed: Optional[Decimal] = (
                None
                if attributed is None
                else decimal_of(attributed, "schedule[%s].overtime_hours_attributed" % self.task_id)
            )
            self.day_index = record.get("day_index")
            self.route_id = None
            self.price = None
        else:
            self.route_id = record.get("route_id")
            if not isinstance(self.route_id, str) or not self.route_id:
                raise GateFailure("SCHEMA_INVALID", "schedule[%s].route_id is missing" % self.task_id)
            price = record.get("package_price_hkd")
            self.price = None if price is None else decimal_of(price, "schedule[%s].package_price_hkd" % self.task_id)
            self.employee_id = None
            self.work_date = None
            self.hours = None
            self.overtime_attributed = None
            self.day_index = None
            # The record must say what it promised (MODEL_NOTE §11.7a: "fixes DEF-04").
            self.intake_date: Optional[date] = (
                None
                if record.get("intake_date") is None
                else parse_date(record.get("intake_date"), "schedule[%s].intake_date" % self.task_id)
            )
            self.completion_date: Optional[date] = (
                None
                if record.get("promised_completion_date") is None
                else parse_date(
                    record.get("promised_completion_date"),
                    "schedule[%s].promised_completion_date" % self.task_id,
                )
            )
        self.claimed_deadline: Optional[date] = (
            None
            if record.get("deadline_date") is None
            else parse_date(record.get("deadline_date"), "schedule[%s].deadline_date" % self.task_id)
        )
        self.claimed_basis = record.get("deadline_basis")
        self.claimed_cost = (
            None
            if record.get("cost_contribution_hkd") is None
            else decimal_of(record.get("cost_contribution_hkd"), "schedule[%s].cost_contribution_hkd" % self.task_id)
        )


class Utilisation(object):
    """One per-(employee, date) entry of the utilisation block (MODEL_NOTE §11.7b)."""

    def __init__(self, record: Dict, position: int) -> None:
        if not isinstance(record, dict):
            raise GateFailure("SCHEMA_INVALID", "utilisation[%d] is not an object" % position)
        self.employee_id = record.get("employee_id")
        if not isinstance(self.employee_id, str) or not self.employee_id:
            raise GateFailure("SCHEMA_INVALID", "utilisation[%d] has no employee_id" % position)
        self.work_date = parse_date(record.get("work_date"), "utilisation[%d].work_date" % position)
        self.reported_overtime = None
        if record.get("overtime_hours") is not None:
            self.reported_overtime = decimal_of(
                record.get("overtime_hours"), "utilisation[%d].overtime_hours" % position
            )
        self.reported_load = None
        if record.get("workload_hours") is not None:
            self.reported_load = decimal_of(
                record.get("workload_hours"), "utilisation[%d].workload_hours" % position
            )
        self.reported_cost = None
        if record.get("overtime_cost_hkd") is not None:
            self.reported_cost = decimal_of(
                record.get("overtime_cost_hkd"), "utilisation[%d].overtime_cost_hkd" % position
            )


class Candidate(object):
    """A result as the producer hands it over (MODEL_NOTE §11.7, §11.4)."""

    def __init__(self, document: Dict, require_contract: bool = True) -> None:
        if not isinstance(document, dict):
            raise GateFailure("SCHEMA_INVALID", "the candidate is not a JSON object")
        # A verdict handed back in as a result record is refused by its layer marker (D-035), not read across
        # the boundary: the two documents have different vocabularies and the marker says which one this is.
        if document.get(LAYER_FIELD) == LAYER_VERDICT:
            raise GateFailure(
                "SCHEMA_INVALID",
                "this document is a checker verdict (%s=%r), not a producer result record: it is layer 2, and "
                "only a layer-1 record with a MODEL_NOTE §11.4 status can be judged"
                % (LAYER_FIELD, LAYER_VERDICT),
            )
        self.raw = document
        self.spec_version = document.get("spec_version")
        hash_value, hash_field = _pick(document, ("input_sha256", "content_hash", "spec_sha256", "input_hash"))
        self.spec_hash = hash_value
        self.spec_hash_field = hash_field
        self.status = document.get("status")
        if is_verdict_word(self.status):
            # Refused, never defaulted. `status: "RECORD_MALFORMED"` is not a slightly wrong status; it is a
            # verdict word in a status position, and the honest reading is "these two documents were swapped".
            raise GateFailure(
                "SCHEMA_INVALID",
                "status %r is a checker verdict word, not one of MODEL_NOTE §11.4's five outcome codes %r: a "
                "verdict belongs in the verdict field of a layer-2 object, never in a producer's status"
                % (self.status, list(STATUS_CODES)),
            )
        if self.status not in STATUS_CODES:
            raise GateFailure(
                "SCHEMA_INVALID",
                "status %r is not one of MODEL_NOTE §11.4's five outcome codes %r; a bare solver field word "
                "(e.g. 'stopped') is not an outcome" % (self.status, list(STATUS_CODES)),
            )
        objective, _ = _pick(document, ("objective_value", "objective", "z", "z_star", "reported_objective"))
        self.objective = None if objective is None else decimal_of(objective, "objective_value")
        bound, _ = _pick(document, ("best_bound", "bound"))
        self.best_bound = None if bound is None else decimal_of(bound, "best_bound")
        for wrong, right in GAP_ALIASES.items():
            if document.get(wrong) is not None:
                raise GateFailure(
                    "SCHEMA_INVALID",
                    "gap field %r is not in the contract; the defined name is %r (D-029). Accepting several "
                    "spellings would let a producer emit the wrong one and pass, which is the opposite of what a "
                    "contract check is for" % (wrong, right),
                )
        self.gap = None if document.get("gap_absolute") is None else decimal_of(document["gap_absolute"], "gap_absolute")
        self.gap_field = "gap_absolute" if document.get("gap_absolute") is not None else None
        self.gap_relative = (
            None if document.get("gap_relative") is None else decimal_of(document["gap_relative"], "gap_relative")
        )
        # D-030 ruling 2: the declared tolerance is a parameter setting, not a gap field. `parameter_settings.
        # RelGap` is the home; a top-level statement is read but flagged as a misplaced restatement, and a
        # disagreement between the two is *reported*, never reconciled (the record is then inconsistent
        # evidence, which is a different finding from a wrong gap).
        self.key_present = frozenset(document.keys())
        settings = document.get("parameter_settings")
        self.parameter_settings: Dict = settings if isinstance(settings, dict) else {}
        self.rel_gap = (
            None if self.parameter_settings.get("RelGap") is None
            else decimal_of(self.parameter_settings["RelGap"], "parameter_settings.RelGap")
        )
        top_level = (
            None if document.get("gap_tolerance") is None else decimal_of(document["gap_tolerance"], "gap_tolerance")
        )
        self.top_level_tolerance = top_level
        self.tolerance_conflict = (
            self.rel_gap is not None and top_level is not None and self.rel_gap != top_level
        )
        if self.rel_gap is not None:
            self.gap_tolerance = self.rel_gap
            self.tolerance_source = "parameter_settings.RelGap"
        elif top_level is not None:
            self.gap_tolerance = top_level
            self.tolerance_source = "gap_tolerance (top level; D-030 ruling 2 puts this in parameter_settings)"
        else:
            self.gap_tolerance = None
            self.tolerance_source = None
        # D-029 makes `has_incumbent` a required field of a result record; D-034 forbids reading "absent" as
        # "null". Until D-038 this side only *read* the key, so a producer could omit it and nothing failed —
        # which is how the baseline's record came to lack it while every solver record carried it. A required
        # field with no enforcement is a convention, and conventions are what drift.
        # D-038 ruling 1: the gate is a BOUNDARY rule. It applies where an external record enters — read from a
        # file, or handed in by a consumer — and not to a record the checker builds for its own reasoning. The
        # witness that refutes an infeasibility claim is synthetic: it carries no bound and no gap, so making it
        # satisfy a producer's submission contract would force it to claim what it has no basis for, and it
        # would stop being a witness. A required-field gate that every internal record must also satisfy does
        # not make the checker stricter; it breaks the checker's own arguments.
        self.contract_enforced = require_contract
        if require_contract:
            if "has_incumbent" not in document:
                raise GateFailure(
                    "SCHEMA_INVALID",
                    "has_incumbent is missing: it is a required field of a result record (D-029, D-038); an absent "
                    "key is not the same as a null value (D-034)",
                )
            if not isinstance(document.get("has_incumbent"), bool):
                raise GateFailure(
                    "SCHEMA_INVALID",
                    "has_incumbent must be true or false, got %r" % (document.get("has_incumbent"),),
                )
        self.has_incumbent_declared = document.get("has_incumbent")
        # D-029: the two-gaps divergence is carried in the record so it is read, not reconstructed.
        self.gap_kind_used = document.get("gap_kind_used")
        if self.gap_kind_used is not None and self.gap_kind_used not in GAP_KINDS:
            raise GateFailure(
                "SCHEMA_INVALID",
                "gap_kind_used %r is not one of %r (D-029; MODEL_NOTE §11.5 defines the two gap kinds)"
                % (self.gap_kind_used, list(GAP_KINDS)),
            )
        self.copt_reported_gap = (
            None if document.get("copt_reported_gap") is None
            else decimal_of(document["copt_reported_gap"], "copt_reported_gap")
        )
        self.permitted_claim = document.get("permitted_claim")
        schedule, _ = _pick(document, ("schedule", "assignments", "plan"))
        self.has_schedule = isinstance(schedule, list) and len(schedule) > 0
        self.assignments: List[Assignment] = []
        if isinstance(schedule, list):
            for position, record in enumerate(schedule):
                self.assignments.append(Assignment(record, position))
        elif schedule is not None:
            raise GateFailure("SCHEMA_INVALID", "schedule must be a list, got %r" % (type(schedule).__name__,))
        utilisation, _ = _pick(document, ("utilisation", "utilization", "utilisation_by_day"))
        self.utilisation: List[Utilisation] = []
        if isinstance(utilisation, list):
            for position, record in enumerate(utilisation):
                self.utilisation.append(Utilisation(record, position))
        else:
            self.utilisation = []
        cost = document.get("cost")
        self.cost: Dict[str, Decimal] = {}
        # F-14 / D-185: where each claimed figure was actually read from, so a failure message can name the
        # real location instead of guessing (RF-4A-053 F2: `cost.objective_total_hkd` names no key that exists).
        self.cost_origin: Dict[str, str] = {}
        if isinstance(cost, dict):
            for field in COST_FIELDS:
                if cost.get(field) is not None:
                    self.cost[field] = decimal_of(cost.get(field), "cost." + field)
                    self.cost_origin[field] = "cost"
        # F-12 / D-184: a current-format record carries no `cost` key at all, so the historical read above
        # left self.cost empty and check_cost's field reconciliation silently did nothing. The canonical
        # location is cost_report.incremental_scheduling_cost; `cost` is kept only for older records.
        self.cost_source: str = "cost" if self.cost else "none"
        self.reported_budget: Optional[Decimal] = None
        self.reported_residual: Optional[Decimal] = None
        cost_report = document.get("cost_report")
        if isinstance(cost_report, dict):
            block = cost_report.get("incremental_scheduling_cost")
            if isinstance(block, dict):
                for field in INCREMENTAL_COST_FIELDS:
                    if block.get(field) is not None:
                        self.cost[field] = decimal_of(
                            block.get(field), "cost_report.incremental_scheduling_cost." + field
                        )
                        self.cost_origin[field] = "cost_report.incremental_scheduling_cost"
                        self.cost_source = "cost_report.incremental_scheduling_cost"
            if cost_report.get("budget_hkd") is not None:
                self.reported_budget = decimal_of(cost_report.get("budget_hkd"), "cost_report.budget_hkd")
            if cost_report.get("residual_budget_hkd") is not None:
                self.reported_residual = decimal_of(
                    cost_report.get("residual_budget_hkd"), "cost_report.residual_budget_hkd"
                )
        claims = document.get("claims") or {}
        self.claims = claims if isinstance(claims, dict) else {}
        self.infeasibility = document.get("infeasibility") or {}

    def by_task(self) -> Dict[str, List[Assignment]]:
        grouped: Dict[str, List[Assignment]] = {}
        for assignment in self.assignments:
            grouped.setdefault(assignment.task_id, []).append(assignment)
        return grouped


def stale_reason(spec: Dict, candidate: Candidate) -> Optional[str]:
    """`STALE_INPUT`: the schedule was produced against a different version of the specification."""
    problems = []
    if candidate.spec_version is not None and spec.get("spec_version") not in (None, candidate.spec_version):
        problems.append(
            "candidate spec_version %r != specification %r"
            % (candidate.spec_version, spec.get("spec_version"))
        )
    if isinstance(candidate.spec_hash, str) and candidate.spec_hash.lower() != (spec.get("content_hash") or "").lower():
        problems.append(
            "candidate %s %s != specification content_hash %s"
            % (candidate.spec_hash_field, candidate.spec_hash[:12], (spec.get("content_hash") or "")[:12])
        )
    return "; ".join(problems) if problems else None
