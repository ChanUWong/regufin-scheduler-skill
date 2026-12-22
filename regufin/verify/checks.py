"""The ten checks, the cost recomputation and the status audit.

Every rule here is written from the documents — `MODEL_NOTE.md` §6/§7/§7.9/§11.4/§11.7/§11.8,
`docs/INPUT_SCHEMA.md` §4, `PROJECT_SPEC.md` §2.4 and my own `docs/VERIFICATION_SPEC.md` §2.3 — and every
check carries its letter plus the clause it implements, so the provenance of each rule is a lookup rather
than a claim.

Deliberately absent: any import of the optimiser, its adapter, its objective or its constraint builders;
any use of `coptpy`; any tolerance band. Overtime and cost are recomputed from raw hours and compared to the
reported figure by exact `Decimal` equality (D-017, D-019).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from .derive import (
    Calendar,
    Employee,
    InputError,
    ParameterSet,
    Task,
    decimal_of,
    minimal_overtime,
    money,
    workload,
)
from .inputs import Assignment, Candidate, Utilisation

BLOCKING = "block"
RECORD = "record"
ADVISORY = "advisory"
UNCHECKED = "unchecked"

# Why three severities and not two (RF-4-002 item 2).
# `block`    — recomputation refutes the claim: the schedule itself breaks the rule that was measured.
# `record`   — the producer's *evidence* is internally inconsistent or incomplete: the schedule may be fine,
#              the document about it is not, and the remedy is a producer fix rather than a reschedule.
# `advisory` — a divergence worth printing that neither refutes nor invalidates.
# The two failure classes are machine-readable in the verdict (`reason_class`), because the remedies are
# opposite and a consumer that confuses them will report a compliant schedule as non-compliant.

# The tolerance applied when a reported objective value is compared with the recomputed incremental cost.
#
# It is **zero**, exactly, and that is a decision rather than an omission (RF-4-002 item 3, D-019).
# Why exact comparison suffices: every quantity in the comparison is a decimal literal or a finite sum of
# products of decimal literals (hours to 0.1, rates and package prices to 0.01), parsed into `Decimal` from
# the JSON text and never passed through binary floating point. Decimal addition and multiplication of such
# values are exact, so "equal" is decidable rather than approximate and no epsilon is needed to absorb
# representation error — there is none.
# Why no positive tolerance is admissible: any band wide enough to absorb a plausible error is also wide
# enough to admit a wrong cost. `Decimal("400.0000001")` is not `Decimal("400.00")`; a tolerance of 1e-6
# would pass it while the report still said the cost had been verified. The one legitimate tolerance in the
# system (`parameter_settings.RelGap`, D-030 ruling 2) governs the producer's *optimality claim* and is
# never applied to a cost figure (MODEL_NOTE:590, D-019).
OBJECTIVE_TOLERANCE = Decimal("0")


def objective_matches(reported: Decimal, recomputed: Decimal) -> bool:
    """The single place where a reported objective is compared with the recomputed cost."""
    return abs(reported - recomputed) <= OBJECTIVE_TOLERANCE

# check id -> the clause it implements. A test asserts that every id below is cited here (VERIFICATION_SPEC
# §2.6, provenance) and that no check emits an id that is absent from this table.
PROVENANCE = {
    "A": "PROJECT_SPEC §2.4 atomicity mandate 1 (every task prepared exactly once); VERIFICATION_SPEC §2.3 A",
    "B": "MODEL_NOTE §7 B (B1/B2 deadline masks); PROJECT_SPEC §2.4 mandate 2",
    "C": "MODEL_NOTE §7 C (readiness mask); PROJECT_SPEC §2.4 mandate 3",
    "D": "MODEL_NOTE §7 D (W[e,d] <= cap_reg + o, capped); PROJECT_SPEC §2.4 mandate 4",
    "E": "MODEL_NOTE §7 E (eligibility mask, both facts, plus outsource permission); PROJECT_SPEC §2.4 mandate 5",
    "F": "MODEL_NOTE §7 F (o <= cap_ot * avail, unavailability); PROJECT_SPEC §2.4 mandate 6",
    "G": "MODEL_NOTE §7 G (incremental cost <= approved budget); PROJECT_SPEC §2.4 mandate 7",
    "H": "MODEL_NOTE §7 H (§H of the model: deadlines never relaxed); PROJECT_SPEC §2.4 mandate 7",
    "ATOMICITY": "MODEL_NOTE §7.9 A-1..A-5; PROJECT_SPEC §2.4 task atomicity",
    "TIGHTNESS": "MODEL_NOTE §6.4 (o = max(0, W - cap_reg)) and §11.8 (recompute from raw hours)",
    "COST": "MODEL_NOTE §6.1/§6.3 and §11.8 (recompute Z term by term, exact, no tolerance; D-017, D-019)",
    "STATUS": "MODEL_NOTE §11.4 five outcomes and §11.5 gap reporting; D-020 layers",
    "INPUT": "VERIFICATION_SPEC §2.1 two documents, no assume-valid mode",
}

OPTIMALITY_WORDS = ("optimal", "optimum", "best possible", "minimum cost", "proven best")
INFEASIBILITY_WORDS = ("infeasible", "impossible", "cannot be scheduled", "no feasible schedule", "proven infeasible")


class Finding(object):
    __slots__ = ("constraint", "task", "employee", "date", "measured", "limit", "message", "severity")

    def __init__(
        self,
        constraint: str,
        message: str,
        task: Optional[str] = None,
        employee: Optional[str] = None,
        day: Optional[date] = None,
        measured: Optional[str] = None,
        limit: Optional[str] = None,
        severity: str = BLOCKING,
    ) -> None:
        if constraint not in PROVENANCE:
            # A check id with no citation is a rule with no authority; refuse to emit one.
            raise AssertionError("check id %r has no entry in PROVENANCE" % (constraint,))
        self.constraint = constraint
        self.task = task
        self.employee = employee
        self.date = day
        self.measured = measured
        self.limit = limit
        self.message = message
        self.severity = severity

    def to_dict(self) -> Dict:
        return {
            "constraint": self.constraint,
            "severity": self.severity,
            "task": self.task,
            "employee": self.employee,
            "date": None if self.date is None else self.date.isoformat(),
            "measured": self.measured,
            "limit": self.limit,
            "message": self.message,
        }

    def sort_key(self) -> Tuple:
        return (
            self.constraint,
            self.task or "",
            self.employee or "",
            "" if self.date is None else self.date.isoformat(),
            self.message,
        )


# Honest disclaimers that must not be read as claims (see `_check_permitted_claim`).
NEGATED_OPTIMALITY = (
    "optimality is not claimed",
    "optimality not claimed",
    "no optimality claim",
    "not claimed to be optimal",
    "optimality is not asserted",
    "optimality not proven",
)


class Result(object):
    """Everything the verdict needs, before it is rendered.

    `checks_run` and `checks_unchecked` are a **partition** of the check ids, not two optimistic lists: every
    check is marked at the moment it performs its comparison (or at the moment it decides it cannot), and
    `seal()` refuses a result in which any id is missing, duplicated, or in both lists. That is what makes
    "the checker never reports a check it did not perform" a property of the code rather than a promise in a
    report (RF-4-002 item 1).
    """

    def __init__(self) -> None:
        self.findings: List[Finding] = []
        self.checks_run: List[str] = []
        self.checks_unchecked: List[Dict[str, str]] = []
        self.cost: Dict[str, object] = {}
        self.notes: List[str] = []
        self.certificate: Optional[Dict] = None
        self.binding: List[Dict] = []
        self.claimed_optimal = False

    def blocking(self) -> List[Finding]:
        return [finding for finding in self.findings if finding.severity == BLOCKING]

    def malformed(self) -> List[Finding]:
        return [finding for finding in self.findings if finding.severity == RECORD]

    def add(self, finding: Finding) -> None:
        self.findings.append(finding)

    # -- the two-list invariant --------------------------------------------------------------------
    def mark_run(self, check_id: str) -> None:
        """Record that `check_id` executed its comparison. Called *after* the work, never before."""
        if any(entry["check"] == check_id for entry in self.checks_unchecked):
            raise AssertionError("check %r is already recorded as unchecked" % (check_id,))
        if check_id in self.checks_run:
            raise AssertionError("check %r was marked as executed twice" % (check_id,))
        self.checks_run.append(check_id)

    def mark_unchecked(self, check_id: str, reason: str) -> None:
        """Record that `check_id` could not compare anything, and why. A reason is mandatory."""
        if not reason or not reason.strip():
            raise AssertionError("check %r marked unchecked with no reason" % (check_id,))
        if check_id in self.checks_run:
            raise AssertionError("check %r is already recorded as executed" % (check_id,))
        if any(entry["check"] == check_id for entry in self.checks_unchecked):
            raise AssertionError("check %r was marked unchecked twice" % (check_id,))
        self.checks_unchecked.append({"check": check_id, "reason": reason.strip()})

    def seal(self, expected_ids, missing_reason: str = "the examination stopped before this check ran") -> None:
        """Complete the partition and assert it. Ids that never appeared are reported, not assumed run."""
        for check_id in expected_ids:
            if check_id in self.checks_run:
                continue
            if any(entry["check"] == check_id for entry in self.checks_unchecked):
                continue
            self.mark_unchecked(check_id, missing_reason)
        run = list(self.checks_run)
        unchecked = [entry["check"] for entry in self.checks_unchecked]
        overlap = sorted(set(run) & set(unchecked))
        if overlap:
            raise AssertionError("checks in both lists: %r" % (overlap,))
        duplicated = sorted(set(run + unchecked) - set(expected_ids))
        if duplicated:
            raise AssertionError("checks emitted but not in the id set: %r" % (duplicated,))
        missing = sorted(set(expected_ids) - set(run) - set(unchecked))
        if missing:
            raise AssertionError("checks in neither list: %r" % (missing,))


class Checker(object):
    def __init__(self, parameters: ParameterSet, candidate: Candidate) -> None:
        self.parameters = parameters
        self.candidate = candidate
        self.calendar: Calendar = parameters.calendar
        self.result = Result()
        self.grouped = candidate.by_task()
        # H has two legs: the confirmed deadline may not be relaxed (always comparable, because the
        # specification supplies that deadline) and the confirmed deadline may not sit after a statutory
        # date (comparable only where the specification carries one). A task with no statutory date leaves
        # the second leg *unchecked*, and the verdict has to say so by name -- a PASS that hides it is the
        # one outcome the community review was right to refuse.
        self.statutory_checked: List[str] = []
        self.statutory_missing: List[str] = []
        self.statutory_breaches: List[str] = []

    # -- helpers -----------------------------------------------------------------------------------
    def _fail(self, constraint: str, message: str, **kwargs) -> None:
        self.result.add(Finding(constraint, message, **kwargs))

    def _note(self, constraint: str, message: str, **kwargs) -> None:
        kwargs.setdefault("severity", ADVISORY)
        self.result.add(Finding(constraint, message, **kwargs))

    def _record(self, constraint: str, message: str, **kwargs) -> None:
        """A finding about the producer's *evidence*, not about the schedule: `record` severity."""
        kwargs.setdefault("severity", RECORD)
        self.result.add(Finding(constraint, message, **kwargs))

    def statutory_summary(self) -> Dict[str, object]:
        """What the statutory leg of H could and could not check, by task id.

        `NOT_CHECKED` is not a soft PASS: it names every task whose statutory deadline the specification does
        not supply, so a reader of the verdict can see exactly what remains unverified rather than inferring
        "no violation" from a verdict word.
        """
        total = len(self.parameters.task_order)
        # Read from the specification rather than from what `check_h` happened to visit, so the same summary is
        # available on the no-schedule path, where only STATUS runs.
        missing = [task_id for task_id in self.parameters.task_order
                   if self.parameters.task(task_id).statutory is None]
        checked = [task_id for task_id in self.parameters.task_order
                   if self.parameters.task(task_id).statutory is not None]
        if not missing:
            state = "CHECKED"
        elif checked:
            state = "PARTIALLY_CHECKED"
        else:
            state = "NOT_CHECKED"
        if missing:
            detail = "%d of %d task(s) supply no statutory_deadline_date (%s): their statutory deadlines were " \
                     "not checked" % (len(missing), total, ", ".join(missing))
        else:
            detail = "%d of %d task(s) carry a statutory_deadline_date and none is breached" % (total, total)
        return {
            "state": state,
            "tasks_total": total,
            "checked": checked,
            "unchecked": missing,
            "breached": list(self.statutory_breaches),
            "detail": detail,
        }

    def _in_house(self) -> List[Assignment]:
        return [assignment for assignment in self.candidate.assignments if assignment.mode == "in_house"]

    # -- A: exact assignment -----------------------------------------------------------------------
    def check_a(self) -> None:
        self.result.mark_run("A")
        seen: Dict[str, int] = {}
        for assignment in self.candidate.assignments:
            seen[assignment.task_id] = seen.get(assignment.task_id, 0) + 1
        expected = set(self.parameters.task_order)
        for task_id in self.parameters.task_order:
            count = seen.get(task_id, 0)
            if count == 0:
                self._fail("A", "task %s appears in no assignment: every package is prepared exactly once" % task_id, task=task_id, measured="0 assignments", limit="exactly 1")
            elif count > 1 and all(a.mode == "in_house" for a in self.grouped[task_id]):
                self._fail(
                    "A",
                    "task %s appears %d times (%s): one client's package may be prepared once only"
                    % (
                        task_id,
                        count,
                        ", ".join(
                            sorted(
                                "%s@%s" % (a.employee_id, a.work_date.isoformat() if a.work_date else "?")
                                for a in self.grouped[task_id]
                                if a.mode == "in_house"
                            )
                        ),
                    ),
                    task=task_id,
                    measured="%d assignments" % count,
                    limit="exactly 1",
                )
        for task_id in sorted(set(seen) - expected):
            self._fail("A", "schedule contains task %r, which the specification does not" % task_id, task=task_id)

    # -- ATOMICITY ---------------------------------------------------------------------------------
    def check_atomicity(self) -> None:
        if not self.candidate.assignments:
            self.result.mark_unchecked(
                "ATOMICITY",
                "the candidate carries no assignment at all, so there is no package that could be split; A "
                "reports the missing packages instead",
            )
            return
        self.result.mark_run("ATOMICITY")
        for task_id in self.parameters.task_order:
            task = self.parameters.task(task_id)
            entries = self.grouped.get(task_id, [])
            if not entries:
                continue
            modes = set(entry.mode for entry in entries)
            if len(modes) > 1:
                self._fail(
                    "ATOMICITY",
                    "task %s is prepared both in house and outsourced: one package, one route"
                    % task_id,
                    task=task_id,
                    measured="modes %s" % sorted(modes),
                    limit="exactly one mode",
                )
                continue
            if modes == {"outsourced"}:
                if len(entries) > 1:
                    self._fail(
                        "ATOMICITY",
                        "task %s is outsourced on %d routes (%s): one approved package, never split"
                        % (task_id, len(entries), ", ".join(sorted(str(e.route_id) for e in entries))),
                        task=task_id,
                        measured="%d routes" % len(entries),
                        limit="exactly 1 route",
                    )
                continue
            # in house: one employee, one working day, the whole duration on that day
            employees = set(entry.employee_id for entry in entries)
            days = set(entry.work_date for entry in entries)
            if len(employees) > 1 or len(days) > 1:
                self._fail(
                    "ATOMICITY",
                    "task %s is split across %s: one package, one employee, one working day (MODEL_NOTE §7.9)"
                    % (
                        task_id,
                        ", ".join(
                            sorted(
                                "%s on %s %.2fh" % (e.employee_id, e.work_date.isoformat(), e.hours)
                                for e in entries
                            )
                        ),
                    ),
                    task=task_id,
                    measured="%d employee(s) / %d day(s)" % (len(employees), len(days)),
                    limit="1 employee, 1 day",
                )
                continue
            total = sum(entry.hours for entry in entries)
            if total != task.hours:
                self._fail(
                    "ATOMICITY",
                    "task %s is booked for %s h but the package is %s h: a partial package is a split"
                    % (task_id, money(total), money(task.hours)),
                    task=task_id,
                    employee=entries[0].employee_id,
                    day=entries[0].work_date,
                    measured="%s h" % money(total),
                    limit="%s h" % money(task.hours),
                )

    # -- B, C, H: dates against readiness and deadlines --------------------------------------------
    def check_dates(self) -> None:
        """B, C and H, each marked only where it actually compared something (RF-4-002 item 1).

        Three outcomes are now kept apart, which is what the unconditional `extend(["B","C","H"])` hid:
        a comparison that ran, a comparison that had nothing to compare (`unchecked`, with the field that was
        absent named), and a record whose date fields cannot be read at all — the last is an evidence defect,
        not a violated deadline, so it is reported at `record` severity and the affected check is marked
        unchecked rather than run.
        """
        dated = 0
        asserted = 0
        # Which legs actually performed a comparison. A check is marked *executed* only where one ran: an
        # outsourced record with no hand-over date and no approved route behind it has nothing to compare,
        # and recording C as executed then would be "executed, compared nothing" (V101-1 defect 1).
        compared_c = 0
        compared_b = 0
        for task_id in self.parameters.task_order:
            task = self.parameters.task(task_id)
            for entry in self.grouped.get(task_id, []):
                if entry.mode == "in_house":
                    ready_check = (entry.work_date, task.ready, "work_date")
                    deadline_check = (entry.work_date, task.deadline, "work_date")
                    handover = entry.work_date
                else:
                    # C applies to the outsourced leg too, and the hand-over date that decides it is the one
                    # the specification approved for the selected route — not whatever the record states,
                    # and not "nothing" when the record states nothing. Trusting the candidate here let a
                    # record that declared `outsourced`, omitted `intake_date`, and leaned on a route whose
                    # intake precedes ready_date come back PASS with no finding at all (V101-1 defect 1).
                    route = task.route(str(entry.route_id)) if entry.route_id is not None else None
                    if route is not None:
                        handover = route.intake
                        ready_check = (handover, task.ready, "approved route %s intake_date" % route.id)
                    else:
                        handover = entry.intake_date
                        ready_check = (handover, task.ready, "intake_date")
                    deadline_check = (entry.completion_date, task.deadline, "promised_completion_date")
                dated += 1
                # C: nothing is prepared before its inputs exist. An ABSENT date with no approved route to
                # consult is not compared — there is nothing to compare — and C is then left UNCHECKED rather
                # than marked executed. Before FT-17 a None date raised TypeError out of `check_dates`.
                if ready_check[0] is not None:
                    compared_c += 1
                    if ready_check[0] < ready_check[1]:
                        self._fail(
                            "C",
                            "task %s: %s %s precedes ready_date %s by %d day(s): the documents do not exist "
                            "yet"
                            % (
                                task_id,
                                ready_check[2],
                                ready_check[0].isoformat(),
                                ready_check[1].isoformat(),
                                (ready_check[1] - ready_check[0]).days,
                            ),
                            task=task_id,
                            employee=entry.employee_id,
                            day=ready_check[0],
                            measured=ready_check[0].isoformat(),
                            limit=">= %s" % ready_check[1].isoformat(),
                        )
                # B: the deadline stands (same absence rule as C above)
                if deadline_check[0] is not None:
                    compared_b += 1
                if deadline_check[0] is not None and deadline_check[0] > deadline_check[1]:
                    self._fail(
                        "B",
                        "task %s: %s %s is %d day(s) past deadline_date %s"
                        % (
                            task_id,
                            deadline_check[2],
                            deadline_check[0].isoformat(),
                            (deadline_check[0] - deadline_check[1]).days,
                            deadline_check[1].isoformat(),
                        ),
                        task=task_id,
                        employee=entry.employee_id,
                        day=deadline_check[0],
                        measured=deadline_check[0].isoformat(),
                        limit="<= %s" % deadline_check[1].isoformat(),
                    )
                # documents declared on the task must be ready before work starts
                for document_id, ready in task.documents:
                    # The hand-over date is the authoritative one already resolved above: the approved route's
                    # intake_date for an outsourced leg (V101-1 defect 1), never only whatever the record states.
                    start = handover
                    if start is not None and ready > start:
                        self._fail(
                            "C",
                            "task %s: document %s is ready only on %s, after work starts on %s"
                            % (task_id, document_id, ready.isoformat(), start.isoformat()),
                            task=task_id,
                            measured=ready.isoformat(),
                            limit="ready by %s" % start.isoformat(),
                        )
                # H: the deadline the schedule claims must be the confirmed one, never a relaxed one
                if entry.claimed_deadline is not None:
                    asserted += 1
                    if entry.claimed_deadline != task.deadline:
                        relaxed = entry.claimed_deadline > task.deadline
                        self._fail(
                            "H",
                            "task %s: schedule asserts deadline_date %s but the confirmed deadline is %s%s"
                            % (
                                task_id,
                                entry.claimed_deadline.isoformat(),
                                task.deadline.isoformat(),
                                " — a relaxed deadline (forbidden under any wording)" if relaxed else "",
                            ),
                            task=task_id,
                            measured=entry.claimed_deadline.isoformat(),
                            limit=task.deadline.isoformat(),
                        )
                if entry.claimed_basis is not None:
                    asserted += 1
                    if entry.claimed_basis != task.deadline_basis:
                        self._fail(
                            "H",
                            "task %s: schedule asserts deadline_basis %r but this task's deadline is %r (D-018)"
                            % (task_id, entry.claimed_basis, task.deadline_basis),
                            task=task_id,
                            measured=str(entry.claimed_basis),
                            limit=task.deadline_basis,
                        )
        # H, statutory leg: a confirmed deadline may not sit past the statutory date (D-03). The adapter's
        # gate refuses this before a model exists (M-BLK-13); the checker re-derives it because it judges
        # schedules produced outside the adapter.
        statutory_tasks = 0
        for task_id in self.parameters.task_order:
            task = self.parameters.task(task_id)
            if task.statutory is None:
                self.statutory_missing.append(task_id)
                self._note(
                    "H",
                    "task %s: no statutory_deadline_date in the specification, so the statutory leg of H is "
                    "not exercised for it — the supplied deadline stands as the firm's operative date "
                    "(D-024.1)" % task_id,
                    task=task_id,
                    measured="no statutory basis",
                    limit="statutory_deadline_date required to check this leg",
                )
                continue
            statutory_tasks += 1
            self.statutory_checked.append(task_id)
            if task.deadline > task.statutory:
                self.statutory_breaches.append(task_id)
                self._fail(
                    "H",
                    "task %s: confirmed deadline_date %s is %d day(s) after statutory_deadline_date %s: a "
                    "mandatory date is never relaxed (D-03, MODEL_NOTE §7 H)"
                    % (
                        task_id,
                        task.deadline.isoformat(),
                        (task.deadline - task.statutory).days,
                        task.statutory.isoformat(),
                    ),
                    task=task_id,
                    measured=task.deadline.isoformat(),
                    limit="<= %s" % task.statutory.isoformat(),
                )
        # A check is marked *executed* only where a comparison actually ran. Recording B or C as executed
        # merely because some date existed is what let an outsourced record with no hand-over date at all come
        # back PASS with `checks_run` naming C: "executed, compared nothing" (V101-1 defect 1).
        if compared_b:
            self.result.mark_run("B")
        else:
            self.result.mark_unchecked(
                "B",
                "no assignment carries a date a deadline can be compared with: %d dated assignment(s), none "
                "with a work_date, an approved-route intake_date or a promised_completion_date" % dated,
            )
        if compared_c:
            self.result.mark_run("C")
        else:
            self.result.mark_unchecked(
                "C",
                "no assignment yields a hand-over date that readiness can be compared with: %d dated "
                "assignment(s), and every outsourced record either states no intake_date or names no route the "
                "specification approved" % dated,
            )
        if asserted or statutory_tasks:
            self.result.mark_run("H")
        elif dated:
            self.result.mark_unchecked(
                "H",
                "the schedule asserts no deadline of its own (%d dated assignment(s), none carrying "
                "deadline_date or deadline_basis) and the specification carries no statutory_deadline_date, "
                "so there is no assertion for H to compare" % dated,
            )
        else:
            self.result.mark_unchecked(
                "H",
                "no assignment carries a usable date and no task carries a statutory_deadline_date, so no "
                "deadline assertion exists for H to judge",
            )

    # -- D, E, F: employees, capacity, overtime ----------------------------------------------------
    def check_people(self) -> None:
        in_house = self._in_house()
        if self.candidate.assignments:
            # E judges each assignment against eligibility/authorisation; the outsourced leg is E as well,
            # evaluated in check_outsourcing. The leg that applies exists whenever an assignment exists.
            self.result.mark_run("E")
        else:
            self.result.mark_unchecked(
                "E",
                "the candidate carries no assignment, so no employee-to-task eligibility was exercised",
            )
        if not in_house:
            reason = (
                "no in-house assignment was booked, so no per-employee-day load exists to compare against "
                "capacity (D) or the overtime cap (F)"
            )
            self.result.mark_unchecked("D", reason)
            self.result.mark_unchecked("F", reason)
        else:
            self.result.mark_run("D")
            self.result.mark_run("F")
        for entry in in_house:
            if entry.task_id not in self.parameters.tasks:
                continue  # A has already reported the unknown task; there is nothing to measure
            task = self.parameters.task(entry.task_id)
            employee = self.parameters.employee(entry.employee_id)
            # E: two separate eligibility facts plus authorisation (both legs named)
            if not employee.trained_for(task.id):
                self._fail(
                    "E",
                    "task %s: employee %s is not in eligible_task_ids" % (task.id, employee.id),
                    task=task.id,
                    employee=employee.id,
                    measured="not eligible",
                    limit="eligible for %s" % task.id,
                )
            if not employee.authorised:
                self._fail(
                    "E",
                    "task %s: employee %s is not authorised to prepare filings" % (task.id, employee.id),
                    task=task.id,
                    employee=employee.id,
                    measured="authorised=false",
                    limit="authorised=true",
                )
            # D: the day must exist in the window and be a working day
            day = entry.work_date
            if day is None:
                continue
            if not (self.calendar.first <= day <= self.calendar.last):
                self._fail(
                    "D",
                    "task %s: %s is outside the planning window %s..%s, so it has no day index"
                    % (task.id, day.isoformat(), self.calendar.first.isoformat(), self.calendar.last.isoformat()),
                    task=task.id,
                    employee=employee.id,
                    day=day,
                    measured=day.isoformat(),
                    limit="%s..%s" % (self.calendar.first.isoformat(), self.calendar.last.isoformat()),
                )
            elif not self.calendar.is_working_day(day):
                self._fail(
                    "D",
                    "task %s: %s is not a working day, so it has no day index"
                    % (task.id, day.isoformat()),
                    task=task.id,
                    employee=employee.id,
                    day=day,
                    measured=day.isoformat(),
                    limit="working_weekdays %s" % sorted(self.calendar.weekdays),
                )
            if entry.hours is not None and entry.hours <= 0:
                self._fail(
                    "D",
                    "task %s: hours %s is not positive" % (task.id, money(entry.hours)),
                    task=task.id,
                    employee=employee.id,
                    day=day,
                    measured=money(entry.hours),
                    limit="> 0",
                )
            # F: unavailability
            if day in employee.unavailable:
                self._fail(
                    "F",
                    "task %s: employee %s is unavailable on %s" % (task.id, employee.id, day.isoformat()),
                    task=task.id,
                    employee=employee.id,
                    day=day,
                    measured="unavailable_dates contains %s" % day.isoformat(),
                    limit="employee available",
                )
            # E: the package must fit one day at this employee's ceiling (BLK-07 is a semantic gate; the
            # checker re-derives it because it judges schedules produced outside the adapter)
            if task.hours > employee.capacity_per_day:
                self._fail(
                    "D",
                    "task %s is %s h but employee %s can work at most %s h in a day: the package cannot be "
                    "prepared atomically by this employee"
                    % (task.id, money(task.hours), employee.id, money(employee.capacity_per_day)),
                    task=task.id,
                    employee=employee.id,
                    day=day,
                    measured=money(task.hours),
                    limit="<= %s h" % money(employee.capacity_per_day),
                )
        # day-level aggregates
        totals = workload(
            (entry.employee_id, entry.work_date, entry.hours if entry.hours is not None else Decimal(0))
            for entry in in_house
            if entry.work_date is not None
        )
        self._load = totals
        for (employee_id, day), load in sorted(totals.items()):
            employee = self.parameters.employee(employee_id)
            tasks_today = sorted(
                entry.task_id
                for entry in in_house
                if entry.employee_id == employee_id and entry.work_date == day
            )
            if load > employee.capacity_per_day:
                self._fail(
                    "D",
                    "employee %s on %s: %s h booked, ceiling cap_reg + cap_ot = %s + %s = %s h"
                    % (
                        employee_id,
                        day.isoformat(),
                        money(load),
                        money(employee.regular),
                        money(employee.cap_ot),
                        money(employee.capacity_per_day),
                    ),
                    employee=employee_id,
                    day=day,
                    measured="%s h" % money(load),
                    limit="%s h" % money(employee.capacity_per_day),
                    task=", ".join(tasks_today),
                )
            overtime = minimal_overtime(load, employee.regular)
            if overtime > employee.cap_ot:
                self._fail(
                    "F",
                    "employee %s on %s: overtime %s h exceeds overtime_cap_hours %s"
                    % (employee_id, day.isoformat(), money(overtime), money(employee.cap_ot)),
                    employee=employee_id,
                    day=day,
                    measured="%s h" % money(overtime),
                    limit="<= %s h" % money(employee.cap_ot),
                )
            if employee.cap_ot == 0 and overtime != 0:
                self._fail(
                    "F",
                    "employee %s on %s: overtime %s h but the cap is 0 (BLK-06: the rate is undefined here "
                    "and overtime is forbidden)" % (employee_id, day.isoformat(), money(overtime)),
                    employee=employee_id,
                    day=day,
                    measured="%s h" % money(overtime),
                    limit="0 h",
                )
            if overtime > 0 and employee.rate is None:
                self._fail(
                    "F",
                    "employee %s on %s: %s h of overtime with no overtime_rate_hkd_per_hour, so the cost "
                    "cannot be computed (BLK-06)" % (employee_id, day.isoformat(), money(overtime)),
                    employee=employee_id,
                    day=day,
                    measured="%s h" % money(overtime),
                    limit="rate required when the cap is positive",
                )

        # -- F (RF-4A-030): the WEEKLY overtime cap, from the same recomputed hours --------------------
        # A daily cap that is satisfied says nothing about a week: 2 h every day is 10 h in a five-day week
        # against a 6 h weekly cap. The aggregation below is over `minimal_overtime` of the hours this checker
        # re-derived from the schedule, and the week each date belongs to is the document's own
        # `calendar.week_partition` -- never an inferred ISO week. A declared cap whose week cannot be located
        # is reported as unenforceable rather than assumed satisfied.
        for employee_id in sorted(self.parameters.employees):
            employee = self.parameters.employee(employee_id)
            if employee.cap_week is None:
                continue
            if employee.cap_week < 0:
                self._fail(
                    "F",
                    "employee %s declares overtime_cap_hours_per_week %s: a negative cap is not a cap"
                    % (employee_id, money(employee.cap_week)),
                    employee=employee_id,
                    measured=money(employee.cap_week),
                    limit=">= 0 h",
                )
            booked = sorted(day for (who, day) in totals if who == employee_id)
            if not booked:
                continue
            problem = self.parameters.calendar.week_problem
            if problem is not None:
                self._fail(
                    "F",
                    "employee %s declares overtime_cap_hours_per_week %s, but the week boundary cannot be read "
                    "(%s): the weekly cap cannot be enforced on %d booked day(s), so it is not treated as "
                    "satisfied" % (employee_id, money(employee.cap_week), problem, len(booked)),
                    employee=employee_id,
                    measured="%s h per week" % money(employee.cap_week),
                    limit="a readable /calendar/week_partition",
                )
                continue
            per_week = {}
            for day in booked:
                week = self.parameters.calendar.week_of(day)
                if week is None:
                    self._fail(
                        "F",
                        "employee %s works on %s, which /calendar/week_partition does not place in any week, so "
                        "the weekly overtime cap %s cannot be totalled"
                        % (employee_id, day.isoformat(), money(employee.cap_week)),
                        employee=employee_id,
                        day=day,
                        measured="no week",
                        limit="a week id from /calendar/week_partition",
                    )
                    continue
                overtime = minimal_overtime(totals[(employee_id, day)], employee.regular)
                if overtime != 0:
                    per_week[week] = per_week.get(week, Decimal(0)) + overtime
            for week in sorted(per_week):
                total = per_week[week]
                if total > employee.cap_week:
                    days = sorted(
                        day.isoformat() for day in booked if self.parameters.calendar.week_of(day) == week
                    )
                    self._fail(
                        "F",
                        "employee %s in week %s: overtime %s h over %s exceeds overtime_cap_hours_per_week %s "
                        "(each day is inside its own cap; the week is not)"
                        % (employee_id, week, money(total), ", ".join(days), money(employee.cap_week)),
                        employee=employee_id,
                        measured="%s h" % money(total),
                        limit="<= %s h per week" % money(employee.cap_week),
                    )

    # -- E (outsourced leg): permissions and routes ------------------------------------------------
    def check_outsourcing(self) -> None:
        for entry in self.candidate.assignments:
            if entry.mode != "outsourced":
                continue
            if entry.task_id not in self.parameters.tasks:
                continue  # A has already reported the unknown task; there is nothing to measure
            task = self.parameters.task(entry.task_id)
            if not task.outsourcing_permitted:
                self._fail(
                    "E",
                    "task %s is outsourced but the specification does not permit outsourcing it" % task.id,
                    task=task.id,
                    measured="outsourcing.permitted=false",
                    limit="permitted=true required",
                )
            route = task.route(str(entry.route_id))
            if route is None:
                self._fail(
                    "E",
                    "task %s: route %r does not appear in the specification's route list"
                    % (task.id, entry.route_id),
                    task=task.id,
                    measured=str(entry.route_id),
                    limit="one of %s" % sorted(task.routes),
                )
                continue
            if not route.permitted:
                self._fail(
                    "E",
                    "task %s: route %s is not permitted" % (task.id, route.id),
                    task=task.id,
                    measured="route.permitted=false",
                    limit="permitted=true",
                )
            # V101-1 (post-review G1): a route the specification itself makes unusable cannot carry a
            # package, whether or not the record restates its dates. Readiness (an intake before ready_date)
            # is C's finding and a completion past the deadline is B's; a hand-over that lands *after* the
            # deadline is neither, and with `intake_date` omitted from the record nothing compared it — the
            # record came back PASS through a route `Task.usable_routes` refuses.
            if route.intake > task.deadline:
                self._fail(
                    "E",
                    "task %s: route %s hands over on %s, after deadline_date %s: no schedule can be prepared "
                    "through this route, whatever the record states"
                    % (task.id, route.id, route.intake.isoformat(), task.deadline.isoformat()),
                    task=task.id,
                    measured=route.intake.isoformat(),
                    limit="<= %s" % task.deadline.isoformat(),
                )
            if entry.price is not None and entry.price != route.price:
                # D-188: a stated `price_override_hkd` **replaces** the list price, so a record may state
                # either figure and still be telling the truth; it may not invent a third one, and the
                # recomputation below bills the effective price only (never list + override).
                allowed = {route.price, task.effective_price(route)}
                if entry.price not in allowed:
                    self._fail(
                        "E",
                        "task %s: schedule prices route %s at %s but the approved quotation is %s"
                        % (task.id, route.id, money(entry.price), money(route.price)),
                        task=task.id,
                        measured=money(entry.price),
                        limit=money(route.price),
                    )
            # A: the completion day of an outsourced package is not free text. It is the date the approved
            # route promised, so a record that invents one (`promised_completion_date` earlier than the
            # quotation, or no date at all) is refused instead of being believed. Only the route actually
            # selected is consulted, and only its own spec: nothing here is derived from the solver.
            if entry.completion_date is None:
                self._fail(
                    "E",
                    "task %s: outsourced via route %s but the schedule states no promised_completion_date, so "
                    "the completion day cannot be checked against the approved route's %s"
                    % (task.id, route.id, route.completion.isoformat()),
                    task=task.id,
                    measured="no promised_completion_date",
                    limit=route.completion.isoformat(),
                )
            elif entry.completion_date != route.completion:
                self._fail(
                    "E",
                    "task %s: schedule promises completion on %s via route %s, but that route's approved "
                    "promised_completion_date is %s (%s)"
                    % (
                        task.id,
                        entry.completion_date.isoformat(),
                        route.id,
                        route.completion.isoformat(),
                        "an unsupported earlier date" if entry.completion_date < route.completion
                        else "later than the quotation promises",
                    ),
                    task=task.id,
                    measured=entry.completion_date.isoformat(),
                    limit=route.completion.isoformat(),
                )
            if entry.completion_date is not None and entry.intake_date is not None and entry.completion_date < entry.intake_date:
                self._fail(
                    "E",
                    "task %s: completion %s precedes intake %s via route %s: the record contradicts itself"
                    % (
                        task.id,
                        entry.completion_date.isoformat(),
                        entry.intake_date.isoformat(),
                        route.id,
                    ),
                    task=task.id,
                    measured=entry.completion_date.isoformat(),
                    limit=">= intake %s" % entry.intake_date.isoformat(),
                )
            if entry.intake_date is not None and entry.intake_date != route.intake:
                self._fail(
                    "E",
                    "task %s: schedule hands over on %s via route %s, but the approved route's intake_date is %s"
                    % (task.id, entry.intake_date.isoformat(), route.id, route.intake.isoformat()),
                    task=task.id,
                    measured=entry.intake_date.isoformat(),
                    limit=route.intake.isoformat(),
                )

    # -- TIGHTNESS and the cost recomputation ------------------------------------------------------
    def check_cost(self) -> None:
        # F-14 / D-185: COST is only marked *executed* once we know there was a claimed figure to reconcile.
        # Before this, a record with an incumbent schedule and no cost figure at all was marked executed while
        # comparing nothing, and the verdict came back PASS with checks_unchecked == [] — the absence was
        # invisible (verification-evaluation-6, RF-4A-053 F1). The decision is deferred to the end of the
        # method; see the block below the `residual` comparison.
        self._cost_claim_absent = bool(getattr(self.candidate, "has_schedule", False)) and not self.candidate.cost
        if not self._cost_claim_absent:
            self.result.mark_run("COST")
        self.result.mark_run("G")
        totals = getattr(self, "_load", {})
        if not totals:
            self.result.mark_unchecked(
                "TIGHTNESS",
                "no in-house hour was booked on any day, so there is no (employee, day) pair whose reported "
                "overtime could be compared with max(0, W - cap_reg)",
            )
        else:
            self.result.mark_run("TIGHTNESS")
        # 1. overtime per (employee, day) exactly max(0, W - cap_reg), from raw hours
        for (employee_id, day), load in sorted(totals.items()):
            employee = self.parameters.employee(employee_id)
            expected = minimal_overtime(load, employee.regular)
            attributed = sum(
                entry.overtime_attributed
                for entry in self._in_house()
                if entry.employee_id == employee_id and entry.work_date == day and entry.overtime_attributed is not None
            )
            declared = [
                entry.overtime_attributed
                for entry in self._in_house()
                if entry.employee_id == employee_id and entry.work_date == day and entry.overtime_attributed is not None
            ]
            if declared and attributed != expected:
                self._fail(
                    "TIGHTNESS",
                    "employee %s on %s: overtime attributed %s h, but W - cap_reg = %s - %s = %s h (§6.4: "
                    "the minimal consistent overtime, exact, no rounding)"
                    % (
                        employee_id,
                        day.isoformat(),
                        money(attributed),
                        money(load),
                        money(employee.regular),
                        money(expected),
                    ),
                    employee=employee_id,
                    day=day,
                    measured="%s h" % money(attributed),
                    limit="%s h" % money(expected),
                )
            # 2. the utilisation block must agree with the same figures
            for row in self._utilisation_for(employee_id, day):
                if row.reported_load is not None and row.reported_load != load:
                    self._fail(
                        "TIGHTNESS",
                        "employee %s on %s: utilisation reports workload_hours %s but the schedule's raw "
                        "hours sum to %s" % (employee_id, day.isoformat(), money(row.reported_load), money(load)),
                        employee=employee_id,
                        day=day,
                        measured=money(row.reported_load),
                        limit=money(load),
                    )
                if row.reported_overtime is not None and row.reported_overtime != expected:
                    self._fail(
                        "TIGHTNESS",
                        "employee %s on %s: utilisation reports overtime_hours %s but W - cap_reg = %s h"
                        % (employee_id, day.isoformat(), money(row.reported_overtime), money(expected)),
                        employee=employee_id,
                        day=day,
                        measured=money(row.reported_overtime),
                        limit=money(expected),
                    )
                if row.reported_cost is not None:
                    expected_cost = expected * (employee.rate if employee.rate is not None else Decimal(0))
                    if row.reported_cost != expected_cost:
                        self._fail(
                            "COST",
                            "employee %s on %s: overtime_cost_hkd %s != %s h x %s = %s (exact, D-019)"
                            % (
                                employee_id,
                                day.isoformat(),
                                money(row.reported_cost),
                                money(expected),
                                money(employee.rate or Decimal(0)),
                                money(expected_cost),
                            ),
                            employee=employee_id,
                            day=day,
                            measured=money(row.reported_cost),
                            limit=money(expected_cost),
                        )
        # 3. recompute Z term by term from raw inputs
        overtime_total = Decimal(0)
        arithmetic: List[str] = []
        for (employee_id, day), load in sorted(totals.items()):
            employee = self.parameters.employee(employee_id)
            overtime = minimal_overtime(load, employee.regular)
            if overtime == 0:
                continue
            rate = employee.rate if employee.rate is not None else Decimal(0)
            term = overtime * rate
            overtime_total += term
            arithmetic.append(
                "%s %s: o = %s - %s = %s h x %s/h = %s"
                % (
                    employee_id,
                    day.isoformat(),
                    money(load),
                    money(employee.regular),
                    money(overtime),
                    money(rate),
                    money(term),
                )
            )
        outsourcing_total = Decimal(0)
        surcharge_total = Decimal(0)
        for entry in self.candidate.assignments:
            if entry.mode != "outsourced":
                continue
            if entry.task_id not in self.parameters.tasks:
                continue  # A has already reported the unknown task; there is nothing to measure
            task = self.parameters.task(entry.task_id)
            route = task.route(str(entry.route_id))
            if route is None:
                # priced from the candidate's claim only if the spec has no such route; the E finding above
                # already blocks it, and charging an unknown price would invent a cost.
                continue
            # D-188: the recomputation charges the price the specification says is billed — a stated task
            # override *replaces* the list price and is never added to it. Read through the one accessor so
            # "replaces, never adds" is enforced in the same place the model uses.
            billed = task.effective_price(route)
            outsourcing_total += billed
            arithmetic.append(
                "%s outsourced via %s: %s%s"
                % (
                    task.id,
                    route.id,
                    money(billed),
                    " (task price_override replaces the list price %s)" % money(route.price)
                    if task.price_override is not None
                    else "",
                )
            )
            # D-188: a surcharge is charged only when this route is the one selected — which is exactly here.
            if route.surcharge:
                surcharge_total += route.surcharge
                arithmetic.append("%s surcharge on %s: %s" % (task.id, route.id, money(route.surcharge)))
        internal_total = Decimal(0)
        for entry in self.candidate.assignments:
            if entry.mode != "in_house":
                continue
            if entry.task_id not in self.parameters.tasks:
                continue  # A has already reported the unknown task; there is nothing to measure
            task = self.parameters.task(entry.task_id)
            term = task.internal_cost()  # rate * duration_hours, 0 when the leaf is absent
            if not term:
                continue
            internal_total += term
            arithmetic.append(
                "%s in house: %s h x %s/h = %s"
                % (task.id, money(task.hours), money(task.internal_rate), money(term))
            )
        incremental = overtime_total + outsourcing_total + surcharge_total + internal_total
        self.result.cost = {
            "overtime_total_hkd": overtime_total,
            "outsourcing_total_hkd": outsourcing_total,
            "surcharge_total_hkd": surcharge_total,
            "internal_processing_total_hkd": internal_total,
            "incremental_total_hkd": incremental,
            "arithmetic": arithmetic,
        }
        # 4. the reported figures must equal the recomputed ones exactly
        if self.candidate.objective is not None and not objective_matches(self.candidate.objective, incremental):
            self._fail(
                "COST",
                "reported objective %s != recomputed incremental cost %s (overtime %s + outsourcing %s + "
                "surcharge %s + internal %s); "
                "compared with |difference| <= OBJECTIVE_TOLERANCE = %s, which is exact (D-019)"
                % (
                    money(self.candidate.objective),
                    money(incremental),
                    money(overtime_total),
                    money(outsourcing_total),
                    money(surcharge_total),
                    money(internal_total),
                    money(OBJECTIVE_TOLERANCE),
                ),
                measured=money(self.candidate.objective),
                limit=money(incremental),
            )
        reported_cost = self.candidate.cost
        for field, recomputed in (
            ("overtime_total_hkd", overtime_total),
            ("outsourcing_total_hkd", outsourcing_total),
            # D-188: the two extension terms are only present in a record that priced them; when absent the
            # recomputed value is exactly 0 and there is nothing claimed to convict.
            ("surcharge_total_hkd", surcharge_total),
            ("internal_processing_total_hkd", internal_total),
            ("incremental_total_hkd", incremental),
            # F-12 / D-184: `objective_total_hkd` is the block's own two-term total, so it reconciles with
            # the recomputed incremental cost. It is a claimed figure being checked, not the authority, and
            # it is deliberately not compared with objective_value (solver-reported, D-182 paragraph 3).
            ("objective_total_hkd", incremental),
        ):
            if field in reported_cost and reported_cost[field] != recomputed:
                # F-14 / D-185: name the location the figure was read from. `cost.<field>` was wrong for every
                # current-format record: no such key exists (RF-4A-053 F2).
                origin = getattr(self.candidate, "cost_origin", {}).get(field, "cost")
                self._fail(
                    "COST",
                    "%s.%s reports %s but the recomputation gives %s"
                    % (origin, field, money(reported_cost[field]), money(recomputed)),
                    measured=money(reported_cost[field]),
                    limit=money(recomputed),
                )
        per_task_sum = Decimal(0)
        for entry in self.candidate.assignments:
            if entry.claimed_cost is None:
                per_task_sum = None
                break
            per_task_sum += entry.claimed_cost
        if per_task_sum is not None and per_task_sum != incremental:
            self._fail(
                "COST",
                "sum of cost_contribution_hkd = %s != recomputed incremental cost %s"
                % (money(per_task_sum), money(incremental)),
                measured=money(per_task_sum),
                limit=money(incremental),
            )
        # 5. G: the approved budget, tested against the figure that is actually billed
        budget = self.parameters.budget
        if incremental > budget:
            self._fail(
                "G",
                "recomputed incremental cost %s exceeds the approved budget %s by %s"
                % (money(incremental), money(budget), money(incremental - budget)),
                measured=money(incremental),
                limit=money(budget),
            )
        self.result.cost["budget_hkd"] = budget
        self.result.cost["residual_hkd"] = budget - incremental
        # 6. F-12 / D-184: the two cost_report scalars around the incremental block. Their absence was
        # recorded as UNCHECKED by RF-4A-052; both are now recomputed from the spec and the schedule.
        reported_budget = getattr(self.candidate, "reported_budget", None)
        if reported_budget is not None and reported_budget != budget:
            self._fail(
                "G",
                "cost_report.budget_hkd reports %s but the approved budget in the specification is %s"
                % (money(reported_budget), money(budget)),
                measured=money(reported_budget),
                limit=money(budget),
            )
        reported_residual = getattr(self.candidate, "reported_residual", None)
        if reported_residual is not None:
            expected_residual = budget - incremental
            if reported_residual != expected_residual:
                self._fail(
                    "G",
                    "cost_report.residual_budget_hkd reports %s but budget %s - recomputed incremental %s = %s"
                    % (
                        money(reported_residual),
                        money(budget),
                        money(incremental),
                        money(expected_residual),
                    ),
                    measured=money(reported_residual),
                    limit=money(expected_residual),
                )
        # 6b. AUD-2 (v1.0.1): the two money lines that sit OUTSIDE Z are reported figures too. Until this
        # round they were never recomputed, so a record could understate the statutory-fee subtotal from
        # 210.00 to 1.00 -- or the committed salary from 20,000.00 to 1.00, or the salary count from 1 to 99 --
        # and still come back PASS with no failure at all. Nothing below enters `incremental`: these are not
        # costs a schedule creates or saves, and adding them to Z would be the double-counting error the
        # project forbids in the other direction. The question is only whether the report's assertion matches
        # the specification.
        compared_reporting = self._reconcile_reporting_lines()
        # 7. F-14 / D-185: decide COST's state now that we know what was actually compared.
        if self._cost_claim_absent and not compared_reporting:
            convicted = any(finding.constraint == "COST" for finding in self.result.findings)
            if convicted:
                # Something else under COST did compare and did convict (a declared overtime figure, a
                # per-task cost sum): the check ran. Marking it unchecked would contradict the finding.
                self.result.mark_run("COST")
            else:
                self.result.mark_unchecked(
                    "COST",
                    "the record carries a schedule but states no cost figure at all (no "
                    "cost_report.incremental_scheduling_cost and no legacy cost block), so there was no claimed "
                    "cost figure to reconcile against the recomputation",
                )

    # -- the two reporting lines that sit outside Z -------------------------------------------------
    # AUD-2 (v1.0.1). `check_cost` reconciled every figure inside Z and then stopped, so
    # `cost_report.fixed_statutory_filing_fees` and `cost_report.committed_salary` were asserted figures that
    # nothing compared with the specification: 210.00 -> 1.00 on the fee subtotal, or 20,000.00 -> 1.00 on the
    # salary, verified as PASS with `failures: none`. Both lines are reconciled here against a recomputation,
    # and neither is ever added to `incremental` -- reporting them is not the same as charging them.
    #
    # Money is compared at cent precision. The producer writes these figures as floats
    # (`float(sum(Decimal))`), so a document that is arithmetically right can round-trip through a binary
    # float and land a fraction of a cent away from the exact Decimal sum. Quantising both sides to 0.01
    # removes that artefact and nothing else: a real misstatement of a filed amount is never smaller than one
    # cent, while counts and the state word are still compared exactly.

    @staticmethod
    def _cents(value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))

    def _reconcile_money_line(self, block: Dict, field: str, expected: Optional[Decimal], where: str, why: str) -> None:
        """Compare one claimed money figure with its recomputation; `expected is None` means "no total exists"."""
        if field not in block:
            return  # absent is not a claim (D-034: absent is never read as zero, in either direction)
        claimed_raw = block.get(field)
        if claimed_raw is None:
            if expected is not None:
                self._fail(
                    "COST",
                    "%s.%s is null but the specification supplies %s (%s)" % (where, field, money(expected), why),
                    measured="null",
                    limit=money(expected),
                )
            return
        claimed = decimal_of(claimed_raw, "%s.%s" % (where, field))
        if expected is None:
            self._fail(
                "COST",
                "%s.%s states %s but the specification supplies nothing this figure could total (%s)"
                % (where, field, money(claimed), why),
                measured=money(claimed),
                limit="no total can be formed",
            )
            return
        if self._cents(claimed) != self._cents(expected):
            self._fail(
                "COST",
                "%s.%s reports %s but the recomputation from the specification gives %s (%s)"
                % (where, field, money(claimed), money(expected), why),
                measured=money(claimed),
                limit=money(expected),
            )

    def _reconcile_count(self, block: Dict, field: str, expected: int, where: str, why: str) -> None:
        if field not in block:
            return
        claimed = block.get(field)
        if not isinstance(claimed, (int, float)) or isinstance(claimed, bool):
            self._fail(
                "COST",
                "%s.%s is %r, not a count" % (where, field, claimed),
                measured=repr(claimed),
                limit=str(expected),
            )
            return
        if int(claimed) != expected:
            self._fail(
                "COST",
                "%s.%s reports %d but the specification gives %d (%s)" % (where, field, int(claimed), expected, why),
                measured=str(int(claimed)),
                limit=str(expected),
            )

    def _reconcile_reporting_lines(self) -> bool:
        """Recompute the two non-Z money lines and the counts around them; True when something was compared."""
        cost_report = self.candidate.raw.get("cost_report")
        if not isinstance(cost_report, dict):
            return False
        compared = False

        fees = cost_report.get("fixed_statutory_filing_fees")
        if isinstance(fees, dict):
            compared = True
            where = "cost_report.fixed_statutory_filing_fees"
            tasks = [self.parameters.task(task_id) for task_id in self.parameters.task_order]
            supplied = [task.statutory_filing_fee for task in tasks if task.statutory_filing_fee is not None]
            missing = [task.id for task in tasks if task.statutory_filing_fee is None]
            subtotal = sum(supplied, Decimal(0))
            # "Never total a missing fee as 0" applies to the record as much as to the report: a complete
            # total may exist only when every package supplied one, otherwise the honest figure is the
            # subtotal of what was supplied and the complete total stays unformed.
            complete = subtotal if not missing else None
            self._reconcile_money_line(
                fees, "supplied_subtotal_hkd", subtotal, where, "sum of the fees the specification supplies"
            )
            self._reconcile_money_line(
                fees,
                "amount_hkd",
                complete,
                where,
                "the complete total, which exists only when every task supplies a fee"
                if not missing
                else "%d task(s) supply no fee (%s), so no complete total can be formed"
                % (len(missing), ", ".join(missing)),
            )
            expected_state = "UNCHECKED" if missing else "SUPPLIED"
            if "complete_total_state" in fees and fees.get("complete_total_state") != expected_state:
                self._fail(
                    "COST",
                    "%s.complete_total_state reports %r but the specification implies %r (%d of %d task(s) "
                    "supply a fee)"
                    % (
                        where,
                        fees.get("complete_total_state"),
                        expected_state,
                        len(supplied),
                        len(tasks),
                    ),
                    measured=repr(fees.get("complete_total_state")),
                    limit=repr(expected_state),
                )
            self._reconcile_count(
                fees, "tasks_with_supplied_fee", len(supplied), where, "tasks supplying a fee"
            )
            self._reconcile_count(
                fees, "tasks_with_unsupplied_fee", len(missing), where, "tasks supplying no fee"
            )
            claimed_missing = fees.get("tasks_with_unsupplied_fee_ids")
            if isinstance(claimed_missing, list) and sorted(str(value) for value in claimed_missing) != sorted(missing):
                self._fail(
                    "COST",
                    "%s.tasks_with_unsupplied_fee_ids reports %s but the specification supplies no fee for %s"
                    % (where, sorted(str(v) for v in claimed_missing), sorted(missing)),
                    measured=", ".join(sorted(str(v) for v in claimed_missing)) or "none",
                    limit=", ".join(sorted(missing)) or "none",
                )
            coverage = fees.get("coverage")
            if isinstance(coverage, dict):
                self._reconcile_count(
                    coverage, "tasks_with_supplied_fee", len(supplied), where + ".coverage", "tasks supplying a fee"
                )
                self._reconcile_count(coverage, "tasks_total", len(tasks), where + ".coverage", "tasks in total")

        salary = cost_report.get("committed_salary")
        if isinstance(salary, dict):
            compared = True
            where = "cost_report.committed_salary"
            employees = list(self.parameters.employees.values())
            amounts = [employee.salary for employee in employees if employee.salary is not None]
            self._reconcile_money_line(
                salary,
                "amount_hkd",
                (sum(amounts, Decimal(0)) if amounts else None),
                where,
                "the sum of the salaries the specification supplies"
                if amounts
                else "no employee supplies a salary, so no total can be formed",
            )
            self._reconcile_count(
                salary, "employee_count_with_supplied_salary", len(amounts), where, "employees supplying a salary"
            )
        return compared

    def _utilisation_for(self, employee_id: str, day: date) -> List[Utilisation]:
        return [
            row
            for row in self.candidate.utilisation
            if row.employee_id == employee_id and row.work_date == day
        ]

    # -- STATUS: honest claims only ----------------------------------------------------------------
    def check_status(self) -> None:
        self.result.mark_run("STATUS")
        candidate = self.candidate
        status = candidate.status
        has_schedule = candidate.has_schedule
        text_blobs = []
        for key in ("claim", "label", "note", "summary", "status_text", "message", "wording"):
            value = candidate.raw.get(key)
            if isinstance(value, str):
                text_blobs.append(value)
        for key, value in (candidate.claims or {}).items():
            if isinstance(value, str):
                text_blobs.append(value)
        blob = " ".join(text_blobs).lower()

        if status == "OPTIMAL_PROVEN":
            self.result.claimed_optimal = True
            if not has_schedule:
                self._record(
                    "STATUS",
                    "status OPTIMAL_PROVEN carries no schedule: a proven-optimal claim with nothing to "
                    "schedule is not a result",
                    measured="no schedule",
                    limit="an incumbent plus its proof",
                )
                return
            if candidate.best_bound is None:
                self._record(
                    "STATUS",
                    "status OPTIMAL_PROVEN without best_bound: optimality needs evidence, and a bound is "
                    "the evidence (MODEL_NOTE §11.5)",
                    measured="best_bound absent",
                    limit="best_bound = objective",
                )
            # The gap that decided the outcome is the one the record says it used: a relative claim must be
            # judged on gap_relative, not on an absolute figure that may be 0 beside it.
            if candidate.gap_kind_used == "relative" and candidate.gap_relative is not None:
                reported_gap = candidate.gap_relative
            elif candidate.gap is not None:
                reported_gap = candidate.gap
            else:
                reported_gap = candidate.gap_relative
            if reported_gap is None:
                self._record(
                    "STATUS",
                    "status OPTIMAL_PROVEN without a gap: §11.5 requires the gap figure that decided the "
                    "outcome code",
                    measured="gap_absolute and gap_relative both absent",
                    limit="gap = 0 (or a relative gap within the declared RelGap)",
                )
            elif reported_gap != 0:
                # D-029: the record must say which gap decided the outcome. Reconstructing it would be guessing
                # at the producer's convention.
                if candidate.gap_kind_used is None:
                    self._record(
                        "STATUS",
                        "status OPTIMAL_PROVEN with a positive absolute gap does not say which gap decided the "
                        "outcome: gap_kind_used is absent (D-029, MODEL_NOTE §11.5)",
                        measured="gap_kind_used absent",
                        limit="'absolute' or 'relative'",
                    )
                # MODEL_NOTE §11.4 outcome 1: "relative gap <= declared tolerance". A declared tolerance is
                # evidence for the *optimality claim*; it is never evidence for a cost figure, and it never
                # relaxes the exact comparison in COST (D-019). With no tolerance declared, only gap 0 is a
                # proof.
                # D-030 ruling 2: the tolerance is read from the parameter setting, never minted as a gap
                # field. A non-zero relative gap with no declared tolerance stays refused.
                tolerance = candidate.gap_tolerance
                if tolerance is None or reported_gap > tolerance:
                    self._record(
                        "STATUS",
                        "status OPTIMAL_PROVEN with gap %s%s: a positive gap outside a declared tolerance is "
                        "an unfinished search, not a proof (MODEL_NOTE §11.4 outcome 1)"
                        % (
                            money(reported_gap),
                            "" if tolerance is None else " > declared tolerance " + money(tolerance),
                        ),
                        measured=money(reported_gap),
                        limit="0" if tolerance is None else "<= %s" % money(tolerance),
                    )
                else:
                    self._note(
                        "STATUS",
                        "optimality rests on a declared gap tolerance of %s, not on a zero gap: this is "
                        "\"cost-optimal to the declared tolerance\" (MODEL_NOTE §11.4), and it says nothing "
                        "about whether the reported cost is correct — COST is compared exactly regardless"
                        % money(tolerance),
                        measured=money(reported_gap),
                        limit=money(tolerance),
                    )

            if candidate.best_bound is not None and candidate.objective is not None:
                if candidate.best_bound != candidate.objective:
                    self._record(
                        "STATUS",
                        "status OPTIMAL_PROVEN but best_bound %s != objective %s: the bound does not certify "
                        "the incumbent" % (money(candidate.best_bound), money(candidate.objective)),
                        measured=money(candidate.best_bound),
                        limit=money(candidate.objective),
                    )
            if reported_gap == 0 and candidate.gap_tolerance is not None and candidate.gap_tolerance != 0:
                self._note(
                    "STATUS",
                    "a gap tolerance of %s is declared alongside a zero gap: the proof is the zero gap, and "
                    "the tolerance is not doing any work in this result" % money(candidate.gap_tolerance),
                    measured=money(candidate.gap_tolerance),
                    limit="0",
                )
        elif status == "FEASIBLE_NOT_PROVEN":
            if not has_schedule:
                self._record(
                    "STATUS",
                    "status FEASIBLE_NOT_PROVEN carries no schedule: feasibility without a schedule is not a "
                    "claim",
                    measured="no schedule",
                    limit="an incumbent",
                )
            if candidate.gap is not None and candidate.gap == 0 and candidate.best_bound is not None:
                if candidate.best_bound == candidate.objective:
                    self._record(
                        "STATUS",
                        "status FEASIBLE_NOT_PROVEN while reporting gap 0 and bound = objective: the evidence "
                        "says proven, the label says not proven — one of them is wrong",
                        measured="gap 0 with bound = objective",
                        limit="consistent labelling",
                    )
            if any(word in blob for word in OPTIMALITY_WORDS):
                self._record(
                    "STATUS",
                    "status FEASIBLE_NOT_PROVEN but the wording claims optimality (%r): D-020 phrase 4 permits "
                    "only 'feasible, optimality not proven'" % blob[:120],
                    measured="claim of optimality",
                    limit="'feasible, optimality not proven'",
                )
        elif status == "INFEASIBLE_PROVEN":
            if has_schedule:
                self._record(
                    "STATUS",
                    "status INFEASIBLE_PROVEN carries a schedule (%d assignments): an infeasibility claim must "
                    "not ship an incumbent" % len(candidate.assignments),
                    measured="%d assignments" % len(candidate.assignments),
                    limit="no schedule",
                )
            if candidate.objective is not None:
                self._record(
                    "STATUS",
                    "status INFEASIBLE_PROVEN carries an objective value %s; §11.4's outcome 3 reports no Z"
                    % money(candidate.objective),
                    measured=money(candidate.objective),
                    limit="no objective",
                )
        elif status == "TIME_LIMIT_NO_SOLUTION":
            if has_schedule:
                self._record(
                    "STATUS",
                    "status TIME_LIMIT_NO_SOLUTION carries a schedule: a limit that produced an incumbent is "
                    "FEASIBLE_NOT_PROVEN, not a no-solution result",
                    measured="%d assignments" % len(candidate.assignments),
                    limit="no schedule",
                )
            if any(word in blob for word in INFEASIBILITY_WORDS):
                self._record(
                    "STATUS",
                    "status TIME_LIMIT_NO_SOLUTION described with infeasibility wording (%r): a limit bounds "
                    "the search, not the feasible set (D-020 phrase 6)" % blob[:120],
                    measured="infeasibility wording",
                    limit="'unresolved'",
                )
        elif status == "NO_INCUMBENT_OTHER":
            if has_schedule:
                self._record(
                    "STATUS",
                    "status NO_INCUMBENT_OTHER carries a schedule (%d assignments)"
                    % len(candidate.assignments),
                    measured="%d assignments" % len(candidate.assignments),
                    limit="no schedule",
                )
            cause = str(candidate.raw.get("cause") or candidate.raw.get("technical_cause") or "").lower()
            if "unbounded" in cause or "inf_or_unb" in cause:
                self._record(
                    "STATUS",
                    "status NO_INCUMBENT_OTHER with cause %r: 'unbounded' is a model defect (MODEL_NOTE §11.4 "
                    "outcome 5), never a business outcome" % cause,
                    measured=cause,
                    limit="a diagnosed technical cause",
                )


# --------------------------------------------------------------------------------------------------
# local infeasibility certificates — the checker's own corroboration, never "the solver said so"
# --------------------------------------------------------------------------------------------------


        self._check_gap_disclosure()
        self._check_permitted_claim()

    def _check_gap_disclosure(self) -> None:
        """D-030 rulings 1–3 and D-034, audited on the record as it stands.

        Four questions kept apart, because the remedies differ:
          * does a no-incumbent record carry incumbent-only fields at all (ruling 3)?
          * is a field absent, or present and null (D-034)? The first is a shape violation; the second says
            "this does not apply here" and must pass — otherwise the corrected records would fail for the
            shape the correction introduced;
          * does `gap_kind_used` follow its denominator (ruling 1)?
          * is the declared tolerance the parameter setting, and do two statements of it agree (ruling 2)?

        Every finding here is `record` severity: none of them says the schedule was prepared badly.
        """
        candidate = self.candidate
        no_incumbent_statuses = ("INFEASIBLE_PROVEN", "TIME_LIMIT_NO_SOLUTION", "NO_INCUMBENT_OTHER")
        incumbent_only = (
            ("best_bound", candidate.best_bound),
            ("gap_absolute", candidate.gap),
            ("gap_relative", candidate.gap_relative),
            ("gap_kind_used", candidate.gap_kind_used),
            ("copt_reported_gap", candidate.copt_reported_gap),
        )
        if candidate.status in no_incumbent_statuses:
            # Ruling 3: no incumbent means no bound, no gap, no kind, no COPT gap.
            stated = [name for name, value in incumbent_only if value is not None]
            if stated:
                self._record(
                    "STATUS",
                    "status %s carries %s: an infeasibility or no-solution record has no incumbent, so those "
                    "fields must be null (D-030 ruling 3). 1e+30 is the solver's raw value and belongs in "
                    "diagnostics, not where a consumer is expected to subtract it"
                    % (candidate.status, ", ".join(stated)),
                    measured=", ".join("%s=%s" % (name, value) for name, value in incumbent_only if value is not None),
                    limit="null",
                )
            absent = [name for name, _ in incumbent_only if name not in candidate.key_present]
            if absent:
                self._record(
                    "STATUS",
                    "status %s omits %s entirely: D-034 makes present-with-null the contract, and an absent "
                    "key cannot be distinguished from a producer that never considered the field"
                    % (candidate.status, ", ".join(absent)),
                    measured="key absent",
                    limit="present with value null",
                )
            if candidate.has_incumbent_declared is True:
                self._record(
                    "STATUS",
                    "status %s declares has_incumbent = true: a no-incumbent record cannot claim an incumbent "
                    "(D-030 ruling 3)" % candidate.status,
                    measured="has_incumbent=true",
                    limit="false",
                )
            return

        # -- an incumbent record: the kind follows the denominator (ruling 1) ---------------------
        bound = candidate.best_bound
        kind = candidate.gap_kind_used
        relative = candidate.gap_relative
        absolute = candidate.gap
        if kind == "relative":
            if bound is None:
                self._record(
                    "STATUS",
                    "gap_kind_used = 'relative' with no best_bound: the relative gap divides by |best_bound| "
                    "and the denominator is absent (D-030 ruling 1)",
                    measured="bound absent",
                    limit="a bound to divide by, or the absolute form",
                )
            elif bound == 0:
                self._record(
                    "STATUS",
                    "gap_kind_used = 'relative' with best_bound 0: the relative gap divides by |0| and is "
                    "undefined there, which is the zero-bound hole D-030 ruling 1 codifies; the absolute form "
                    "is the one that applies",
                    measured="relative kind, bound 0",
                    limit="gap_kind_used = 'absolute'",
                )
            if relative is None and (absolute is None or absolute != 0):
                self._record(
                    "STATUS",
                    "gap_kind_used = 'relative' but gap_relative is absent (or null): the claim names a kind "
                    "whose figure it does not report (D-029)",
                    measured="gap_relative absent",
                    limit="the relative gap itself",
                )
            if relative == 0 and candidate.gap_tolerance is None:
                # an exactly zero gap is a proof in either form, so no tolerance is required to carry it
                self._note(
                    "STATUS",
                    "gap_kind_used = 'relative' with gap_relative 0 and no declared tolerance: the claim rests "
                    "on an exact zero gap and does not need one (D-030 ruling 2: the tolerance lives in "
                    "parameter_settings, and a zero gap does not consult it)",
                    measured="0",
                    limit="any",
                )
        elif kind == "absolute":
            if bound not in (None, 0) and (absolute is None or absolute != 0):
                self._record(
                    "STATUS",
                    "gap_kind_used = 'absolute' with best_bound %s: the absolute form applies only when the "
                    "denominator is zero, so a non-zero bound must be reported as a relative gap "
                    "(D-030 ruling 1)" % money(bound),
                    measured="absolute form, bound %s" % money(bound),
                    limit="best_bound = 0, or gap_kind_used = 'relative'",
                )
            if relative is not None and relative != 0:
                # Printing both figures is harmless; what ruling 1 constrains is which one *decided* the
                # outcome, and that is `gap_kind_used`. A non-zero relative gap under an absolute kind is
                # worth showing and nothing more.
                self._note(
                    "STATUS",
                    "gap_kind_used = 'absolute' while a non-zero gap_relative = %s is also printed: the kind "
                    "says the absolute figure decided the outcome, and this line does not dispute it "
                    "(D-030 ruling 1)" % money(relative),
                    measured="gap_relative %s under an absolute kind" % money(relative),
                    limit="informational",
                )
            if candidate.status == "OPTIMAL_PROVEN" and absolute is not None and absolute != 0:
                self._record(
                    "STATUS",
                    "gap_kind_used = 'absolute' with gap_absolute %s on an optimality claim: an absolute "
                    "claim must be exactly 0, because §11.5 defines no absolute tolerance (D-029)"
                    % money(absolute),
                    measured=money(absolute),
                    limit="0",
                )
        else:
            if (absolute is not None and absolute != 0) or (relative is not None and relative != 0):
                self._note(
                    "STATUS",
                    "a non-zero gap is reported with no gap_kind_used: the record does not say which gap "
                    "decided the outcome (D-029). Reported as an advisory here because the optimality branch "
                    "of STATUS already refuses the claim on that ground",
                    measured="gap_kind_used absent",
                    limit="'absolute' or 'relative'",
                )
        # Ruling 2: the tolerance is a parameter setting. Two statements of it must agree.
        if candidate.tolerance_conflict:
            self._record(
                "STATUS",
                "parameter_settings.RelGap = %s and a top-level gap_tolerance = %s disagree: the record states "
                "the same parameter twice with different values, which is reported and not reconciled "
                "(D-030 ruling 2)"
                % (money(candidate.rel_gap), money(candidate.top_level_tolerance)),
                measured="RelGap %s vs top level %s"
                % (money(candidate.rel_gap), money(candidate.top_level_tolerance)),
                limit="one value, in parameter_settings",
            )
        elif candidate.tolerance_source and candidate.tolerance_source.startswith("gap_tolerance"):
            self._note(
                "STATUS",
                "the declared tolerance %s is stated at top level rather than in parameter_settings.RelGap: "
                "read from there because it is the only statement available, but D-030 ruling 2 makes the "
                "setting the home" % money(candidate.gap_tolerance),
                measured="top-level tolerance",
                limit="parameter_settings.RelGap",
            )
        if candidate.copt_reported_gap is not None and absolute is not None:
            if candidate.copt_reported_gap != absolute:
                self._note(
                    "STATUS",
                    "copt_reported_gap %s differs from the reported gap_absolute %s: the divergence is shown "
                    "as recorded and is not reconciled here — COPT's convention is not §11.5's (D-029)"
                    % (money(candidate.copt_reported_gap), money(absolute)),
                    measured=money(candidate.copt_reported_gap),
                    limit=money(absolute),
                )

    def _check_permitted_claim(self) -> None:
        """MODEL_NOTE:631-636 — what a result may and may not claim at layer 3, per outcome code."""
        claim = (self.candidate.permitted_claim or "").strip().lower()
        status = self.candidate.status
        if not claim:
            return
        # The permitted phrase itself contains the word "optimality", so it is stripped before scanning. So are
        # the plain negations: "optimality is not claimed" is an honest sentence a producer writes, and flagging
        # it would train producers to stop disclaiming. A negation is removed, an assertion is not; the crude
        # substring scan stays because a phrase audit that tries to parse grammar fails in both directions.
        scan = claim.replace("feasible, optimality not proven", "")
        for negation in NEGATED_OPTIMALITY:
            scan = scan.replace(negation, "")
        if status == "FEASIBLE_NOT_PROVEN" and ("optimal" in scan or "best schedule" in scan):
            self._record(
                "STATUS",
                "permitted_claim %r on a FEASIBLE_NOT_PROVEN result: outcome 2 may be described as \"feasible, "
                "optimality not proven\" and as nothing stronger (MODEL_NOTE:631-636, D-020 phrase 4)"
                % self.candidate.permitted_claim,
                measured="claims optimality",
                limit="feasible, optimality not proven",
            )
        if status == "OPTIMAL_PROVEN" and "corroborat" in claim:
            self._record(
                "STATUS",
                "permitted_claim %r on an OPTIMAL_PROVEN result: \"independently corroborated\" requires a "
                "distinct method (layer 2), not an optimality claim (MODEL_NOTE:633)"
                % self.candidate.permitted_claim,
                measured="claims independent corroboration",
                limit="cost-optimal to the declared tolerance",
            )
        if status in ("INFEASIBLE_PROVEN", "TIME_LIMIT_NO_SOLUTION") and "optimal" in claim:
            self._record(
                "STATUS",
                "permitted_claim %r on a %s result: no schedule exists to be optimal"
                % (self.candidate.permitted_claim, status),
                measured="claims optimality",
                limit="no optimality claim without an incumbent",
            )
MONEY_RULE = (
    "effective outsourcing price (a stated price_override_hkd replaces the list price) + the selected route's "
    "surcharge — the same rule the atomic search bills"
)


def infeasibility_certificates(parameters: ParameterSet) -> List[Dict]:
    """Necessary conditions for a schedule to exist, evaluated from the inputs alone.

    Each is a proof of emptiness when it fires, and the absence of any is **not** a proof that a schedule
    exists — that asymmetry is why an asserted infeasibility is downgraded unless one of these reproduces.
    """
    certificates: List[Dict] = []
    for task_id in parameters.task_order:
        task = parameters.tasks[task_id]
        if task.ready > task.deadline:
            certificates.append(
                {
                    "kind": "ready_after_deadline",
                    "constraint": "B",
                    "task": task_id,
                    "arithmetic": "ready_date %s > deadline_date %s by %d day(s): no admissible day exists"
                    % (task.ready.isoformat(), task.deadline.isoformat(), (task.ready - task.deadline).days),
                }
            )
        admittable_employees = [
            employee
            for employee in parameters.employees.values()
            if employee.trained_for(task_id)
            and employee.authorised
            and task.hours <= employee.capacity_per_day
            and (parameters.calendar.on_or_after(task.ready) is not None)
        ]
        permitted_routes = task.usable_routes()
        if not admittable_employees and not permitted_routes:
            certificates.append(
                {
                    "kind": "no_mode_available",
                    "constraint": "E",
                    "task": task_id,
                    "arithmetic": "no eligible+authorised employee whose day ceiling %s covers a %s h package, "
                    "and no approved route with intake_date >= ready_date %s, intake_date <= deadline_date %s "
                    "and promised_completion_date <= deadline_date %s"
                    % (
                        sorted(set(str(e.capacity_per_day) for e in parameters.employees.values())) or "0",
                        task.hours,
                        task.ready.isoformat(),
                        task.deadline.isoformat(),
                        task.deadline.isoformat(),
                    ),
                }
            )
    # Capacity over the whole window. Aggregate capacity is a necessary condition, so it is sound — but it is
    # only *relevant* to the in-house hours, and outsourcing removes hours from the ceiling. Asserting D from
    # the raw total while a package could be outsourced inside the budget is how a checker talks itself into a
    # single-letter claim that the instance does not support (2026-11-22 20:5x, slot 6: 17 h against a 10 h
    # ceiling, yet relaxing G alone admits a 900.00 schedule). So the hours that budget cannot lift off the
    # in-house side are what meet the ceiling.
    total_hours = sum(task.hours for task in parameters.tasks.values())
    ceiling = sum(
        employee.capacity_per_day * parameters.calendar.n_days()
        for employee in parameters.employees.values()
    )
    outsourceable = []
    for task_id in parameters.task_order:
        task = parameters.tasks[task_id]
        # V101-1 defect 2: the knapsack is filled with what selecting a route actually bills — the effective
        # price (a stated `price_override_hkd` replaces the list price) plus that route's surcharge, exactly
        # what `infeasible._billed` charges the search. Filling it with `route.price` priced the same branch two
        # ways: at benchmark five case E the list figure is 500.00 against a 650.00 bill, so a 980.00 budget
        # looks unable to lift a package it can in fact outsource, and the certificate below fires on a feasible
        # instance — a proof of emptiness for a different question.
        prices = [task.billed_outsourcing_cost(route) for route in task.usable_routes()]
        if prices:
            outsourceable.append((task_id, task.hours, min(prices)))
    if ceiling == 0:
        certificates.append(
            {
                "kind": "aggregate_capacity",
                "constraint": "D",
                "task": None,
                "arithmetic": "no employee has a positive day ceiling, so no in-house day exists",
            }
        )
    elif total_hours > ceiling:
        budget_cents = int((parameters.budget * 100).to_integral_value())
        # knapsack: the most hours the approved budget can lift off the in-house side
        reachable = {0: Decimal(0)}
        for _task_id, hours, price in outsourceable:
            cents = int((price * 100).to_integral_value())
            for spent, lifted in list(reachable.items()):
                if spent + cents <= budget_cents:
                    candidate_lift = lifted + hours
                    key = spent + cents
                    if reachable.get(key, Decimal(0)) < candidate_lift:
                        reachable[key] = candidate_lift
        max_lift = max(reachable.values()) if reachable else Decimal(0)
        residual = total_hours - max_lift
        if residual > ceiling:
            if not outsourceable:
                certificates.append(
                    {
                        "kind": "aggregate_capacity",
                        "constraint": "D",
                        "task": None,
                        "arithmetic": "total duration %s h > total ceiling %s h = Σ_e (cap_reg+cap_ot) x %d "
                        "working day(s), and no package may be outsourced" % (
                            money(total_hours),
                            money(ceiling),
                            parameters.calendar.n_days(),
                        ),
                    }
                )
            else:
                reasons = ", ".join(
                    "%s %s h at %s" % (task_id, money(hours), money(price))
                    for task_id, hours, price in outsourceable
                )
                certificates.append(
                    {
                        "kind": "capacity_budget_joint",
                        "constraint": "D+G",
                        "task": None,
                        "money_rule": MONEY_RULE,
                        "arithmetic": "total duration %s h against the window ceiling %s h; the approved budget "
                        "%s lifts at most %s h off the in-house side, so at least %s h must be worked in-house "
                        "(outsourcing candidates: %s)"
                        % (
                            money(total_hours),
                            money(ceiling),
                            money(parameters.budget),
                            money(max_lift),
                            money(residual),
                            reasons,
                        ),
                    }
                )
    # a forced lower bound on cost: tasks that no employee can take must be outsourced
    forced = []
    lower_bound = Decimal(0)
    for task_id in parameters.task_order:
        task = parameters.tasks[task_id]
        can_be_in_house = any(
            employee.trained_for(task_id) and employee.authorised and task.hours <= employee.capacity_per_day
            for employee in parameters.employees.values()
        )
        if can_be_in_house:
            continue
        prices = [task.billed_outsourcing_cost(route) for route in task.usable_routes()]
        if prices:
            cheapest = min(prices)
            lower_bound += cheapest
            forced.append("%s >= %s" % (task_id, money(cheapest)))
    if lower_bound > parameters.budget:
        certificates.append(
            {
                "kind": "minimum_cost_over_budget",
                "constraint": "G",
                "task": None,
                "money_rule": MONEY_RULE,
                "arithmetic": "forced outsourcing lower bound %s > approved budget %s (%s)"
                % (money(lower_bound), money(parameters.budget), "; ".join(forced)),
            }
        )
    return certificates
