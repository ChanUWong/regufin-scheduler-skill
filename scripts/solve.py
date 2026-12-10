#!/usr/bin/env python3
"""Adapt a validated scheduling specification to a MILP, solve it with COPT, print the result.

This is a new script written for the skill (not vendored). It calls the vendored chain
`regufin.model.adaptation -> optimizer -> result` directly. The upstream project also ships
`python -m regufin.model`, which the skill deliberately does NOT vendor because it wires a human
confirmation gate; this skill has no gate at all (see docs/LIMITATIONS.md).

Usage:
    python3 scripts/solve.py examples/case-01/spec.json --out result.json
    python3 scripts/solve.py <spec.json> --json --time-limit 60 --threads 1

Exit codes (same vocabulary as the upstream CLI, minus the confirmation gate's 6):
    0  a schedule exists (OPTIMAL_PROVEN or FEASIBLE_NOT_PROVEN)
    2  the adapter refused the document; no model was built
    3  INFEASIBLE_PROVEN
    4  TIME_LIMIT_NO_SOLUTION (unresolved, not infeasible)
    5  NO_INCUMBENT_OTHER (unresolved, named technical cause)
    1  the run itself failed
    9  coptpy is not installed / no COPT licence (see docs/COPT_SETUP.md)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

try:
    from regufin.model import OUTCOME_CODES, AdapterRefusal, adapt, solve  # noqa: E402
except ImportError as exc:  # coptpy missing is the common case, and it needs a pointer, not a traceback
    print("FAIL: the solver is unavailable: %s: %s" % (type(exc).__name__, exc))
    print("      COPT (coptpy) is proprietary and is not distributed with this skill.")
    print("      See docs/COPT_SETUP.md for installation and licence setup.")
    sys.exit(9)

EXIT_BY_OUTCOME = {
    "OPTIMAL_PROVEN": 0,
    "FEASIBLE_NOT_PROVEN": 0,
    "INFEASIBLE_PROVEN": 3,
    "TIME_LIMIT_NO_SOLUTION": 4,
    "NO_INCUMBENT_OTHER": 5,
}


def _money(value):
    """Presentation only: two decimals. Never used for a comparison."""
    if value is None:
        return "n/a"
    try:
        return "%.2f" % float(value)
    except (TypeError, ValueError):
        return str(value)


def render(payload):
    lines = []
    inputs = payload.get("input") or {}
    status = payload
    lines.append("=" * 72)
    lines.append("ReguFin scheduler - COPT run")
    lines.append("=" * 72)
    lines.append("spec_version   : %s" % inputs.get("spec_version"))
    lines.append("horizon days   : %s" % inputs.get("N"))
    lines.append("objects        : %s task(s), %s employee(s)"
                 % (inputs.get("task_count"), inputs.get("employee_count")))
    lines.append("-" * 72)
    lines.append("OUTCOME        : %s" % status.get("status"))
    lines.append("  claim        : %s" % status.get("permitted_claim"))
    lines.append("  objective Z  : %s  (self-reported by the solver)" % _money(status.get("objective_value")))
    lines.append("  best bound   : %s  (self-reported)" % _money(status.get("best_bound")))
    lines.append("  gap          : %s absolute / %s relative"
                 % (status.get("gap_absolute"), status.get("gap_relative")))
    lines.append("  solver       : %s" % status.get("solver_version"))

    for record in payload.get("schedule") or []:
        if record.get("mode") == "in_house":
            lines.append("  %-6s in_house   %-4s day %-3s hours %-6s overtime %-6s cost %8s"
                         % (record.get("task_id"), record.get("employee_id"), record.get("day_index"),
                            record.get("hours"), record.get("overtime_hours_attributed"),
                            _money(record.get("cost_contribution_hkd"))))
        else:
            lines.append("  %-6s outsourced %-8s price %8s"
                         % (record.get("task_id"), record.get("route_id"),
                            _money(record.get("package_price_hkd"))))

    cost = payload.get("cost_report") or {}
    if cost:
        incremental = cost.get("incremental_scheduling_cost") or {}
        lines.append("-" * 72)
        # The extension terms are appended only when the record prices them above 0.00, so a two-term run
        # prints exactly the line it always printed.
        extra = ""
        for label, key in (("surcharge", "surcharge_total_hkd"),
                           ("internal", "internal_processing_total_hkd")):
            stated = _money(incremental.get(key))
            if stated not in (None, "0.00"):
                extra += " + %s %s" % (label, stated)
        lines.append("Z (incremental scheduling cost) : %s = overtime %s + outsourcing %s%s"
                     % (_money(incremental.get("objective_total_hkd")),
                        _money(incremental.get("overtime_total_hkd")),
                        _money(incremental.get("outsourcing_total_hkd")),
                        extra))
    if not payload.get("schedule"):
        lines.append("-" * 72)
        lines.append("NO SCHEDULE EMITTED: nothing is synthesised for a run without an incumbent")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Solve a ReguFin scheduling specification with COPT.")
    parser.add_argument("spec", help="path to a validated scheduling specification JSON document")
    parser.add_argument("--json", action="store_true", help="print the structured result as JSON")
    parser.add_argument("--time-limit", type=float, default=None, help="solver time limit in seconds")
    parser.add_argument("--rel-gap", type=float, default=0.0, help="declared relative gap tolerance")
    parser.add_argument("--threads", type=int, default=None, help="fixed thread count (determinism)")
    parser.add_argument("--no-tie-break", action="store_true", help="skip the tie-break second stage")
    parser.add_argument("--out", default=None, help="write the structured result JSON here")
    args = parser.parse_args(argv)

    try:
        with open(args.spec, "r", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError) as exc:
        print("FAIL: cannot read %s: %s: %s" % (args.spec, type(exc).__name__, exc))
        return 1

    try:
        spec = adapt(document)
    except AdapterRefusal as refusal:
        payload = {"refused": True, "gate": "adapter", "input": refusal.to_dict(), "spec": args.spec}
        if args.out:
            with open(args.out, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
                handle.write("\n")
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print("REFUSED - no model was built")
            print("  reason   : %s" % refusal)
            print("  rule ids : %s" % (", ".join(refusal.rule_ids) or "(none)"))
            for finding in refusal.findings or []:
                print("  - [%s] %s: %s" % (finding.get("rule_id"), finding.get("path"), finding.get("reason")))
        return 2

    started = time.time()
    solved = solve(spec, time_limit=args.time_limit, rel_tolerance=args.rel_gap,
                   threads=args.threads, tie_break=not args.no_tie_break)
    payload = solved.to_dict()
    payload["refused"] = False
    payload["input"] = {
        "spec_version": spec.spec_version,
        "content_hash": spec.content_hash,
        "schema_version": spec.schema_version,
        "confirmed_by": document.get("confirmed_by"),
        "N": spec.N,
        "budget_hkd": spec.budget_hkd,
        "task_count": len(spec.tasks),
        "employee_count": len(spec.employees),
        "adapted_at": spec.adapted_at,
        "validation_warning_count": len(spec.validation_warnings),
        "wall_clock_seconds": round(time.time() - started, 4),
        "threads": args.threads,
        "time_limit_seconds": args.time_limit,
    }

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")

    print(json.dumps(payload, indent=2) if args.json else render(payload))
    outcome = payload["status"]
    assert outcome in OUTCOME_CODES, outcome
    return EXIT_BY_OUTCOME[outcome]


if __name__ == "__main__":
    sys.exit(main())
