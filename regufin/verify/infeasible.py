"""Corroborating an infeasibility claim that has no schedule behind it (RF-4-002 item 5).

A solver-certified infeasible model carries no candidate schedule, so there is nothing to check a schedule
*against*. Claiming "verified" here would be the exact substitution of words this layer exists to prevent, so
an infeasibility claim gets a **separate result** with its own verdict words and an empty `checks_run`:

* `INFEASIBILITY_CORROBORATED` — the checker reproduced a proof of emptiness, either from one of the
  certificates in `checks.infeasibility_certificates` or by exhausting the atomic-assignment space itself.
* `INFEASIBILITY_ASSERTED_UNPROVEN` — neither reproduced it. That is not a refutation; it is the honest
  statement that the instance may still be infeasible for a reason the checker cannot see.
* `FAIL` — the enumeration **produced** an admissible schedule. An asserted impossibility plus a witness is
  a refuted claim, and the witness is then judged by the ordinary checker rather than by the enumerator's own
  predicates, so the refutation does not rest on the code that produced it.

`binding_constraints` is the machine-readable carrier the consumer review asked for: the certificate already
names `D`, `D+G` or `E`; here it becomes a field, not a sentence inside `diagnostics`.

## The money this search uses (D-188, FT-17 item B)

The search is a **proof about the same objective the checker later recomputes**, so it prices a branch with
exactly the four terms `checks.check_cost` bills and with the same accessors:

* overtime — `max(0, W - cap_reg) x rate`, recomputed from the hours this search itself placed;
* outsourcing — `task.effective_price(route)`, i.e. a stated `price_override_hkd` **replaces** the list price
  and is never added to it;
* route surcharge — charged only for the route the branch actually selects;
* internal processing — `internal_cost_per_hour_hkd x duration_hours`, charged only when the task is done in
  house.

Before FT-17 this function added `route.price` alone. On the E case that under-priced the only admissible
outsourcing route by 150 HKD (list 500 against a 600 override plus a 50 surcharge) and ignored 230 HKD of
internal processing, so at a 979.99 budget the search produced a "witness" that the ordinary checker then
rejected: the true claim of infeasibility came back `INFEASIBILITY_ASSERTED_UNPROVEN` with no proof behind
it. Pricing the branch with the billed amount is what makes the exhaustion a proof of the same question.

The weekly overtime cap (RF-4A-030) is enforced here too, aggregated over the document's own
`calendar.week_partition`. When an employee declares a weekly cap but the partition cannot be located, the
cap is **unenforceable**, the space is not exhausted, and the caller is told so instead of being handed a
proof that leans on an inference.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from .derive import ParameterSet, minimal_overtime, money

ENUMERATION_NODE_CAP = 200000


class _Truncated(Exception):
    """Raised internally when the node cap is reached: 'exhaustive' can only be claimed when it is not."""


def _billed(task, route) -> Decimal:
    """What selecting `route` for `task` adds to Z: effective price (override replaces list) + surcharge."""
    return task.billed_outsourcing_cost(route)


def _week_unverifiable(parameters: ParameterSet) -> Optional[str]:
    """The reason a declared weekly cap cannot be enforced, or None when every declared cap is located."""
    calendar = parameters.calendar
    for employee_id in sorted(parameters.employees):
        employee = parameters.employees[employee_id]
        if employee.cap_week is not None and calendar.week_problem is not None:
            return (
                "employee %s declares overtime_cap_hours_per_week %s but %s"
                % (employee_id, money(employee.cap_week), calendar.week_problem)
            )
    return None


def _choices(parameters: ParameterSet, task) -> List[Dict]:
    """Every atomic placement this task admits, under A–H as the checker reads them."""
    choices: List[Dict] = []
    for employee_id in sorted(parameters.employees):
        employee = parameters.employees[employee_id]
        if not (employee.trained_for(task.id) and employee.authorised):
            continue
        # one package, one day: the whole duration must fit the employee's ceiling on that day
        if task.hours > employee.capacity_per_day:
            continue
        for day in parameters.calendar.days:
            if day in employee.unavailable:
                continue
            if day < task.ready or day > task.deadline:
                continue
            # A declared weekly cap whose week this date is not in cannot be enforced anywhere, so no
            # in-house placement on that date is admissible (the checker refuses the same record).
            if employee.cap_week is not None and parameters.calendar.week_of(day) is None:
                continue
            choices.append(
                {
                    "mode": "in_house",
                    "employee_id": employee_id,
                    "day": day,
                    "internal": task.internal_cost(),
                }
            )
    if task.outsourcing_permitted:
        for route_id in sorted(task.routes):
            route = task.routes[route_id]
            # One admissibility predicate, shared with the certificates: a route the certificates count as
            # hours the budget can lift must be a route this search may actually place (V101-1 defect 2).
            if task.route_is_usable(route):
                choices.append({"mode": "outsourced", "route_id": route_id, "billed": _billed(task, route)})
    return choices


def enumerate_atomic_schedules(parameters: ParameterSet, node_cap: int = ENUMERATION_NODE_CAP) -> Dict:
    """Exhaustive search for one atomic, feasible, in-budget schedule.

    Sound in both directions while it is exhaustive: a witness refutes an infeasibility claim, and an empty
    result over a fully searched space *is* a proof of emptiness (the space is finite: each task takes one
    eligible employee-day or one permitted route, so the product is finite and small for the cases this is
    used on). The node cap exists so a large instance degrades to `exhaustive: false` instead of hanging, and
    so does a weekly cap whose week boundary cannot be read.
    """
    tasks = [parameters.task(task_id) for task_id in parameters.task_order]
    options = [_choices(parameters, task) for task in tasks]
    budget = parameters.budget
    calendar = parameters.calendar
    unverifiable = _week_unverifiable(parameters)
    weekly_capped = [employee_id for employee_id in sorted(parameters.employees)
                     if parameters.employees[employee_id].cap_week is not None]
    state = {
        "nodes": 0,
        "feasible": None,
        "truncated": False,
    }

    def step_cost(employee, before: Decimal, after: Decimal) -> Decimal:
        """The overtime this placement adds: the change in `max(0, W - cap_reg)`, times the stated rate."""
        delta = minimal_overtime(after, employee.regular) - minimal_overtime(before, employee.regular)
        if delta <= 0:
            return Decimal(0)
        rate = employee.rate if employee.rate is not None else Decimal(0)
        return delta * rate

    def search(position: int, loads: Dict, weeks: Dict, cost: Decimal, chosen: List[Dict]) -> None:
        state["nodes"] += 1
        if state["nodes"] > node_cap:
            state["truncated"] = True
            raise _Truncated()
        if position == len(tasks):
            state["feasible"] = list(chosen)
            return
        task = tasks[position]
        for option in options[position]:
            if option["mode"] == "outsourced":
                route = task.routes[option["route_id"]]
                new_cost = cost + option["billed"]
                if new_cost > budget:
                    continue  # cost only grows from here, so this branch cannot come back under budget
                chosen.append(
                    {
                        "task_id": task.id,
                        "mode": "outsourced",
                        "route_id": option["route_id"],
                        "promised_completion_date": route.completion.isoformat(),
                        # The quotation's intake, not `max(ready, intake)`: a witness that silently moved the
                        # hand-over date would be describing a schedule nobody can actually buy.
                        "intake_date": route.intake.isoformat(),
                        # The billed figure, which is the override when one is stated (never list + override).
                        "package_price_hkd": str(task.effective_price(route)),
                        "surcharge_hkd": str(route.surcharge),
                    }
                )
                search(position + 1, loads, weeks, new_cost, chosen)
                chosen.pop()
            else:
                employee = parameters.employees[option["employee_id"]]
                day = option["day"]
                key = (option["employee_id"], day)
                load = loads.get(key, Decimal(0))
                new_load = load + task.hours
                if new_load > employee.capacity_per_day:
                    continue  # the daily ceiling is monotone in the load, so pruning is safe
                if minimal_overtime(new_load, employee.regular) > employee.cap_ot:
                    continue
                week_key = None
                week_total = Decimal(0)
                if employee.cap_week is not None:
                    week = calendar.week_of(day)
                    if week is None:
                        continue
                    week_key = (option["employee_id"], week)
                    week_total = weeks.get(week_key, Decimal(0)) + (
                        minimal_overtime(new_load, employee.regular)
                        - minimal_overtime(load, employee.regular)
                    )
                    if week_total > employee.cap_week:
                        continue  # the weekly cap is monotone in the overtime booked, so pruning is safe
                new_cost = cost + step_cost(employee, load, new_load) + option["internal"]
                if new_cost > budget:
                    continue
                loads[key] = new_load
                if week_key is not None:
                    weeks[week_key] = week_total
                chosen.append(
                    {
                        "task_id": task.id,
                        "mode": "in_house",
                        "employee_id": option["employee_id"],
                        "work_date": day.isoformat(),
                        "hours": str(task.hours),
                    }
                )
                search(position + 1, loads, weeks, new_cost, chosen)
                chosen.pop()
                if week_key is not None:
                    weeks[week_key] = week_total - (
                        minimal_overtime(new_load, employee.regular) - minimal_overtime(load, employee.regular)
                    )
                loads[key] = load

    exhaustive = True
    if unverifiable is None:
        try:
            search(0, {}, {}, Decimal(0), [])
        except _Truncated:
            exhaustive = False
    return {
        "method": "exhaustive enumeration of atomic assignments (one employee-day or one route per task)",
        "cost_rule": "Z = overtime + effective outsourcing price (override replaces list) + selected-route "
                     "surcharge + internal processing for in-house tasks; the same four terms the checker bills",
        "week_rule": "a declared overtime_cap_hours_per_week is enforced on the week the document's "
                     "calendar.week_partition assigns to each date",
        "tasks": len(tasks),
        "nodes": state["nodes"],
        "node_cap": node_cap,
        "exhaustive": exhaustive and not state["truncated"] and unverifiable is None,
        "unverifiable": unverifiable,
        "feasible_example": state["feasible"],
        # FT-20: which employees actually DECLARE a weekly cap in this document. The five shipped
        # benchmark cases declare none (measured: 0 hits for `overtime_cap_hours_per_week` across A-E), so
        # the corroboration note must not read as if their proofs rested on a weekly cap they never state.
        "employees_with_weekly_cap": weekly_capped,
    }


def _binding(constraint: Optional[str]) -> List[str]:
    if not constraint:
        return []
    return [letter.strip() for letter in constraint.split("+") if letter.strip()]


def _reproduced_certificates(parameters: ParameterSet, certificates: List[Dict]) -> List[Dict]:
    """The certificates that the checker's own rules still produce when re-derived here from the inputs.

    A certificate is evidence only if its predicate fires again under the money rule this search bills. The
    two used to be computed with different prices — the certificates filled their budget knapsack at
    `route.price`, the search at `effective_price + surcharge` — so on the professor's instance (list 1000,
    effective 650, budget 980) a certificate proved emptiness for a question nobody asked, and an incomplete
    search leaning on it came back `INFEASIBILITY_CORROBORATED`. Re-deriving here, and keeping only the
    certificates whose (kind, task) key survives, is what makes a fallback corroboration checkable rather than
    asserted (V101-1 defect 2).
    """
    from .checks import infeasibility_certificates  # local: checks imports this module

    derived = {
        (str(certificate.get("kind")), certificate.get("task")): certificate
        for certificate in infeasibility_certificates(parameters)
    }
    return [
        derived[(str(certificate.get("kind")), certificate.get("task"))]
        for certificate in certificates
        if (str(certificate.get("kind")), certificate.get("task")) in derived
    ]


def corroborate(parameters: ParameterSet, certificates: List[Dict], status: str) -> Dict:
    """The separate, differently labelled result an infeasibility claim receives."""
    enumeration = enumerate_atomic_schedules(parameters)
    binding: List[str] = []
    for certificate in certificates:
        for letter in _binding(certificate.get("constraint")):
            if letter not in binding:
                binding.append(letter)
    corroboration = {
        "claim": status,
        "certificates": certificates,
        "enumeration": enumeration,
        "binding_constraints": binding,
    }
    if enumeration["feasible_example"] is not None:
        return {
            "verdict": "FAIL",
            "reason_class": "claim_refuted",
            "corroboration": corroboration,
            "note": "the infeasibility claim is refuted: an atomic schedule exists and is held as a witness "
            "(judged by the ordinary checker, not by the search that produced it)",
        }
    if enumeration["unverifiable"] is not None:
        return {
            "verdict": "INFEASIBILITY_ASSERTED_UNPROVEN",
            "reason_class": "infeasibility_asserted",
            "corroboration": corroboration,
            "note": "the claimed infeasibility is not corroborated here: %s. The weekly cap cannot be "
            "enforced, so the assignment space is not exhausted and no proof of emptiness is claimed "
            "(RF-4A-030, FT-17)" % enumeration["unverifiable"],
        }
    if enumeration["exhaustive"]:
        capped = enumeration.get("employees_with_weekly_cap") or []
        week_scope = (
            "and the weekly overtime cap declared by %s" % ", ".join(capped) if capped
            else "under the document's daily caps and calendars (it declares no overtime_cap_hours_per_week, "
                 "so no weekly cap takes part in this proof)"
        )
        return {
            "verdict": "INFEASIBILITY_CORROBORATED",
            "reason_class": "infeasibility_proven",
            "corroboration": corroboration,
            "note": "no schedule exists to verify; the claim is corroborated by exhaustion — %d node(s) of the "
            "atomic-assignment space searched, none admissible under the four-term cost the checker bills "
            "(overtime + effective outsourcing price + selected-route surcharge + internal processing) %s "
            "(D-020, FT-17)" % (enumeration["nodes"], week_scope),
        }
    # V101-1 defect 2: an incomplete search may only lean on a certificate that re-derives from the inputs
    # under the money rule the search itself bills. "Non-empty certificates" was the old test, and it certified
    # instances a budget-billed certificate cannot exclude.
    reproduced = _reproduced_certificates(parameters, certificates)
    corroboration["certificates_reproduced"] = reproduced
    if reproduced:
        named: List[str] = []
        for certificate in reproduced:
            named.extend(_binding(certificate.get("constraint")))
        names = ", ".join(sorted(set(named))) or "no letter (capacity over the window)"
        return {
            "verdict": "INFEASIBILITY_CORROBORATED",
            "reason_class": "infeasibility_proven",
            "corroboration": corroboration,
            "note": "no schedule exists to verify; the claim is corroborated by the checker's own certificate "
            "on %s, re-derived here from the inputs under the money rule the atomic search bills (effective "
            "outsourcing price + selected-route surcharge) — not by the solver's word (D-020, V101-1)"
            % names,
        }
    if certificates:
        return {
            "verdict": "INFEASIBILITY_ASSERTED_UNPROVEN",
            "reason_class": "infeasibility_asserted",
            "corroboration": corroboration,
            "note": "the solver asserts infeasibility; the certificate(s) offered do not re-derive from the "
            "inputs under the billed money rule (a certificate priced at the list figure proves emptiness for a "
            "different question), and the enumeration did not exhaust the space (%d nodes against a cap of %d), "
            "so this stays an assertion (D-020, V101-1)"
            % (enumeration["nodes"], enumeration["node_cap"]),
        }
    return {
        "verdict": "INFEASIBILITY_ASSERTED_UNPROVEN",
        "reason_class": "infeasibility_asserted",
        "corroboration": corroboration,
        "note": "the solver asserts infeasibility; no certificate reproduces it and the enumeration did not "
        "exhaust the space (%d nodes against a cap of %d), so this stays an assertion (D-020)"
        % (enumeration["nodes"], enumeration["node_cap"]),
    }
