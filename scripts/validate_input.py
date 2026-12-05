#!/usr/bin/env python3
"""Validate a scheduling specification. No solver, no COPT, no network.

This is a new script written for the skill (not vendored). It calls the vendored
`regufin.validate.validate_document`, which is the same entry point the solver's adapter uses,
so "it validated here" and "the adapter accepts it" cannot drift apart.

Usage:
    python3 scripts/validate_input.py examples/case-01/spec.json
    python3 scripts/validate_input.py <spec.json> --json

Exit codes:
    0  accepted (warnings, if any, are printed and listed separately)
    1  refused: every blocking finding is printed with its rule id, JSON path and reason
    2  the file could not be read or is not JSON
"""

from __future__ import annotations

import argparse
import json
import os
import sys

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

from regufin.validate import validate_document  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate a ReguFin scheduling specification.")
    parser.add_argument("spec", help="path to a scheduling specification JSON document")
    parser.add_argument("--json", action="store_true", help="print the full structured result as JSON")
    args = parser.parse_args(argv)

    try:
        with open(args.spec, "r", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError) as exc:
        print("FAIL: cannot read %s: %s: %s" % (args.spec, type(exc).__name__, exc))
        return 2

    result = validate_document(document)
    payload = result.to_dict()

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        if not result.accepted:
            print("REFUSED - this document is not a usable specification (verdict %s)" % result.classification)
            print("  spec          : %s" % args.spec)
            print("  stages run    : %s" % payload.get("stages_run"))
            for violation in payload.get("violations") or []:
                print("  - [%s] %s" % (violation["rule_id"], violation["path"]))
                print("      %s" % violation["reason"])
                if violation.get("also"):
                    print("      also: %s" % ", ".join(violation["also"]))
        else:
            derived = payload.get("derived") or {}
            print("ACCEPTED")
            print("  spec          : %s" % args.spec)
            print("  classification: %s" % payload["classification"])
            print("  stages run    : %s" % payload.get("stages_run"))
            print("  horizon days  : %s" % derived.get("N"))
            print("  objects       : %s task(s), %s employee(s)"
                  % (len(document.get("tasks") or []), len(document.get("employees") or [])))
            print("  budget        : %s %s"
                  % (document.get("budget", {}).get("approved_amount_hkd"), document.get("currency")))
        if payload.get("warnings"):
            print("WARNINGS (non-blocking, kept separate from refusals)")
            for warning in payload["warnings"]:
                print("  - [%s] %s: %s"
                      % (warning.get("rule_id"), warning.get("path"), warning.get("reason")))

    return 0 if result.accepted else 1


if __name__ == "__main__":
    sys.exit(main())
