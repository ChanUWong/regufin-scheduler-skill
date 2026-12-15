#!/usr/bin/env python3
"""Print the cost summary of a result document as three separate lines.

This is a new script written for the skill (not vendored). The separation is the point:

    Z  = incremental overtime cost + approved outsourcing cost   <- what scheduling can change
    committed salaries                                          <- unchanged, NOT part of Z
    fixed statutory filing fees                                  <- unchanged, NOT part of Z

Nothing here is ever presented as a saving. A fee that the specification did not supply is
printed as UNCHECKED, never as 0 (0 would silently claim "no fee applies"). All money is carried
as Decimal and printed as a string, so no binary float rounding enters the report.

Usage:
    python3 scripts/summarise.py result.json
    python3 scripts/summarise.py result.json --markdown > summary.md
    python3 scripts/summarise.py result.json --json

Exit codes:
    0 the document carried an incremental cost block
    2 the file could not be read, or it carries no cost_report (e.g. an infeasible run)
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation

UNCHECKED = "UNCHECKED"


def money(value, digits="0.01"):
    """Decimal in, string out. None is not zero: it is a value that was never supplied."""
    if value is None:
        return None
    try:
        return str(Decimal(str(value)).quantize(Decimal(digits)))
    except (InvalidOperation, ValueError):
        return None


def collect(payload):
    report = payload.get("cost_report") or {}
    incremental = report.get("incremental_scheduling_cost") or {}
    salary = report.get("committed_salary") or {}
    fees = report.get("fixed_statutory_filing_fees") or {}
    coverage = fees.get("coverage") or {}
    rows = {
        "objective_total": money(incremental.get("objective_total_hkd")),
        "overtime_total": money(incremental.get("overtime_total_hkd")),
        "outsourcing_total": money(incremental.get("outsourcing_total_hkd")),
        # Optional extension terms: shown only when the record states them, so a two-term run prints
        # exactly the line it always printed.
        "surcharge_total": money(incremental.get("surcharge_total_hkd")),
        "internal_total": money(incremental.get("internal_processing_total_hkd")),
        "committed_salary": money(salary.get("amount_hkd")),
        "salary_supplied_by": salary.get("employee_count_with_supplied_salary"),
        "statutory_fees": money(fees.get("amount_hkd")),
        # FT-17 item D: the partial-information fields. `statutory_fees` above is the COMPLETE total and is
        # None whenever any task's fee is missing; the subtotal is reported separately and never promoted to
        # a total, so a partial figure can never be read as the whole bill.
        "fees_subtotal": money(fees.get("supplied_subtotal_hkd")),
        "fees_complete_state": fees.get("complete_total_state") or UNCHECKED,
        "fees_supplied_tasks": fees.get("tasks_with_supplied_fee"),
        "fees_unsupplied_tasks": fees.get("tasks_with_unsupplied_fee"),
        "fees_unsupplied_ids": fees.get("tasks_with_unsupplied_fee_ids") or [],
        "fees_coverage": coverage.get("text"),
        "budget": money(report.get("budget_hkd")),
        "residual": money(report.get("residual_budget_hkd")),
        "status": (payload.get("status") or UNCHECKED),
    }
    if rows["objective_total"] is None:
        rows["objective_total"] = UNCHECKED
    return rows


def fees_detail(rows):
    """The one line that makes a partial statutory total impossible to mistake for a complete one."""
    if rows["fees_complete_state"] == "SUPPLIED":
        return "%s  (unchanged; not in Z; not a saving)" % rows["statutory_fees"]
    missing = rows["fees_unsupplied_ids"] or []
    detail = "  (complete total %s: %s, subtotal %s%s; not totalled as 0)" % (
        UNCHECKED,
        rows["fees_coverage"] or UNCHECKED,
        rows["fees_subtotal"] if rows["fees_subtotal"] is not None else UNCHECKED,
        "; missing fee for %s" % ", ".join(str(task) for task in missing) if missing
        else "; missing fee for %s task(s)" % rows["fees_unsupplied_tasks"],
    )
    return "%s%s" % (UNCHECKED, detail)


def extra_terms(rows):
    """The extension terms a record actually prices, as `" + surcharge 50.00"` fragments.

    Empty when both terms are 0.00 or unstated, so a specification that names neither leaf prints exactly
    the two-term line such a document always printed (the demonstrated `case-A` output stays
    byte-identical).
    """
    fragments = []
    for label, key in (("surcharge", "surcharge_total"), ("internal", "internal_total")):
        if rows.get(key) not in (None, "0.00"):
            fragments.append(" + %s %s" % (label, rows[key]))
    return "".join(fragments)


def as_text(rows):
    lines = []
    lines.append("Z (incremental scheduling cost) : %s HKD  = overtime %s + outsourcing %s%s"
                 % (rows["objective_total"], rows["overtime_total"] or UNCHECKED,
                    rows["outsourcing_total"] or UNCHECKED, extra_terms(rows)))
    lines.append("  committed salaries            : %s  (unchanged; not in Z; not a saving; supplied for %s employee(s))"
                 % (rows["committed_salary"] or UNCHECKED, rows["salary_supplied_by"]))
    if rows["statutory_fees"] is None:
        lines.append("  fixed statutory filing fees   : %s" % fees_detail(rows))
    else:
        lines.append("  fixed statutory filing fees   : %s  (unchanged; not in Z; not a saving)"
                     % rows["statutory_fees"])
    lines.append("  budget / residual             : %s / %s"
                 % (rows["budget"] or UNCHECKED, rows["residual"] or UNCHECKED))
    lines.append("  solver outcome                : %s" % rows["status"])
    return "\n".join(lines)


def as_markdown(rows):
    return "\n".join([
        "| line | amount (HKD) | in Z? |",
        "|---|---|---|",
        "| Z = incremental overtime + approved outsourcing | %s | this is Z |"
        % rows["objective_total"],
        "|   overtime | %s | yes |" % (rows["overtime_total"] or UNCHECKED),
        "|   outsourcing | %s | yes |" % (rows["outsourcing_total"] or UNCHECKED),
        "|   surcharge (optional leaf) | %s | yes |" % (rows["surcharge_total"] or "not stated"),
        "|   internal processing (optional leaf) | %s | yes |" % (rows["internal_total"] or "not stated"),
        "| committed salaries (unchanged) | %s | **no** |"
        % (rows["committed_salary"] or UNCHECKED),
        "| fixed statutory filing fees (complete total) | %s | **no** |"
        % (rows["statutory_fees"] or UNCHECKED),
        "|   supplied subtotal / coverage | %s / %s | **no** |"
        % (rows["fees_subtotal"] if rows["fees_subtotal"] is not None else "not stated",
           rows["fees_coverage"] or "not stated"),
        "|   tasks with no fee supplied | %s | n/a |"
        % (", ".join(str(task) for task in rows["fees_unsupplied_ids"]) or "none"),
        "| budget | %s | n/a |" % (rows["budget"] or UNCHECKED),
        "| residual budget | %s | n/a |" % (rows["residual"] or UNCHECKED),
        "",
        "Solver outcome: `%s`." % rows["status"],
        "",
        "No figure above is a saving created by scheduling. Committed salaries and fixed statutory",
        "filing fees are shown for completeness only; they never enter Z.",
    ])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Three-line cost summary of a ReguFin result document.")
    parser.add_argument("result", help="the result JSON produced by scripts/solve.py")
    parser.add_argument("--markdown", action="store_true", help="emit a markdown table instead of text")
    parser.add_argument("--json", action="store_true", help="emit the collected figures as JSON")
    args = parser.parse_args(argv)

    try:
        with open(args.result, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError) as exc:
        print("FAIL: cannot read %s: %s: %s" % (args.result, type(exc).__name__, exc))
        return 2

    if not isinstance(payload.get("cost_report"), dict):
        print("NO COST REPORT: this document carries none (outcome %s). A run without an incumbent "
              "has no incremental cost to report, and 0 would be a claim it did not make."
              % (payload.get("status") or "UNKNOWN"))
        return 2

    rows = collect(payload)
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print(as_markdown(rows) if args.markdown else as_text(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
