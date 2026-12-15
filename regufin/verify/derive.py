"""Independent re-derivation of every quantity the schedule depends on.

Written from `MODEL_NOTE.md` §4/§6/§7/§11.8, `docs/INPUT_SCHEMA.md` §1/§4 and `docs/VERIFICATION_SPEC.md`
§2. Nothing here reads, imports or imitates the optimiser: every quantity is computed from the confirmed
specification's raw values with the standard library only.

Money and hours are `Decimal` from the moment JSON is parsed, so equality is exact arithmetic rather than
floating-point comparison with a tolerance. `MODEL_NOTE.md` §11.8 requires exactness (D-017, D-019): a
tolerance here would reintroduce the rounding the contract forbids.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Dict, Iterable, List, Optional, Tuple

DATE_FORMAT = "%Y-%m-%d"


class InputError(Exception):
    """The specification or the candidate cannot be read as the documents say they must be."""


# --------------------------------------------------------------------------------------------------
# dates and the working calendar
# --------------------------------------------------------------------------------------------------


def parse_date(value, where: str) -> date:
    if not isinstance(value, str):
        raise InputError("%s must be an ISO-8601 date string, got %r" % (where, value))
    try:
        return date(*[int(part) for part in value.split("-")])
    except (TypeError, ValueError):
        raise InputError("%s is not an ISO-8601 date: %r" % (where, value))


class Calendar(object):
    """The firm's working days inside the planning window (MODEL_NOTE §3, index `d = 1..N`).

    A day is a working day when its weekday is in `working_weekdays` and it is not listed in
    `non_working_dates`. Day indices are 1-based over the working days of the window, in date order, which
    is the only index the model has.
    """

    def __init__(self, spec: Dict) -> None:
        window = spec.get("planning_window") or {}
        self.first = parse_date(window.get("start_date"), "planning_window.start_date")
        self.last = parse_date(window.get("end_date"), "planning_window.end_date")
        if self.last < self.first:
            raise InputError("planning_window.end_date precedes start_date")
        calendar = spec.get("calendar") or {}
        weekdays = calendar.get("working_weekdays")
        if not isinstance(weekdays, list) or not weekdays:
            raise InputError("calendar.working_weekdays must be a non-empty list")
        self.weekdays = set(int(day) for day in weekdays)
        self.holidays = set(
            parse_date(value, "calendar.non_working_dates[]")
            for value in (calendar.get("non_working_dates") or [])
        )
        self.days: List[date] = []
        cursor = self.first
        while cursor <= self.last:
            if cursor.isoweekday() in self.weekdays and cursor not in self.holidays:
                self.days.append(cursor)
            cursor += timedelta(days=1)
        self.index: Dict[date, int] = dict((day, position) for position, day in enumerate(self.days, start=1))
        # RF-4A-030: the week boundary is an INPUT (`calendar.week_partition`), never inferred. No ISO week,
        # no Monday start, no 7-day slide: a day the document does not place in a week has NO week, and
        # `week_problem` names why the partition as a whole cannot be used. A weekly overtime cap that
        # cannot be located is reported as unenforceable, never silently satisfied.
        self.week_of_day: Dict[date, str] = {}
        self.week_ids: List[str] = []
        self.week_problem: Optional[str] = None
        self._read_week_partition(calendar.get("week_partition"))

    def _read_week_partition(self, entries) -> None:
        if entries is None:
            self.week_problem = "no /calendar/week_partition was supplied"
            return
        if not isinstance(entries, list):
            self.week_problem = "/calendar/week_partition is not an array"
            return
        if not entries:
            self.week_problem = "/calendar/week_partition is empty"
            return
        for position, entry in enumerate(entries):
            where = "/calendar/week_partition/%d" % position
            if not isinstance(entry, dict):
                self.week_problem = "%s is not an object" % where
                return
            week_id = entry.get("week_id")
            if not isinstance(week_id, str) or not week_id:
                self.week_problem = "%s has no week_id" % where
                return
            try:
                day = parse_date(entry.get("date"), where + ".date")
            except InputError as exc:
                self.week_problem = str(exc)
                return
            previous = self.week_of_day.get(day)
            if previous is not None and previous != week_id:
                self.week_problem = "%s places %s in week %r, which the document already placed in week %r" % (
                    where, day.isoformat(), week_id, previous)
                return
            self.week_of_day[day] = week_id
            if week_id not in self.week_ids:
                self.week_ids.append(week_id)

    def week_of(self, day: date) -> Optional[str]:
        """The week the document itself assigns to `day`; None means the partition does not cover it."""
        return self.week_of_day.get(day)

    def is_working_day(self, day: date) -> bool:
        return day.isoweekday() in self.weekdays and day not in self.holidays

    def index_of(self, day: date) -> Optional[int]:
        return self.index.get(day)

    def on_or_after(self, day: date) -> Optional[date]:
        """Earliest working day at or after `day` inside the window (mask `rel`)."""
        for candidate in self.days:
            if candidate >= day:
                return candidate
        return None

    def n_days(self) -> int:
        return len(self.days)


# --------------------------------------------------------------------------------------------------
# employees and tasks, read as the schema describes them
# --------------------------------------------------------------------------------------------------


def _finite(parsed: Decimal, value, where: str) -> Decimal:
    """One predicate, applied at every return path of `decimal_of` (RF-5A-008).

    `Decimal` can carry non-finite values that pass every type check: `Decimal('NaN')` from the `Decimal` branch,
    `float('nan')` from the `float` branch, and `NaN` / `Infinity` / `-Infinity` as **bare JSON literals**, which
    `json.load` routes through `parse_constant` rather than `parse_float`, so `parse_float=Decimal` does not
    intercept them and they arrive as `float('nan')` / `float('inf')`. None of these is an amount of money or of
    hours. Left unrefused they do not merely crash: an infinity flows through the cost arithmetic and produces a
    verdict whose reasons read "overtime_cost_hkd 400.00 != Infinity h x 200.00 = Infinity" - a finding about
    nonsense. Refusing at the door, in every branch, is the only place the guarantee holds for all four doors.
    """
    if not parsed.is_finite():
        raise InputError("%s must be a finite number, got %r" % (where, value))
    return parsed


def decimal_of(value, where: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise InputError("%s must be a number, got %r" % (where, value))
    if isinstance(value, Decimal):
        return _finite(value, value, where)
    if isinstance(value, int):
        return _finite(Decimal(value), value, where)
    if isinstance(value, float):
        # Not reached through json.loads(parse_float=Decimal) for ordinary numbers - but it *is* reached for
        # `NaN` / `Infinity` literals via parse_constant. Kept so a hand-built document still works without
        # silently inheriting binary rounding.
        return _finite(Decimal(str(value)), value, where)
    if isinstance(value, str):
        # RF-5A-006: a non-numeric string is an *input* defect, not a crash. Without this guard `Decimal("abc")`
        # raises `decimal.InvalidOperation`, which is neither `InputError` nor `GateFailure`, so it escaped the
        # guard in `check()` and turned a verdict into a traceback - the one outcome
        # `docs/VERIFICATION_SPEC.md:227` forbids for a record where nothing could be read.
        try:
            parsed = Decimal(value)
        except InvalidOperation:
            raise InputError("%s must be a number, got %r" % (where, value))
        return _finite(parsed, value, where)
    raise InputError("%s must be a number, got %r" % (where, value))


class Employee(object):
    def __init__(self, record: Dict) -> None:
        self.id = record.get("employee_id")
        if not isinstance(self.id, str) or not self.id:
            raise InputError("employees[] entry has no employee_id")
        where = "employees[%s]" % self.id
        self.regular = decimal_of(record.get("regular_hours_per_day"), where + ".regular_hours_per_day")
        self.cap_ot = decimal_of(record.get("overtime_cap_hours"), where + ".overtime_cap_hours")
        rate = record.get("overtime_rate_hkd_per_hour")
        # BLK-06 / M-BLK-03: a rate is required exactly when the cap is positive. Read it that way rather
        # than assuming every employee has one (MODEL_NOTE §6.1 would otherwise be undefined at cap 0).
        self.rate: Optional[Decimal] = None if rate is None else decimal_of(rate, where + ".overtime_rate_hkd_per_hour")
        # RF-4A-030: the optional WEEKLY overtime cap. `None` is "the firm declared none" and is never read
        # as unlimited-but-present; a declared cap is enforced in `checks.py` against the week the document
        # itself assigns to each date, never against an inferred calendar week.
        week_cap = record.get("overtime_cap_hours_per_week")
        self.cap_week: Optional[Decimal] = (
            None if week_cap is None else decimal_of(week_cap, where + ".overtime_cap_hours_per_week")
        )
        eligible = record.get("eligible_task_ids")
        if not isinstance(eligible, list):
            raise InputError(where + ".eligible_task_ids must be a list")
        self.eligible = set(str(task) for task in eligible)
        self.authorised = bool(record.get("authorised"))
        self.unavailable = set(
            parse_date(value, where + ".unavailable_dates[]")
            for value in (record.get("unavailable_dates") or [])
        )
        # AUD-2 (v1.0.2): the committed salary is a REPORTED figure and `check_cost` now reconciles it, so it
        # is derived once here instead of being re-read out of the record wherever it is needed. `None` keeps
        # "the document supplied no salary" distinguishable from a supplied 0.00, exactly as the producer's
        # `amount_hkd: null` does -- the fee/salary lines are never summed as if a missing value were zero.
        salary = record.get("salary_hkd_per_period")
        self.salary: Optional[Decimal] = (
            None if salary is None else decimal_of(salary, where + ".salary_hkd_per_period")
        )

    # -- the two eligibility facts are separate on purpose (constraint E) ---------------------------
    def trained_for(self, task_id: str) -> bool:
        return task_id in self.eligible

    @property
    def capacity_per_day(self) -> Decimal:
        return self.regular + self.cap_ot


class Route(object):
    def __init__(self, record: Dict, where: str) -> None:
        self.id = record.get("route_id")
        if not isinstance(self.id, str) or not self.id:
            raise InputError(where + ".route_id is missing")
        self.provider = record.get("provider_id")
        self.price = decimal_of(record.get("package_price_hkd"), where + ".package_price_hkd")
        # D-188: optional per-selection surcharge. Absent is the leaf switched off at exactly 0 — a declared
        # behaviour, not a figure supplied here; the recomputation therefore adds it only when it exists.
        surcharge = record.get("surcharge_hkd")
        self.surcharge: Decimal = (
            Decimal(0) if surcharge is None else decimal_of(surcharge, where + ".surcharge_hkd")
        )
        self.intake = parse_date(record.get("intake_date"), where + ".intake_date")
        self.completion = parse_date(
            record.get("promised_completion_date"), where + ".promised_completion_date"
        )
        self.permitted = bool(record.get("permitted"))


class Task(object):
    def __init__(self, record: Dict, calendar: Calendar, position: int) -> None:
        self.id = record.get("task_id")
        if not isinstance(self.id, str) or not self.id:
            raise InputError("tasks[%d] has no task_id" % position)
        where = "tasks[%s]" % self.id
        self.client = record.get("client_id")
        self.hours = decimal_of(record.get("duration_hours"), where + ".duration_hours")
        self.ready = parse_date(record.get("ready_date"), where + ".ready_date")
        self.raw = record
        # Deadline: supplied, or derived from the statutory date and the buffer (INPUT_SCHEMA §6).
        supplied = record.get("deadline_date")
        statutory = record.get("statutory_deadline_date")
        buffer_days = record.get("deadline_buffer_days")
        self.statutory: Optional[date] = (
            None if statutory is None else parse_date(statutory, where + ".statutory_deadline_date")
        )
        self.buffer: Optional[int] = None if buffer_days is None else int(buffer_days)
        if supplied is not None:
            self.deadline = parse_date(supplied, where + ".deadline_date")
            self.deadline_basis = "supplied"
        elif self.statutory is not None and self.buffer is not None:
            raw = self.statutory - timedelta(days=self.buffer)
            snapped = calendar.on_or_before(raw) if hasattr(calendar, "on_or_before") else None
            if snapped is None:
                snapped = _backward_working_day(calendar, raw)
            self.deadline = snapped
            self.deadline_basis = "derived"
        else:
            raise InputError(
                where + " has neither deadline_date nor (statutory_deadline_date + deadline_buffer_days)"
            )
        outsourcing = record.get("outsourcing")
        self.outsourcing_permitted = bool((outsourcing or {}).get("permitted"))
        # D-188 optional cost leaves. Both stay `None` when the document does not state them, so "absent"
        # and "declared 0.00" remain distinguishable; the zero is applied at the point of use, not here.
        rate = record.get("internal_cost_per_hour_hkd")
        self.internal_rate: Optional[Decimal] = (
            None if rate is None else decimal_of(rate, where + ".internal_cost_per_hour_hkd")
        )
        override = (outsourcing or {}).get("price_override_hkd")
        self.price_override: Optional[Decimal] = (
            None if override is None else decimal_of(override, where + ".outsourcing.price_override_hkd")
        )
        self.routes: Dict[str, Route] = {}
        for position_r, entry in enumerate((outsourcing or {}).get("routes") or []):
            route = Route(entry, "%s.outsourcing.routes[%d]" % (where, position_r))
            self.routes[route.id] = route
        documents = record.get("documents")
        self.documents: List[Tuple[str, date]] = []
        for position_d, entry in enumerate(documents or []):
            ready = entry.get("ready_date")
            if ready is None:
                continue
            self.documents.append(
                (
                    str(entry.get("document_id") or "doc-%d" % position_d),
                    parse_date(ready, "%s.documents[%d].ready_date" % (where, position_d)),
                )
            )

    def route(self, route_id: str) -> Optional[Route]:
        return self.routes.get(route_id)

    @property
    def statutory_filing_fee(self) -> Optional[Decimal]:
        """The fixed filing fee the document supplies for this package, or `None` when it supplies none.

        AUD-2 (v1.0.2): this fee sits outside Z -- it is fixed and non-differential, and no schedule creates
        or saves it -- but the record still *reports* it, and a reported figure the checker never recomputes
        is a claim nobody checked. `check_cost` reconciles the reporting lines, so it needs the fee from the
        specification rather than from the record under examination.
        """
        value = self.raw.get("statutory_filing_fee_hkd")
        return None if value is None else decimal_of(value, "tasks[%s].statutory_filing_fee_hkd" % self.id)

    def effective_price(self, route: Route) -> Decimal:
        """D-188: a stated `price_override_hkd` **replaces** the route's list price; it is never additive."""
        return route.price if self.price_override is None else self.price_override

    def billed_outsourcing_cost(self, route: Route) -> Decimal:
        """The money selecting `route` for this task actually adds to Z, in `Decimal`.

        One definition, used by the cost recomputation, by the infeasibility certificates and by the
        atomic-schedule search, so the three can never drift into different prices for the same branch
        (V101-1). It is the effective price (a stated `price_override_hkd` **replaces** the list price,
        D-188) **plus** the selected route's surcharge — the surcharge is charged only for the route that
        is actually chosen. The list price never appears on its own: at `benchmark-five-cases/E` the list
        figure is 500.00 against a 650.00 bill, and pricing a branch at the list figure would under-state
        Z by 150.00.
        """
        return self.effective_price(route) + route.surcharge

    def route_disqualifications(self, route: Route) -> List[str]:
        """Every reason this route may not be selected, in words, in one place.

        The same list decides admissibility for the schedule checks, for the infeasibility certificates and
        for the atomic-schedule search, so no caller can admit a route another refuses (V101-1 defect 2).
        """
        reasons: List[str] = []
        if not self.outsourcing_permitted:
            reasons.append("the specification does not permit outsourcing this package")
        if not route.permitted:
            reasons.append("route %s is not permitted" % route.id)
        if route.intake < self.ready:
            reasons.append(
                "its intake_date %s precedes ready_date %s, so the documents do not exist at hand-over"
                % (route.intake.isoformat(), self.ready.isoformat())
            )
        if route.intake > self.deadline:
            reasons.append(
                "its intake_date %s is after deadline_date %s, so the hand-over alone misses the deadline"
                % (route.intake.isoformat(), self.deadline.isoformat())
            )
        if route.completion > self.deadline:
            reasons.append(
                "its promised_completion_date %s is after deadline_date %s"
                % (route.completion.isoformat(), self.deadline.isoformat())
            )
        return reasons

    def route_is_usable(self, route: Route) -> bool:
        """Whether this route may actually be selected — the single admissibility test.

        `R*_j = { r : permitted ∧ intake_date >= ready_date ∧ promised_completion_date <= deadline_date }`
        (`regufin/validate/derive.py`), plus the document-level `outsourcing.permitted` switch and the
        route's intake falling inside the deadline: a hand-over after the deadline cannot deliver a NAR1
        package on time either. The certificate code and the atomic-schedule search both ask this question
        through this method, so a route the search refuses can no longer be counted by a certificate as
        hours the budget can lift (V101-1 defect 2).
        """
        return not self.route_disqualifications(route)

    def usable_routes(self) -> List[Route]:
        """Every route `route_is_usable` admits, in the specification's own order."""
        return [self.routes[route_id] for route_id in sorted(self.routes) if self.route_is_usable(self.routes[route_id])]

    def internal_cost(self) -> Decimal:
        """`rate * duration_hours` when the rate is declared; 0 when the leaf is absent (declared behaviour)."""
        if self.internal_rate is None:
            return Decimal(0)
        return self.internal_rate * self.hours


def _backward_working_day(calendar: Calendar, day: date) -> date:
    """M-BLK-15: a derived deadline snaps **backward** to the previous firm working day, never forward."""
    cursor = day
    guard = 0
    while guard < 400:
        if calendar.is_working_day(cursor) and calendar.first <= cursor <= calendar.last:
            return cursor
        cursor -= timedelta(days=1)
        guard += 1
    raise InputError("no working day at or before %s inside the window" % day.isoformat())


class ParameterSet(object):
    """The specification, read once, in the form the checks need."""

    def __init__(self, spec: Dict) -> None:
        self.spec = spec
        self.calendar = Calendar(spec)
        employees = spec.get("employees")
        if not isinstance(employees, list) or not employees:
            raise InputError("employees[] must be a non-empty list")
        self.employees: Dict[str, Employee] = {}
        for record in employees:
            employee = Employee(record)
            if employee.id in self.employees:
                raise InputError("duplicate employee_id %r" % employee.id)
            self.employees[employee.id] = employee
        tasks = spec.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            raise InputError("tasks[] must be a non-empty list")
        self.tasks: Dict[str, Task] = {}
        self.task_order: List[str] = []
        for position, record in enumerate(tasks):
            task = Task(record, self.calendar, position)
            if task.id in self.tasks:
                raise InputError("duplicate task_id %r" % task.id)
            self.tasks[task.id] = task
            self.task_order.append(task.id)
        budget = spec.get("budget") or {}
        self.budget = decimal_of(budget.get("approved_amount_hkd"), "budget.approved_amount_hkd")
        # D-134: the verifier stops inventing the currency the validator refuses to accept as absent. Before this,
        # `spec.get("currency", "HKD")` made a currency-less document pass here while `spec/validator.py:143`
        # refused it, so the two layers disagreed about the same input. The risk is accepted knowingly: a fixture
        # that reaches the verifier without a currency now fails, and the regression suite decides whether that is
        # a fixture defect or a policy error.
        currency = spec.get("currency")
        if not isinstance(currency, str) or not currency:
            raise InputError("spec.currency is required and must be a non-empty string; it is not defaulted here")
        self.currency = currency

    def employee(self, employee_id: str) -> Employee:
        try:
            return self.employees[employee_id]
        except KeyError:
            raise InputError("schedule names employee %r, which the specification does not contain" % employee_id)

    def task(self, task_id: str) -> Task:
        try:
            return self.tasks[task_id]
        except KeyError:
            raise InputError("schedule names task %r, which the specification does not contain" % task_id)


# --------------------------------------------------------------------------------------------------
# workload, overtime, cost — computed from raw hours, never from a reported attribution
# --------------------------------------------------------------------------------------------------


def workload(assignments: Iterable[Tuple[str, date, Decimal]]) -> Dict[Tuple[str, date], Decimal]:
    """W[e,d] = Σ hours of the assignments placed on employee `e` on date `d` (MODEL_NOTE §4, §7 D)."""
    totals: Dict[Tuple[str, date], Decimal] = {}
    for employee_id, day, hours in assignments:
        totals[(employee_id, day)] = totals.get((employee_id, day), Decimal(0)) + hours
    return totals


def minimal_overtime(load: Decimal, regular: Decimal) -> Decimal:
    """`o = max(0, W − cap_reg)` (MODEL_NOTE §6.4 tightness; exact, never rounded)."""
    slack = load - regular
    return slack if slack > 0 else Decimal(0)


def money(value: Decimal) -> str:
    """Render 2 dp **from** an exact value; never round into a decision (D-019)."""
    return "{0:.2f}".format(value)


def quantise(value: Decimal) -> Decimal:
    """Two-decimal rounding used only for rendering a figure that must be a whole cent."""
    return value.quantize(Decimal("0.01"))
