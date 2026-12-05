"""Stage 4 -- derivation.  Only reached when stages 1-3 produced nothing blocking.

Nothing here repairs, defaults or adjusts an input value.  It converts dates to day indices,
applies the `M-BLK-14` exclusions that stages 2-3 recorded, and echoes the arithmetic so an
auditor can recompute every date the model will see (D-018 `deadline_basis`, D-13 / D-14).

`R*_j = { r : permitted ∧ intake_date >= ready_date ∧ promised_completion_date <= deadline_date }`
with `permitted` meaning the flag is true **and** its approval basis is recorded (INPUT_SCHEMA §5).
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Dict, List, Optional

from .checks import Context, _num
from .dates import parse_iso_date


def _index_of(index: Dict[_dt.date, int], day: Optional[_dt.date]) -> Optional[int]:
    if day is None:
        return None
    return index.get(day)


def build(ctx: Context) -> Optional[Dict[str, Any]]:
    """Return the derived view, or None if the window/calendar never became usable."""
    cal = ctx.calendar
    if cal is None or ctx.window_start is None or ctx.window_end is None:
        return None
    days = cal.working_days(ctx.window_start, ctx.window_end)
    index = {day: i + 1 for i, day in enumerate(days)}
    window_start_index = 1  # a ready_date before the window maps to day 1 (INDEX §1)

    employees: List[Dict[str, Any]] = []
    for emp in ctx.employees:
        reg = _num(emp.get("regular_hours_per_day"))
        cap = _num(emp.get("overtime_cap_hours"))
        rate = _num(emp.get("overtime_rate_hkd_per_hour"))
        unavailable = set()
        for entry in emp.get("unavailable_dates") or []:
            day = parse_iso_date(entry)
            if day is not None:
                unavailable.add(day)
        available_days = [index[d] for d in days if d not in unavailable]
        employees.append(
            {
                "employee_id": emp.get("employee_id"),
                "cap_reg": reg,
                "cap_ot": cap,
                "rate_ot": rate,
                "salary_hkd_per_period": _num(emp.get("salary_hkd_per_period")),
                "authorised": emp.get("authorised"),
                "eligible_task_ids": list(emp.get("eligible_task_ids") or []),
                "unavailable_dates": sorted(d.isoformat() for d in unavailable),
                "available_day_indices": available_days,
                "day_ceiling_hours": (reg + cap) if reg is not None and cap is not None else None,
                # RF-4A-030: nullable and copied, never defaulted. `None` means "the firm did not declare
                # a weekly overtime cap", which is a different statement from 0 h and from "unlimited".
                "overtime_cap_hours_per_week": _num(emp.get("overtime_cap_hours_per_week")),
            }
        )

    tasks: List[Dict[str, Any]] = []
    for i, task in enumerate(ctx.tasks):
        info = ctx.deadlines.get(i)
        ready = parse_iso_date(task.get("ready_date"))
        rel_index = window_start_index if ready is not None and ctx.window_start and ready < ctx.window_start else _index_of(index, ready)
        dl_index = _index_of(index, info.day) if info is not None else None
        record: Dict[str, Any] = {
            "task_id": task.get("task_id"),
            "client_id": task.get("client_id"),
            "duration_hours": _num(task.get("duration_hours")),
            "ready_date": ready.isoformat() if ready else None,
            "rel": rel_index,
            "dl": dl_index,
        }
        if info is not None:
            record.update(info.to_dict())
        record["B1_admissible_days"] = (
            list(range(1, dl_index + 1)) if dl_index is not None else []
        )
        record["R_star"] = list(ctx.route_sets.get(i, []))
        excluded = ctx.excluded.get(i) or []
        if excluded:
            record["excluded_routes"] = excluded
        record["statutory_filing_fee_hkd"] = _num(task.get("statutory_filing_fee_hkd"))
        tasks.append(record)

    weeks: List[Dict[str, Any]] = []
    for wid in ctx.week_ids:
        dates = sorted(day for day, w in ctx.week_of_day.items() if w == wid)
        weeks.append(
            {
                "week_id": wid,
                "dates": [d.isoformat() for d in dates],
                "day_indices": [index[d] for d in dates],
            }
        )

    return {
        "N": len(days),
        "day_index": [{"index": index[d], "date": d.isoformat()} for d in days],
        # RF-4A-030: `weeks` is a COPY of the document's own `calendar.week_partition`, resolved to day
        # indices. It is never computed from dates: no ISO week, no Monday start, no 7-day window. When no
        # partition was declared this list is empty and `week_partition_status` says so, so a downstream
        # reader cannot mistake "no weeks" for "weeks exist but nobody looked".
        "weeks": weeks,
        "week_partition_status": ("declared" if weeks else "absent"),
        "planning_window": {
            "start_date": ctx.window_start.isoformat(),
            "end_date": ctx.window_end.isoformat(),
        },
        "calendar": {
            "working_weekdays": list(ctx.working_weekdays),
            "non_working_dates": sorted(d.isoformat() for d in ctx.non_working),
        },
        "budget_hkd": ctx.budget,
        "employees": employees,
        "tasks": tasks,
        "note": (
            "Derived view only.  It is an input to the model, not a schedule: no "
            "assignment, no cost and no solver status is produced by the validator."
        ),
    }
