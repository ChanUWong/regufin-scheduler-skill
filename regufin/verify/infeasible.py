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
"""

from __future__ import annotations

from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from .derive import ParameterSet, money

ENUMERATION_NODE_CAP = 200000


class _Truncated(Exception):
    """Raised internally when the node cap is reached: 'exhaustive' can only be claimed when it is not."""


def _choices(parameters: ParameterSet, task) -> List[Tuple[str, str, Optional[object]]]:
    """Every atomic placement this task admits, under A–H as the checker reads them."""
    choices: List[Tuple[str, str, Optional[object]]] = []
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
            choices.append(("in_house", employee_id, day))
    if task.outsourcing_permitted:
        for route_id in sorted(task.routes):
            route = task.routes[route_id]
            # C applies to the outsourced leg too: work may not be handed over before the documents exist,
            # and an intake before ready_date would be exactly that (this is the hole that made a
            # ready_after_deadline certificate look refutable before it was checked against outsourcing).
            if (
                route.permitted
                and route.intake >= task.ready
                and route.intake <= task.deadline
                and route.completion <= task.deadline
            ):
                choices.append(("outsourced", route_id, None))
    return choices


def enumerate_atomic_schedules(parameters: ParameterSet, node_cap: int = ENUMERATION_NODE_CAP) -> Dict:
    """Exhaustive search for one atomic, feasible, in-budget schedule.

    Sound in both directions while it is exhaustive: a witness refutes an infeasibility claim, and an empty
    result over a fully searched space *is* a proof of emptiness (the space is finite: each task takes one
    eligible employee-day or one permitted route, so the product is finite and small for the cases this is
    used on). The node cap exists so a large instance degrades to `exhaustive: false` instead of hanging.
    """
    tasks = [parameters.task(task_id) for task_id in parameters.task_order]
    options = [_choices(parameters, task) for task in tasks]
    budget = parameters.budget
    state = {
        "nodes": 0,
        "feasible": None,
        "truncated": False,
    }

    def overtime_cost(employee, load: Decimal) -> Decimal:
        overtime = load - employee.regular
        if overtime <= 0:
            return Decimal(0)
        rate = employee.rate if employee.rate is not None else Decimal(0)
        return overtime * rate

    def search(position: int, loads: Dict, cost: Decimal, chosen: List[Dict]) -> None:
        state["nodes"] += 1
        if state["nodes"] > node_cap:
            state["truncated"] = True
            raise _Truncated()
        if position == len(tasks):
            state["feasible"] = list(chosen)
            return
        task = tasks[position]
        for kind, first, second in options[position]:
            if kind == "outsourced":
                route = task.routes[first]
                new_cost = cost + route.price
                if new_cost > budget:
                    continue  # cost only grows from here, so this branch cannot come back under budget
                chosen.append(
                    {
                        "task_id": task.id,
                        "mode": "outsourced",
                        "route_id": first,
                        "promised_completion_date": route.completion.isoformat(),
                        # The quotation's intake, not `max(ready, intake)`: a witness that silently moved the
                        # hand-over date would be describing a schedule nobody can actually buy.
                        "intake_date": route.intake.isoformat(),
                        "package_price_hkd": str(route.price),
                    }
                )
                search(position + 1, loads, new_cost, chosen)
                chosen.pop()
            else:
                employee = parameters.employees[first]
                key = (first, second)
                load = loads.get(key, Decimal(0))
                new_load = load + task.hours
                if new_load > employee.capacity_per_day:
                    continue  # the daily ceiling is monotone in the load, so pruning is safe
                overtime = new_load - employee.regular
                if overtime > employee.cap_ot:
                    continue
                new_cost = cost - overtime_cost(employee, load) + overtime_cost(employee, new_load)
                if new_cost > budget:
                    continue
                loads[key] = new_load
                chosen.append(
                    {
                        "task_id": task.id,
                        "mode": "in_house",
                        "employee_id": first,
                        "work_date": second.isoformat(),
                        "hours": str(task.hours),
                    }
                )
                search(position + 1, loads, new_cost, chosen)
                chosen.pop()
                loads[key] = load

    exhaustive = True
    try:
        search(0, {}, Decimal(0), [])
    except _Truncated:
        exhaustive = False
    return {
        "method": "exhaustive enumeration of atomic assignments (one employee-day or one route per task)",
        "tasks": len(tasks),
        "nodes": state["nodes"],
        "node_cap": node_cap,
        "exhaustive": exhaustive and not state["truncated"],
        "feasible_example": state["feasible"],
    }


def _binding(constraint: Optional[str]) -> List[str]:
    if not constraint:
        return []
    return [letter.strip() for letter in constraint.split("+") if letter.strip()]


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
    if certificates:
        named: List[str] = []
        for certificate in certificates:
            named.extend(_binding(certificate.get("constraint")))
        names = ", ".join(sorted(set(named))) or "no letter (capacity over the window)"
        return {
            "verdict": "INFEASIBILITY_CORROBORATED",
            "reason_class": "infeasibility_proven",
            "corroboration": corroboration,
            "note": "no schedule exists to verify; the claim is corroborated by the checker's own certificate "
            "on %s — not by the solver's word (D-020)" % names,
        }
    if enumeration["exhaustive"]:
        return {
            "verdict": "INFEASIBILITY_CORROBORATED",
            "reason_class": "infeasibility_proven",
            "corroboration": corroboration,
            "note": "no schedule exists to verify; the claim is corroborated by exhaustion — %d atomic "
            "assignment space(s) searched, none admissible" % enumeration["nodes"],
        }
    return {
        "verdict": "INFEASIBILITY_ASSERTED_UNPROVEN",
        "reason_class": "infeasibility_asserted",
        "corroboration": corroboration,
        "note": "the solver asserts infeasibility; no certificate reproduces it and the enumeration did not "
        "exhaust the space (%d nodes against a cap of %d), so this stays an assertion (D-020)"
        % (enumeration["nodes"], enumeration["node_cap"]),
    }