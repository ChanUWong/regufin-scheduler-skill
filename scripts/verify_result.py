#!/usr/bin/env python3
"""Independently re-check a result document against the specification it claims to satisfy.

This is a new script written for the skill (not vendored). It calls the vendored
`regufin.verify.check`, the checker that shares no code with the optimizer: it re-derives task
dates, employee load, overtime attribution and the incremental cost from the specification, and
compares them with what the producer reported.

Three-state summary (mutually exclusive; UNCHECKED is never reported as PASS):

    FAIL       a check failed, the record is malformed, or the input is unusable
    UNCHECKED  nothing was refuted, but at least one check could not run (e.g. no schedule to
               check), so no PASS is claimed
    PASS       every check ran and none failed

The checker's own verdict word is printed unchanged next to it, so the summary never hides it.

Usage:
    python3 scripts/verify_result.py examples/case-01/spec.json result.json
    python3 scripts/verify_result.py <spec.json> <result.json> --json

Exit codes:
    0 PASS, 1 FAIL, 4 UNCHECKED, 2 the inputs could not be read
"""

from __future__ import annotations

import argparse
import json
import os
import sys

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

from regufin.verify import check  # noqa: E402

FAIL_VERDICTS = ("FAIL", "INVALID_INPUT", "RECORD_MALFORMED")
PASS_VERDICTS = ("PASS", "INCUMBENT_VERIFIED", "INFEASIBILITY_CORROBORATED")


def summarise_status(verdict):
    if verdict.get("failures") or verdict.get("verdict") in FAIL_VERDICTS:
        return "FAIL"
    if verdict.get("checks_unchecked"):
        return "UNCHECKED"
    if verdict.get("verdict") in PASS_VERDICTS:
        return "PASS"
    return "UNCHECKED"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Independently verify a ReguFin result document.")
    parser.add_argument("spec", help="the specification the result claims to satisfy")
    parser.add_argument("result", help="the result document produced by scripts/solve.py")
    parser.add_argument("--json", action="store_true", help="print the full checker verdict as JSON")
    args = parser.parse_args(argv)

    loaded = {}
    for name in ("spec", "result"):
        try:
            with open(getattr(args, name), "r", encoding="utf-8") as handle:
                loaded[name] = json.load(handle)
        except (OSError, ValueError) as exc:
            print("FAIL: cannot read %s: %s: %s" % (getattr(args, name), type(exc).__name__, exc))
            return 2

    verdict = check(loaded["spec"], loaded["result"])
    status = summarise_status(verdict)

    if args.json:
        print(json.dumps({"status": status, "checker_verdict": verdict}, indent=2))
    else:
        print("VERIFICATION: %s" % status)
        print("  checker verdict  : %s" % verdict.get("verdict"))
        print("  claims           : %s" % verdict.get("permitted_claim"))
        print("  checks run       : %s" % ", ".join(verdict.get("checks_run") or []) or "(none)")
        unchecked = verdict.get("checks_unchecked") or []
        print("  checks unchecked : %s" % (", ".join(item.get("check") for item in unchecked) or "(none)"))
        for item in unchecked:
            print("      - %s: %s" % (item.get("check"), item.get("reason")))
        failures = verdict.get("failures") or []
        print("  failures         : %s" % (len(failures) or "none"))
        for failure in failures:
            print("      - [%s] %s" % (failure.get("constraint") or failure.get("check"),
                                       failure.get("detail") or failure.get("message") or ""))
        for note in verdict.get("notes") or []:
            print("  note             : %s" % note)
        if status != "PASS" and not failures and unchecked:
            print("  reading          : nothing failed, but %d check(s) did not run, so no PASS is claimed"
                  % len(unchecked))

    return {"PASS": 0, "FAIL": 1, "UNCHECKED": 4}[status]


if __name__ == "__main__":
    sys.exit(main())
