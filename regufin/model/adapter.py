"""Trusted adapter: confirmed scheduling specification -> COPT model parameters.

The adapter is the only door into `src/regufin/model/`.  It calls the validator, requires
`ACCEPTED`, carries the input version and `content_hash` through, and refuses anything else with
the rule that refused it.  Nothing is repaired, defaulted or "mostly accepted": a document the
validator blocks is a document this layer does not model.

Provenance of every number: `hours`, `cap_reg`, `cap_ot`, `rate_ot`, `p[j,r]`, `B`, `rel`, `dl`
and `R*_j` are taken from the validator's stage-4 derived view, not re-derived here.  Re-deriving
day indices in a second place is how two layers come to disagree, so this module consumes the
derived view and only *looks up* raw route attributes by `route_id` (a price and a provider name
are not day arithmetic).

Money is kept in `Decimal` for reporting (D-019: no rounding into any figure that decides
compliance) and converted to `float` only at the COPT boundary.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from ..validate import validate_document

#: Fields the adapter requires from the derived view.  A missing one is an adapter defect, not an
#: input defect -- the validator accepted the document, so it must be able to supply them.
_REQUIRED_TASK_KEYS = ("task_id", "client_id", "duration_hours", "rel", "dl")
_REQUIRED_EMPLOYEE_KEYS = ("employee_id", "cap_reg", "cap_ot", "available_day_indices")


def D(value: Any) -> Optional[Decimal]:
    """Exact decimal from an input number via its shortest round-trip string.

    `Decimal(0.1)` is 0.1000000000000000055511151231257827; `Decimal("0.1")` is 0.1.  Inputs are
    read as JSON numbers, so `str()` recovers the decimal the author wrote.
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return None
    return Decimal(str(value))


def _opt_float(value: Any) -> Optional[float]:
    """An **optional** numeric leaf: absent -> `None`, present -> the number.

    The two states are kept distinct on purpose. D-188 makes "absent" the extension switched off at
    exactly 0, and that zero is a *declared* consequence at the point of use (`Task.internal_cost_hkd`,
    `Route.surcharge`), not a substitution made here: collapsing `None` into `0.0` at the boundary would
    make "the document said 0.00" and "the document said nothing" indistinguishable in the evidence.

    A present non-number raises rather than being coerced: the validator refuses such a document before
    this layer sees it, so reaching this line means a caller skipped validation and the model must not
    invent a figure for it.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("an optional cost leaf must be a finite number when present, got %r" % (value,))
    return float(value)


@dataclass(frozen=True)
class Employee:
    employee_id: str
    cap_reg: float
    cap_ot: float
    rate_ot: Optional[float]
    salary_hkd_per_period: Optional[float]
    authorised: bool
    eligible_task_ids: Tuple[str, ...]
    available_day_indices: Tuple[int, ...]
    unavailable_dates: Tuple[str, ...]
    #: RF-4A-030: optional weekly overtime cap (hours per week). `None` = the firm declared none; the model
    #: then builds no `W` row and the report must say the cap is unmodelled. Never defaulted to 0 or to ∞.
    cap_week: Optional[float] = None

    def eligible_for(self, task_id: str) -> bool:
        """E requires **both** facts (MODEL_NOTE §7 E): listed as eligible **and** authorised."""
        return bool(self.authorised) and task_id in self.eligible_task_ids


@dataclass(frozen=True)
class Route:
    """One admissible (`R*_j`) outsourcing route.  Whole-package price, not per hour."""

    route_id: str
    provider_id: Optional[str]
    package_price_hkd: float
    intake_date: Optional[str]
    promised_completion_date: Optional[str]
    intake_index: Optional[int]
    done_index: Optional[int]
    #: D-188 / RF-6A-001: optional add-on charged **only when this route is selected**. `None` means the
    #: field is absent from the document, which is the extension switched off at exactly 0 — a declared
    #: behaviour, not a default supplied here. A present value is carried verbatim (the validator has
    #: already refused anything negative or not 2 dp).
    surcharge_hkd: Optional[float] = None
    admissible: bool = True
    admissibility_basis: str = "validator R*_j (permitted AND intake >= ready AND completion <= deadline)"

    def surcharge(self) -> float:
        """The surcharge in HKD, 0 when the field is absent. Never a substituted figure: absent *is* 0."""
        return 0.0 if self.surcharge_hkd is None else float(self.surcharge_hkd)


@dataclass(frozen=True)
class Task:
    task_id: str
    client_id: str
    hours: float
    rel: int
    dl: int
    deadline_basis: str
    deadline_date: str
    statutory_deadline_date: Optional[str] = None
    deadline_buffer_days: Optional[int] = None
    deadline_snapped: bool = False
    deadline_snap_days: Optional[int] = None
    statutory_filing_fee_hkd: Optional[float] = None
    #: D-188 / RF-6A-001, both optional and both `None` when the document does not state them:
    #:   * `internal_cost_per_hour_hkd` prices internal processing at `rate * hours` and is charged only
    #:     when the task is done in house;
    #:   * `price_override_hkd` **replaces** `routes[].package_price_hkd` for whichever route of this task
    #:     is selected. It is never added on top of a route price.
    #: `None` here is the extension off at exactly 0, which is declared behaviour (D-188), not a default
    #: invented by this layer.
    internal_cost_per_hour_hkd: Optional[float] = None
    price_override_hkd: Optional[float] = None
    routes: Tuple[Route, ...] = ()

    def effective_price(self, route: Route) -> float:
        """The outsourcing price that enters Z for `route`: the override when stated, else the list price.

        One accessor, used by the objective, the budget row, the tie-break and the report, so "the override
        replaces and never adds" is enforced in a single place rather than restated at four call sites.
        """
        if self.price_override_hkd is None:
            return float(route.package_price_hkd)
        return float(self.price_override_hkd)

    def internal_cost_hkd(self) -> float:
        """`rate * hours` for this task if done in house; 0 when the rate is absent."""
        if self.internal_cost_per_hour_hkd is None:
            return 0.0
        return float(self.internal_cost_per_hour_hkd) * float(self.hours)

    def has_internal_cost(self) -> bool:
        return self.internal_cost_per_hour_hkd is not None

    def has_price_override(self) -> bool:
        return self.price_override_hkd is not None


@dataclass(frozen=True)
class AdaptedSpec:
    """The model parameters, one confirmed spec version, with the provenance that produced them."""

    spec_version: str
    content_hash: str
    schema_version: str
    confirmed_at: Optional[str]
    confirmed_by: Optional[str]
    currency: str
    budget_hkd: float
    N: int
    days: Tuple[Tuple[int, str], ...]        # (day_index, ISO date)
    employees: Tuple[Employee, ...]
    tasks: Tuple[Task, ...]
    validation_warnings: Tuple[Dict[str, Any], ...] = ()
    #: RF-4A-030: `((week_id, (day_index, ...)), ...)` copied from the validator's derived view, which copied
    #: it from the document's `calendar.week_partition`. Empty means "no week boundary was declared" -- never
    #: "the weeks were inferred and happened to be empty".
    weeks: Tuple[Tuple[str, Tuple[int, ...]], ...] = ()
    adapted_at: str = ""

    # -- convenience -----------------------------------------------------------------------
    def day_date(self, index: int) -> str:
        for i, iso in self.days:
            if i == index:
                return iso
        raise KeyError(index)

    def task(self, task_id: str) -> Task:
        for t in self.tasks:
            if t.task_id == task_id:
                return t
        raise KeyError(task_id)

    def employee(self, employee_id: str) -> Employee:
        for e in self.employees:
            if e.employee_id == employee_id:
                return e
        raise KeyError(employee_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "spec_version": self.spec_version,
            "content_hash": self.content_hash,
            "schema_version": self.schema_version,
            "confirmed_at": self.confirmed_at,
            "confirmed_by": self.confirmed_by,
            "currency": self.currency,
            "budget_hkd": self.budget_hkd,
            "N": self.N,
            "days": [{"day_index": i, "date": d} for i, d in self.days],
            "weeks": [{"week_id": w, "day_indices": list(days)} for w, days in self.weeks],
            "employees": [e.__dict__ for e in self.employees],
            "tasks": [
                dict(t.__dict__,
                     routes=[r.__dict__ for r in t.routes])
                for t in self.tasks
            ],
            "validation_warning_count": len(self.validation_warnings),
        }


class AdapterRefusal(Exception):
    """Raised instead of a model when the document may not be modelled.

    Carries the validator's findings so a caller can name the rule (acceptance criterion (b)),
    never a paraphrase and never a default.
    """

    def __init__(
        self,
        reason: str,
        rule_ids: Tuple[str, ...] = (),
        findings: Optional[List[Dict[str, Any]]] = None,
        spec_version: Optional[str] = None,
        content_hash: Optional[str] = None,
        classification: Optional[str] = None,
        stages_run: Optional[List[int]] = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.rule_ids = tuple(rule_ids)
        self.findings = list(findings or [])
        self.spec_version = spec_version
        self.content_hash = content_hash
        self.classification = classification
        self.stages_run = list(stages_run or [])

    def to_dict(self) -> Dict[str, Any]:
        return {
            "refused": True,
            "reason": self.reason,
            "rule_ids": list(self.rule_ids),
            "classification": self.classification,
            "stages_run": self.stages_run,
            "spec_version": self.spec_version,
            "content_hash": self.content_hash,
            "findings": self.findings,
            "no_model_built": True,
        }


def _index_lookup(derived: Dict[str, Any]) -> Dict[str, int]:
    return {entry["date"]: entry["index"] for entry in derived.get("day_index") or []}


def rate_contract_violation(employee: "Employee") -> Optional[str]:
    """The overtime-rate contract, as a predicate so it can be tested without a document.

    Two faults, both refused rather than resolved:
      * `cap_ot > 0` and no rate -- a missing rate is **not** zero, and treating it as zero makes
        overtime look free, which is the expensive direction of error (MODEL_NOTE §6.4);
      * `cap_ot == 0` and a rate supplied -- a price for work that cannot be done.

    Measured (2026-11-22): the validator already blocks both, the first as **BLK-06** ("the
    optimised quantity would be invented").  This predicate is therefore defence in depth: it
    fires if a future validator change, or a caller that skips the validator, delivers a derived
    view the model cannot price honestly.  `optimizer._rate` is the third gate.
    """
    if employee.cap_ot > 0 and employee.rate_ot is None:
        return ("employee %s permits overtime (cap_ot=%s) but no overtime rate reached the model: "
                "a missing rate is not zero, and substituting 0 would make overtime look free "
                "(M-BLK-02; MODEL_NOTE §6.4)" % (employee.employee_id, employee.cap_ot))
    if employee.cap_ot <= 0 and employee.rate_ot is not None:
        return ("employee %s has overtime_cap_hours=%s (no overtime permitted) but supplies a "
                "rate %s: a rate where overtime cannot be worked is a contradiction the model "
                "will not resolve by ignoring it (M-BLK-02)"
                % (employee.employee_id, employee.cap_ot, employee.rate_ot))
    return None


def adapt(doc: Any, previous_spec_version: Optional[str] = None) -> AdaptedSpec:
    """Validate `doc` and convert it into model parameters, or refuse.

    The validator is called here rather than trusted from a caller: "we validated it earlier" is
    not a property of the document handed in.
    """
    if not isinstance(doc, dict):
        raise AdapterRefusal(
            "adapter input is not a scheduling specification object (got %s); nothing was "
            "modelled" % type(doc).__name__)

    result = validate_document(doc, previous_spec_version=previous_spec_version)
    payload = result.to_dict()
    if not result.accepted:
        findings = list(payload.get("violations") or [])
        raise AdapterRefusal(
            "the validator did not accept this document, so no model may be built from it "
            "(verdict %s)" % result.classification,
            rule_ids=tuple(result.rule_ids),
            findings=findings,
            spec_version=doc.get("spec_version"),
            content_hash=doc.get("content_hash"),
            classification=result.classification,
            stages_run=payload.get("stages_run"),
        )

    derived = result.derived
    if not isinstance(derived, dict) or not derived.get("N"):
        raise AdapterRefusal(
            "the document was accepted but carries no derived view (stage 4 did not run); the "
            "adapter will not derive day indices itself",
            rule_ids=tuple(result.rule_ids),
            spec_version=doc.get("spec_version"),
            content_hash=doc.get("content_hash"),
            classification=result.classification,
            stages_run=payload.get("stages_run"),
        )

    index = _index_lookup(derived)
    iso_by_index = {v: k for k, v in index.items()}

    employees: List[Employee] = []
    for raw in derived.get("employees") or []:
        missing = [k for k in _REQUIRED_EMPLOYEE_KEYS if k not in raw]
        if missing:
            raise AdapterRefusal(
                "derived employee record is missing %s; refusing rather than defaulting"
                % missing, rule_ids=("ADAPTER",),
                spec_version=doc.get("spec_version"), content_hash=doc.get("content_hash"))
        employees.append(
            Employee(
                employee_id=raw["employee_id"],
                cap_reg=float(raw["cap_reg"]),
                cap_ot=float(raw["cap_ot"]),
                rate_ot=(None if raw.get("rate_ot") is None else float(raw["rate_ot"])),
                salary_hkd_per_period=raw.get("salary_hkd_per_period"),
                authorised=bool(raw.get("authorised")),
                eligible_task_ids=tuple(raw.get("eligible_task_ids") or ()),
                available_day_indices=tuple(int(i) for i in raw["available_day_indices"]),
                unavailable_dates=tuple(raw.get("unavailable_dates") or ()),
                cap_week=(None if raw.get("overtime_cap_hours_per_week") is None
                          else float(raw["overtime_cap_hours_per_week"])),
            )
        )

    # HF-1 (found on inspection, not by a red test): `rate_ot or 0` would turn a missing overtime
    # rate into HK$0/h and fail in the expensive direction -- overtime would look free and the
    # model would buy it.  RC-1 cannot expose this (its rate is present), so it is refused here
    # explicitly, with the cause named, and the objective never sees a substituted number.
    for emp in employees:
        violation = rate_contract_violation(emp)
        if violation is not None:
            raise AdapterRefusal(
                violation, rule_ids=("M-BLK-02",), spec_version=doc.get("spec_version"),
                content_hash=doc.get("content_hash"), classification=result.classification,
                stages_run=payload.get("stages_run"))

    # Raw routes, indexed by (task position, route_id), to look up price/provider/dates.
    # D-188 / RF-6A-001: the two task-level optional cost leaves are looked up the same way, from the
    # *document* rather than from the derived view — the derived view carries day indices, not prices,
    # and this module deliberately does not re-derive day arithmetic (module docstring).
    raw_tasks = doc.get("tasks") or []
    raw_routes: Dict[Tuple[int, str], Dict[str, Any]] = {}
    raw_internal_rate: Dict[int, Any] = {}
    raw_price_override: Dict[int, Any] = {}
    for pos, raw_task in enumerate(raw_tasks):
        if not isinstance(raw_task, dict):
            continue
        if "internal_cost_per_hour_hkd" in raw_task:
            raw_internal_rate[pos] = raw_task.get("internal_cost_per_hour_hkd")
        outsourcing = raw_task.get("outsourcing") or {}
        if isinstance(outsourcing, dict) and "price_override_hkd" in outsourcing:
            raw_price_override[pos] = outsourcing.get("price_override_hkd")
        for route in outsourcing.get("routes") or []:
            rid = route.get("route_id")
            if rid is not None:
                raw_routes[(pos, rid)] = route

    tasks: List[Task] = []
    for pos, raw in enumerate(derived.get("tasks") or []):
        missing = [k for k in _REQUIRED_TASK_KEYS if k not in raw]
        if missing:
            raise AdapterRefusal(
                "derived task record is missing %s; refusing rather than defaulting"
                % missing, rule_ids=("ADAPTER",),
                spec_version=doc.get("spec_version"), content_hash=doc.get("content_hash"))
        if raw["rel"] is None or raw["dl"] is None:
            raise AdapterRefusal(
                "task %s has no day indices (rel=%r, dl=%r) after validation; a model cannot be "
                "built on an unresolvable date" % (raw["task_id"], raw["rel"], raw["dl"]),
                rule_ids=("ADAPTER",),
                spec_version=doc.get("spec_version"), content_hash=doc.get("content_hash"))

        routes: List[Route] = []
        for rid in raw.get("R_star") or []:
            route = raw_routes.get((pos, rid))
            if route is None:
                raise AdapterRefusal(
                    "route %s is admissible for task %s but absent from the document; refusing"
                    % (rid, raw["task_id"]), rule_ids=("ADAPTER",),
                    spec_version=doc.get("spec_version"), content_hash=doc.get("content_hash"))
            routes.append(
                Route(
                    route_id=rid,
                    provider_id=route.get("provider_id"),
                    package_price_hkd=float(route["package_price_hkd"]),
                    intake_date=route.get("intake_date"),
                    promised_completion_date=route.get("promised_completion_date"),
                    intake_index=index.get(route.get("intake_date") or ""),
                    done_index=index.get(route.get("promised_completion_date") or ""),
                    surcharge_hkd=_opt_float(route.get("surcharge_hkd")),
                )
            )

        tasks.append(
            Task(
                task_id=raw["task_id"],
                client_id=raw.get("client_id"),
                hours=float(raw["duration_hours"]),
                rel=int(raw["rel"]),
                dl=int(raw["dl"]),
                deadline_basis=raw.get("deadline_basis") or "supplied",
                deadline_date=raw.get("deadline_date") or iso_by_index.get(int(raw["dl"]), ""),
                statutory_deadline_date=raw.get("statutory_deadline_date"),
                deadline_buffer_days=raw.get("deadline_buffer_days"),
                deadline_snapped=bool(raw.get("snap_days") or raw.get("deadline_snapped") or False),
                deadline_snap_days=raw.get("snap_days"),
                statutory_filing_fee_hkd=raw.get("statutory_filing_fee_hkd"),
                internal_cost_per_hour_hkd=_opt_float(raw_internal_rate.get(pos)),
                price_override_hkd=_opt_float(raw_price_override.get(pos)),
                routes=tuple(routes),
            )
        )

    budget = derived.get("budget_hkd")
    if budget is None:
        raise AdapterRefusal(
            "no approved budget reached the derived view; G cannot be modelled without a ceiling "
            "and the adapter will not supply a default",
            rule_ids=("ADAPTER",), spec_version=doc.get("spec_version"),
            content_hash=doc.get("content_hash"))

    weeks = tuple(
        (str(entry.get("week_id")), tuple(int(i) for i in entry.get("day_indices") or ()))
        for entry in (derived.get("weeks") or [])
    )
    warnings = tuple(payload.get("warnings") or [])
    return AdaptedSpec(
        spec_version=doc.get("spec_version") or "",
        content_hash=doc.get("content_hash") or "",
        schema_version=doc.get("schema_version") or "",
        confirmed_at=doc.get("confirmed_at"),
        confirmed_by=doc.get("confirmed_by"),
        currency=doc.get("currency") or "",
        budget_hkd=float(budget),
        N=int(derived["N"]),
        days=tuple(sorted(((int(i), d) for d, i in index.items()), key=lambda p: p[0])),
        employees=tuple(employees),
        tasks=tuple(tasks),
        validation_warnings=warnings,
        weeks=weeks,
        adapted_at=_dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    )
