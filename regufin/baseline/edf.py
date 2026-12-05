"""Deterministic earliest-deadline-first baseline (RF-4-004).

A *producer*, not a verifier. It reads a confirmed specification, builds one schedule by a fixed rule, and
emits a result document of exactly the form the independent checker already accepts — so the checker judges it
with no special case, and "the baseline was checked by the same checker" is a true sentence rather than a hope.

Independence, in the direction that matters here: this module imports **neither** `coptpy`, **nor**
`regufin.model`, **nor** the adapter, **nor** the checker (`regufin.verify`). It re-derives the cost
arithmetic from the specification and emits a record. A baseline that asked the checker how to be valid would
be measuring nothing.

The rule, in full, because "deterministic" means "specified", not "reproducible on my machine":

1. **Order.** Tasks are sorted by `deadline_date`, then by `task_id`. That is the whole ordering rule; there is
   no priority field, no duration tie-break, no insertion order.
2. **Earliest regular placement.** For each task in that order, scan the admissible working days in date
   order (`ready_date <= day <= deadline_date`), and on each day the employees in `employee_id` order. Take the
   first (day, employee) that can hold the whole package inside that employee's *regular* hours on that day.
   Regular time costs nothing incremental, so it is always taken when it exists — earlier days first, because
   an early placement leaves the later days free.
3. **Otherwise, the cheaper of overtime and outsourcing**, as an explicit incremental cost. The overtime
   placement's cost is the change in `max(0, W - cap_reg) x rate` on that employee-day; the route's cost is the
   approved package price. Ties go to overtime (in-house, no committed package). Ties among equal-cost
   placements go to the earlier day, then the smaller `employee_id` / `route_id`.
4. **Atomicity.** One task is one entry: one employee on one working day holding the whole duration, or one
   route. Nothing is split, ever, and nothing is moved once placed.
5. **Budget.** A placement whose cost would take the running incremental total past
   `budget.approved_amount_hkd` is not admissible; if every remaining option is barred by the budget the task
   fails with reason `BUDGET`.
6. **No backtracking, no search.** Tasks are visited once, in order. There is no revisit, no repair, no
   interchange, no branch and bound. If a task cannot be placed the construction **stops and reports failure**
   with the reason and the task id — it does not try to be clever, and it never calls its failure a proof.

A failure here is a statement about *this rule*, not about the instance: the greedy constructor failing says
nothing about whether a feasible schedule exists. `construct()` therefore reports status `NO_INCUMBENT_OTHER`
and labels the cause `HEURISTIC_FAILURE_*`, and the docstring of every failure message repeats the distinction
in words. Proving infeasibility is the solver's job (and the checker's to corroborate); it is never the
baseline's.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

__all__ = ["construct", "construct_json", "record_digest", "RULES"]

# The rule, as data, so a report can quote it without paraphrasing code.
RULES = (
    "order: deadline_date, then task_id",
    "placement: earliest working day, then employee_id, inside regular hours",
    "escalation: cheaper of (incremental overtime) and (approved route price); ties to overtime",
    "atomicity: one task = one entry; never split, never moved",
    "budget: a placement may not take the running total past the approved amount",
    "search: none; on failure the construction stops and reports which task it could not place",
)


# ------------------------------------------------------------------------------------------------
# reading the specification (own parser: this producer does not import the checker)
# ------------------------------------------------------------------------------------------------


def _num(value, where: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError("%s must be a number, got %r" % (where, value))
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    return Decimal(value)


def _day(value, where: str) -> date:
    if not isinstance(value, str):
        raise ValueError("%s must be an ISO date, got %r" % (where, value))
    return date.fromisoformat(value)


def _money(value: Decimal) -> str:
    """Money **inside prose** (a failure detail, a utilisation line). Not a contract field."""
    return str(value.quantize(Decimal("0.01")))


def _json_num(value: Decimal) -> float:
    """Money as a consumer-facing **JSON number**.

    `CANONICAL_RESULT_CONTRACT.md` §3.6: a money leaf that is not a JSON number is `MONEY_NOT_A_NUMBER`, and
    "no string is parsed into a number". Two decimals exactly, as the specification's values are, so the value
    is unchanged by the change of type — `400.00` the string and `400.0` the number are the same money.
    """
    return float(value.quantize(Decimal("0.01")))


class _Employee(object):
    def __init__(self, record: Dict) -> None:
        where = "employees[%r]" % record.get("employee_id")
        self.id = record["employee_id"]
        self.regular = _num(record.get("regular_hours_per_day"), where + ".regular_hours_per_day")
        self.cap_ot = _num(record.get("overtime_cap_hours"), where + ".overtime_cap_hours")
        rate = record.get("overtime_rate_hkd_per_hour")
        self.rate = None if rate is None else _num(rate, where + ".overtime_rate_hkd_per_hour")
        salary = record.get("salary_hkd_per_period")
        self.salary = None if salary is None else _num(salary, where + ".salary_hkd_per_period")
        self.eligible = frozenset(record.get("eligible_task_ids") or ())
        self.authorised = bool(record.get("authorised"))
        self.unavailable = frozenset(_day(value, where + ".unavailable_dates") for value in record.get("unavailable_dates") or ())

    @property
    def ceiling(self) -> Decimal:
        return self.regular + self.cap_ot

    def can_take(self, task_id: str, day: date) -> bool:
        return self.authorised and task_id in self.eligible and day not in self.unavailable


class _Calendar(object):
    """The firm's working-day rule, which the deadline derivation needs before the model exists."""

    def __init__(self, document: Dict) -> None:
        calendar = document.get("calendar") or {}
        self.weekdays = frozenset(calendar.get("working_weekdays") or (1, 2, 3, 4, 5))
        self.holidays = frozenset(
            _day(value, "calendar.non_working_dates") for value in calendar.get("non_working_dates") or ()
        )

    def is_working(self, day: date) -> bool:
        return day.isoweekday() in self.weekdays and day not in self.holidays

    def snap_backward(self, day: date) -> Tuple[date, int]:
        """M-BLK-15: a derived deadline on a non-working date moves **back**, never forward.

        Moving forward would relax a statutory deadline, which section H forbids under any wording; moving back
        is the only direction that cannot.
        """
        for offset in range(0, 400):
            candidate = day - timedelta(days=offset)
            if self.is_working(candidate):
                return candidate, offset
        raise ValueError(
            "no working day within 400 days before %s: calendar.working_weekdays is unusable" % day.isoformat()
        )


class _Task(object):
    def __init__(self, record: Dict, calendar: _Calendar) -> None:
        where = "tasks[%r]" % record.get("task_id")
        self.id = record["task_id"]
        self.client_id = record.get("client_id")
        self.hours = _num(record.get("duration_hours"), where + ".duration_hours")
        self.ready = _day(record.get("ready_date"), where + ".ready_date")
        # `deadline_date` is optional: INPUT_SCHEMA.md:97 makes it DERIVED when absent, as
        # `statutory_deadline_date - deadline_buffer_days` calendar days, then snapped backward per M-BLK-15.
        # Deriving it from the published rule (not from anyone's adapter) and echoing the arithmetic into the
        # record is what lets an auditor, and the solver's own record, be compared with it.
        supplied = record.get("deadline_date")
        statutory = record.get("statutory_deadline_date")
        buffer_days = record.get("deadline_buffer_days")
        self.buffer_days = None if buffer_days is None else int(_num(buffer_days, where + ".deadline_buffer_days"))
        if supplied is not None:
            self.deadline = _day(supplied, where + ".deadline_date")
            self.deadline_basis = "supplied"
            self.deadline_derivation = None
        elif statutory is not None:
            statutory_day = _day(statutory, where + ".statutory_deadline_date")
            buffer = self.buffer_days or 0
            unsnapped = statutory_day - timedelta(days=buffer)
            self.deadline, snapped_by = calendar.snap_backward(unsnapped)
            self.deadline_basis = "derived"
            self.deadline_derivation = "%s - %d calendar day(s) = %s%s" % (
                statutory_day.isoformat(),
                buffer,
                unsnapped.isoformat(),
                "" if snapped_by == 0 else ", snapped backward %d day(s) to the working day %s"
                % (snapped_by, self.deadline.isoformat()),
            )
        else:
            raise ValueError(
                "%s has neither deadline_date nor statutory_deadline_date; the deadline is not derivable "
                "(INPUT_SCHEMA.md BLK-08)" % where
            )
        outsourcing = record.get("outsourcing") or {}
        fee = record.get("statutory_filing_fee_hkd")
        # Reported on its own line, never inside Z (PROJECT_SPEC §2.2); `None` when the document does not
        # supply it, and never estimated — an absent fee is not zero.
        self.fee = None if fee is None else _num(fee, where + ".statutory_filing_fee_hkd")
        self.outsourcing_permitted = bool(outsourcing.get("permitted"))
        self.routes = []
        for route in outsourcing.get("routes") or ():
            if not route.get("permitted"):
                continue
            self.routes.append(
                {
                    "route_id": route["route_id"],
                    "provider_id": route.get("provider_id"),
                    "price": _num(route.get("package_price_hkd"), where + ".route.price"),
                    "intake": _day(route.get("intake_date"), where + ".route.intake_date"),
                    "completion": _day(route.get("promised_completion_date"), where + ".route.completion"),
                }
            )
        self.routes.sort(key=lambda route: (route["price"], route["route_id"]))


class _Spec(object):
    def __init__(self, document: Dict) -> None:
        self.raw = document
        self.spec_version = document.get("spec_version")
        self.content_hash = document.get("content_hash")
        window = document.get("planning_window") or {}
        self.start = _day(window.get("start_date"), "planning_window.start_date")
        self.end = _day(window.get("end_date"), "planning_window.end_date")
        self.calendar = _Calendar(document)
        self.weekdays = self.calendar.weekdays
        self.holidays = self.calendar.holidays
        budget = document.get("budget") or {}
        self.budget = _num(budget.get("approved_amount_hkd", 0), "budget.approved_amount_hkd")
        self.employees = [_Employee(record) for record in document.get("employees") or ()]
        self.employees.sort(key=lambda employee: employee.id)
        self.tasks = [_Task(record, self.calendar) for record in document.get("tasks") or ()]
        self.tasks.sort(key=lambda task: (task.deadline, task.id))
        self.days = self._working_days()

    def _working_days(self) -> List[date]:
        days = []
        day = self.start
        while day <= self.end:
            if self.calendar.is_working(day):
                days.append(day)
            day += timedelta(days=1)
        return days

    def day_index(self, day: date) -> int:
        """1-based position of `day` in the planning window, as the record format expects."""
        return (day - self.start).days + 1


# ------------------------------------------------------------------------------------------------
# the constructor
# ------------------------------------------------------------------------------------------------


class _Placement(object):
    __slots__ = ("kind", "day", "employee", "route", "cost", "overtime_after", "overtime_delta")

    def __init__(self, kind, day, employee, route, cost, overtime_after=Decimal(0), overtime_delta=Decimal(0)):
        self.kind = kind
        self.day = day
        self.employee = employee
        self.route = route
        self.cost = cost
        self.overtime_after = overtime_after
        self.overtime_delta = overtime_delta


def _overtime_of(load: Decimal, regular: Decimal) -> Decimal:
    return load - regular if load > regular else Decimal(0)


def _cost_report(spec: "_Spec", overtime_total: Decimal, outsourcing_total: Decimal,
                 incremental: Optional[Decimal]) -> Dict:
    """The canonical cost block — `CANONICAL_RESULT_CONTRACT.md` §3.1, one shape for both paths.

    Committed salaries and fixed statutory filing fees are reported **separately from** the incremental cost, and
    are never presented as savings created by scheduling (`PROJECT_SPEC.md` §2.2): the three keys exist because
    the two non-incremental figures must never be merged into `Z`. `incremental` is `None` when the rule produced
    no schedule; `null` states "not computed", where `0.00` would be an invented number.

    The inner layout mirrors the 13 shipped `run6` records field for field, because one shape in `evidence/` is
    the thing this project keeps paying for having two of. The static-fee `treatment` sentence is the one place
    it deliberately differs: `run6`'s still calls the fee value UNVERIFIED, and copying that into a brand-new
    artefact would be knowingly writing a superseded label (§3.1 of the contract leaves the inner prose to the
    producer; `docs/INPUT_SCHEMA.md:101` carries the corrected status). That string in the solver's records is
    Agent 0's pending decision (RF-C-001 P-9) and is **not** edited here.
    """
    supplied_salaries = [employee.salary for employee in spec.employees if employee.salary is not None]
    supplied_fees = [task.fee for task in spec.tasks if task.fee is not None]
    return {
        "budget_hkd": _json_num(spec.budget),
        "committed_salary": {
            "amount_hkd": _json_num(sum(supplied_salaries, Decimal(0))) if supplied_salaries else None,
            "employee_count_with_supplied_salary": len(supplied_salaries),
            "treatment": "committed cost, reported unchanged; not in Z, not a saving created by scheduling "
            "(MODEL_NOTE §6.2)",
        },
        "fixed_statutory_filing_fees": {
            "amount_hkd": _json_num(sum(supplied_fees, Decimal(0))) if supplied_fees else None,
            "tasks_with_supplied_fee": len(supplied_fees),
            "tasks_with_unsupplied_fee": len(spec.tasks) - len(supplied_fees),
            "treatment": "fixed per filing, non-differential; not in Z, not a saving. The register value is "
            "R4 = HK$105 on time (VERIFIED, docs/INPUT_SCHEMA.md:101); only a fee the specification supplies is "
            "totalled here, and an unsupplied fee is never counted as zero. Whether the line is printed at all "
            "is owner decision P-3",
        },
        "incremental_scheduling_cost": {
            "objective_total_hkd": None if incremental is None else _json_num(incremental),
            "overtime_total_hkd": None if incremental is None else _json_num(overtime_total),
            "outsourcing_total_hkd": None if incremental is None else _json_num(outsourcing_total),
            "definition": "Z = overtime cost + approved outsourcing cost; exactly two terms (MODEL_NOTE §6.1)",
        },
        "residual_budget_hkd": None if incremental is None else _json_num(spec.budget - incremental),
    }


def _identity(spec: "_Spec") -> Dict:
    """The one canonical input address — `input.content_hash` + `input.spec_version` (contract §3.8).

    The value is the specification's own stated `content_hash`, passed through: this producer does not
    recompute it, and a consumer that wants it proved calls `verify_input_identity` with the document.
    """
    return {"content_hash": spec.content_hash, "spec_version": spec.spec_version}


def construct(document: Dict) -> Dict:
    """Build one schedule by the rule in `RULES`, or report honestly that the rule could not.

    Returns a result document in the producer's form (MODEL_NOTE §11.7). On failure it returns a no-incumbent
    record whose `cause` begins `HEURISTIC_FAILURE_`, because the greedy rule failing is not evidence about the
    instance.
    """
    spec = _Spec(document)
    loads: Dict[Tuple[str, date], Decimal] = {}
    schedule: List[Dict] = []
    unplaced: Optional[Dict] = None
    total = Decimal(0)

    for task in spec.tasks:
        days = [day for day in spec.days if task.ready <= day <= task.deadline]
        options: List[_Placement] = []

        # 1. the earliest regular-time placement: free, and it is taken whenever it exists
        regular: Optional[_Placement] = None
        for day in days:
            for employee in spec.employees:
                if not employee.can_take(task.id, day):
                    continue
                load = loads.get((employee.id, day), Decimal(0))
                if load + task.hours <= employee.regular:
                    regular = _Placement("in_house", day, employee, None, Decimal(0))
                    break
            if regular is not None:
                break
        if regular is not None:
            options.append(regular)
        else:
            # 2. overtime: the cheapest change in the overtime bill on one employee-day
            for day in days:
                for employee in spec.employees:
                    if not employee.can_take(task.id, day):
                        continue
                    load = loads.get((employee.id, day), Decimal(0))
                    after = load + task.hours
                    if after > employee.ceiling:
                        continue
                    overtime_after = _overtime_of(after, employee.regular)
                    if overtime_after > employee.cap_ot:
                        continue
                    before = _overtime_of(load, employee.regular)
                    rate = employee.rate if employee.rate is not None else Decimal(0)
                    options.append(
                        _Placement(
                            "in_house",
                            day,
                            employee,
                            None,
                            (overtime_after - before) * rate,
                            overtime_after=overtime_after,
                            overtime_delta=overtime_after - before,
                        )
                    )
            # 3. outsourcing: approved, permitted, and deliverable inside the window
            if task.outsourcing_permitted:
                for route in task.routes:
                    if route["intake"] < task.ready or route["intake"] > task.deadline:
                        continue
                    if route["completion"] > task.deadline:
                        continue
                    options.append(_Placement("outsourced", route["intake"], None, route, route["price"]))

        if not options:
            unplaced = {
                "task_id": task.id,
                "reason": "NO_ADMISSIBLE_PLACEMENT",
                "detail": "no working day in [%s, %s] holds the %s h package inside any eligible employee's "
                "regular+overtime ceiling, and no approved route delivers it by the deadline"
                % (task.ready.isoformat(), task.deadline.isoformat(), task.hours),
            }
            break

        # the deterministic choice: cheapest, overtime before outsourcing on a tie, then day, then id
        options.sort(
            key=lambda option: (
                option.cost,
                0 if option.kind == "in_house" else 1,
                option.day,
                option.employee.id if option.employee is not None else "",
                option.route["route_id"] if option.route is not None else "",
            )
        )
        chosen = None
        for option in options:
            if total + option.cost <= spec.budget:
                chosen = option
                break
        if chosen is None:
            unplaced = {
                "task_id": task.id,
                "reason": "BUDGET",
                "detail": "every admissible placement of this task would take the incremental total past the "
                "approved budget %s; the cheapest would cost %s against %s already committed"
                % (_money(spec.budget), _money(options[0].cost), _money(total)),
            }
            break

        total += chosen.cost
        if chosen.kind == "in_house":
            key = (chosen.employee.id, chosen.day)
            loads[key] = loads.get(key, Decimal(0)) + task.hours
            schedule.append(
                {
                    "task_id": task.id,
                    "mode": "in_house",
                    "employee_id": chosen.employee.id,
                    "day_index": spec.day_index(chosen.day),
                    "work_date": chosen.day.isoformat(),
                    "hours": str(task.hours),
                    "overtime_hours_attributed": str(_overtime_of(loads[key], chosen.employee.regular)),
                    "deadline_basis": task.deadline_basis,
                    "deadline_derivation": task.deadline_derivation,
                    "deadline_date": task.deadline.isoformat(),
                }
            )
        else:
            schedule.append(
                {
                    "task_id": task.id,
                    "mode": "outsourced",
                    "route_id": chosen.route["route_id"],
                    "provider_id": chosen.route.get("provider_id"),
                    "package_price_hkd": _money(chosen.route["price"]),
                    "intake_date": chosen.route["intake"].isoformat(),
                    "promised_completion_date": chosen.route["completion"].isoformat(),
                    "deadline_basis": task.deadline_basis,
                    "deadline_derivation": task.deadline_derivation,
                    "deadline_date": task.deadline.isoformat(),
                }
            )

    provenance = {
        "rule": "earliest-deadline-first, deterministic greedy constructor",
        "rules": list(RULES),
        "no_backtracking": True,
        "searched": False,
        "per_task_cost_omitted": "overtime is a per-employee-day quantity, so a per-task attribution on a "
        "shared day would be an invented number; the totals are reported instead",
        "deadlines": {
            task.id: {
                "basis": task.deadline_basis,
                "date": task.deadline.isoformat(),
                "derivation": task.deadline_derivation,
            }
            for task in spec.tasks
        },
        "deadline_rule": "an absent deadline_date is derived as statutory_deadline_date - deadline_buffer_days "
        "calendar days, then snapped BACKWARD to the previous working day (INPUT_SCHEMA.md:97, M-BLK-15); a "
        "supplied deadline_date is used as given",
        "mb13_not_implemented": "a supplied deadline_date later than statutory_deadline_date - buffer is not "
        "rejected by this producer; the checker's input gate refuses such a specification",
    }

    if unplaced is not None:
        return {
            "spec_version": spec.spec_version,
            # §3.8: the canonical address is `input.content_hash` + `input.spec_version`. The top-level
            # `content_hash` beside it is an equal mirror, which §3.8 tolerates and the reader checks by
            # equality; `input_sha256`, the old spelling, is now refused on presence.
            "content_hash": spec.content_hash,
            "input": _identity(spec),
            "status": "NO_INCUMBENT_OTHER",
            "cause": "HEURISTIC_FAILURE_" + unplaced["reason"],
            # D-034: with no incumbent, these five are present and null ("does not apply here") — not absent,
            # and not carrying a bound the construction never computed.
            # `has_incumbent` is a REQUIRED field of a result record (D-029), not an optional one. The 02:08
            # ruling removed it on the premise that solver records do not carry it; they do (12 of the 13 run6
            # records, the thirteenth being a refusal with no status), so it is restored here and D-038 records
            # the correction. It is `false`, which is what D-029 requires of a no-incumbent record.
            "has_incumbent": False,
            "objective_value": None,
            "best_bound": None,
            "gap_absolute": None,
            "gap_relative": None,
            "gap_kind_used": None,
            "copt_reported_gap": None,
            # §3.1 requires the one cost block on a canonical record unconditionally, not only on a record with
            # an incumbent; its incremental half is null here because nothing was computed (mirrors run6 slot3).
            "cost_report": _cost_report(spec, Decimal(0), Decimal(0), None),
            # D-029 (CANONICAL_RESULT_CONTRACT.md:117) requires this name on **every** outcome record. The
            # phrase is the one the outcome vocabulary sanctions for `NO_INCUMBENT_OTHER` — "unresolved"
            # (MODEL_NOTE.md:639; DECISIONS.md:262, phrase 3) — and not "infeasible", which a heuristic failure
            # cannot support. The canonical reader caught its absence: MISSING_CONTRACT_NAME: permitted_claim.
            "permitted_claim": "unresolved",
            "baseline": dict(provenance, failure=unplaced, placed_task_ids=[entry["task_id"] for entry in schedule]),
            "note": "The baseline rule could not construct a schedule. This is a statement about the rule, "
            "not a proof that no schedule exists: a heuristic failing says nothing about the instance's "
            "feasibility, which only a solver can claim and only the checker can corroborate.",
        }

    overtime_total = Decimal(0)
    utilisation: List[Dict] = []
    arithmetic: List[str] = []
    for (employee_id, day), load in sorted(loads.items()):
        employee = next(candidate for candidate in spec.employees if candidate.id == employee_id)
        overtime = _overtime_of(load, employee.regular)
        rate = employee.rate if employee.rate is not None else Decimal(0)
        term = overtime * rate
        overtime_total += term
        utilisation.append(
            {
                "employee_id": employee_id,
                "work_date": day.isoformat(),
                "workload_hours": str(load),
                "regular_hours_used": str(min(load, employee.regular)),
                "overtime_hours": str(overtime),
                "cap_reg": str(employee.regular),
                "cap_ot": str(employee.cap_ot),
                "available": True,
                "overtime_cost_hkd": _money(term),
            }
        )
        if overtime > 0:
            arithmetic.append("%s %s: %s - %s = %s h x %s/h = %s" % (employee_id, day.isoformat(), load, employee.regular, overtime, rate, _money(term)))
    outsourcing_total = sum(
        (Decimal(entry["package_price_hkd"]) for entry in schedule if entry["mode"] == "outsourced"), Decimal(0)
    )
    for entry in schedule:
        if entry["mode"] == "outsourced":
            arithmetic.append("%s outsourced via %s: %s" % (entry["task_id"], entry["route_id"], entry["package_price_hkd"]))
    recomputed = overtime_total + outsourcing_total

    return {
        "spec_version": spec.spec_version,
        # §3.8: canonical address plus an equal top-level mirror; `input_sha256` is refused on presence.
        "content_hash": spec.content_hash,
        "input": _identity(spec),
        "status": "FEASIBLE_NOT_PROVEN",
        # D-029/D-038: the field is required on every result record; this path placed every task, so it is true.
        "has_incumbent": True,
        # A JSON number, not a string: §3.6 refuses a money leaf that is text and parses nothing into a number.
        "objective_value": _json_num(recomputed),
        "schedule": schedule,
        "utilisation": utilisation,
        # D-029 requires the five names on every record. No bound and no gap were computed — a construction may
        # not claim either — so they are null ("not computed"), never 0, which would assert a proved optimum, and
        # never absent. `gap_kind_used` is null because no gap is populated to have a kind (§3.5).
        "best_bound": None,
        "gap_absolute": None,
        "gap_relative": None,
        "gap_kind_used": None,
        "copt_reported_gap": None,
        # The one cost block, in the same object shape as the 13 run6 records: committed salary and the fixed
        # statutory fee sit outside `incremental_scheduling_cost` and are never netted against it.
        "cost_report": _cost_report(spec, overtime_total, outsourcing_total, recomputed),
        "baseline": dict(
            provenance,
            placed_task_ids=[entry["task_id"] for entry in schedule],
            order=[task.id for task in spec.tasks],
        ),
        # The sanctioned phrase for outcome 2, word for word (MODEL_NOTE:631-636): a baseline has no bound.
        "permitted_claim": "feasible, optimality not proven",
    }


def construct_json(document: Dict) -> str:
    """The record as canonical JSON text: sorted keys, no whitespace drift, so a digest is meaningful."""
    return json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def record_digest(document: Dict) -> str:
    """sha256 over the canonical text — the determinism claim is made by comparing these, not by assertion."""
    return hashlib.sha256(construct_json(document).encode("utf-8")).hexdigest()


def load(path: str) -> Dict:
    with open(path, "r") as handle:
        return json.load(handle, parse_float=Decimal)


def construct_file(spec_path: str) -> Dict:
    return construct(load(spec_path))
