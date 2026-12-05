"""Command-line runner.

    PYTHONPATH=src /usr/bin/python3 -m regufin.validate data/cases/rc-1.json
    PYTHONPATH=src /usr/bin/python3 -m regufin.validate data/cases/rc-1.json --json
    PYTHONPATH=src /usr/bin/python3 -m regufin.validate --rules

Exit status: 0 accepted, 1 rejected, 2 the file could not be read or parsed.
Stdlib only; no network; no clock.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List

from . import RULES_IMPLEMENTED, RULES_NOT_IMPLEMENTED, validate_document


def _human(result: Any, source: str) -> str:
    lines: List[str] = []
    verdict = "ACCEPTED" if result.accepted else "REJECTED"
    lines.append("source      : %s" % source)
    lines.append("verdict     : %s (%s)" % (verdict, result.classification))
    lines.append("stages run  : %s" % (result.stages_run or []))
    lines.append("violations  : %d" % len(result.violations))
    lines.append("warnings    : %d" % len(result.warnings))
    if result.violations:
        lines.append("")
        for v in result.violations:
            also = (" also: " + ", ".join(v.also)) if v.also else ""
            lines.append("  [%s]%s %s" % (v.rule_id, also, v.path))
            lines.append("      %s" % v.reason)
    if result.warnings:
        lines.append("")
        lines.append("warnings:")
        for w in result.warnings:
            rid = (" [%s]" % w["rule_id"]) if w.get("rule_id") else ""
            lines.append("  %s%s %s" % (rid, w.get("path", ""), w.get("reason", "")))
    if result.derived is not None:
        derived = result.derived
        lines.append("")
        lines.append("derived (stage 4):")
        lines.append("  N (working days) : %s" % derived["N"])
        lines.append("  day index        : %s" % ", ".join(
            "%d=%s" % (d["index"], d["date"]) for d in derived["day_index"]))
        for task in derived["tasks"]:
            lines.append(
                "  task %-6s rel=%s dl=%s basis=%s R*=%-12s B1=%s"
                % (
                    task.get("task_id"),
                    task.get("rel"),
                    task.get("dl"),
                    task.get("deadline_basis"),
                    ",".join(task.get("R_star") or []) or "-",
                    task.get("B1_admissible_days"),
                )
            )
    lines.append("")
    lines.append("rule ids raised: %s" % (", ".join(result.rule_ids) or "none"))
    if result.warnings:
        lines.append("warning rule ids: %s" % (", ".join(result.warning_rule_ids) or "(unnamed)"))
    return "\n".join(lines)


def main(argv: List[str] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m regufin.validate",
        description="Validate one ReguFin-Agent scheduling specification (stages 1-4).",
    )
    parser.add_argument("path", nargs="?", help="path to the specification JSON")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    parser.add_argument("--previous-spec-version", default=None,
                        help="the last spec_version the adapter consumed")
    parser.add_argument("--rules", action="store_true",
                        help="print the rule ids implemented and the named gaps")
    args = parser.parse_args(argv)

    if args.rules:
        print("implemented (%d):" % len(RULES_IMPLEMENTED))
        print("  " + ", ".join(RULES_IMPLEMENTED))
        print("")
        print("not implemented (%d):" % len(RULES_NOT_IMPLEMENTED))
        for rid, reason in sorted(RULES_NOT_IMPLEMENTED.items()):
            print("  %s -- %s" % (rid, reason))
        return 0

    if not args.path:
        parser.error("a specification path is required unless --rules is given")

    try:
        with open(args.path, "r", encoding="utf-8") as handle:
            doc: Dict[str, Any] = json.load(handle)
    except (OSError, ValueError) as exc:
        print("cannot read %s: %s" % (args.path, exc), file=sys.stderr)
        return 2

    result = validate_document(
        doc, previous_spec_version=args.previous_spec_version
    )
    if args.json:
        print(json.dumps(result.to_dict(), indent=2, sort_keys=False))
    else:
        print(_human(result, args.path))
    return 0 if result.accepted else 1


if __name__ == "__main__":
    sys.exit(main())
