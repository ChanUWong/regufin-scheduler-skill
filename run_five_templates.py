#!/usr/bin/env python3
"""Run the five templates A-E end to end: template -> specification -> schedule -> independent check.

`templates/<CASE>.template.txt` is compiled into the *same* specification document shape the
JSON path uses, confirmed deterministically, then handed to this repository's own four scripts.
The point of the exercise is that nothing in the chain is special-cased for templates: the
compiler is the only new input path, and the solver, the checker and the summary never learn
where the document came from.

    1. compile      `regufin.template.compile_file` -- refusals name `file:line` and a JSON Pointer
    2. check        `regufin.spec.validate` accepts the compiled document (the compiler's own gate)
    3. check        `regufin.validate.validate_document` refuses a *draft*, and refuses it only for the
                    two confirmation rules: a draft is unconfirmed input by construction (M-BLK-09), so
                    "refused here" is the expected, checked outcome, not a failure
    4. confirm      status -> confirmed_by -> confirmed_at -> content_hash, in that order, and the hash is
                    taken last over the final bytes (`compute_content_hash`, which strips only
                    `content_hash`); then `validate_document` must accept the confirmed document and
                    `verify.inputs.content_hash` must agree with the one just written
    5. solve        `scripts/solve.py` (COPT); exit 0 = a schedule exists, exit 3 = INFEASIBLE_PROVEN
    6. verify       `scripts/verify_result.py` -- PASS / FAIL / UNCHECKED, recorded, never assumed
    7. summarise    `scripts/summarise.py --markdown` -- Z, committed salaries, fixed statutory fees

Expected results, from the canonical documents in `benchmark-five-cases/`:

    A  Z = 400.00 (overtime 400.00)          B  Z = 400.00 (overtime 400.00, all on the 100/h employee)
    C  Z = 500.00 (outsourcing 500.00)       D  no schedule: exit 3 INFEASIBLE_PROVEN, checker UNCHECKED
    E  Z = 980.00 = 100.00 + 600.00 + 50.00 + 230.00

D is a negative control. Its checker run returns non-zero because there is no schedule to check; that
is recorded and is **not** a failed case, and no PASS is ever claimed for it.

Each case writes into `<out>/<CASE>/`: `spec.json` (the compiled draft), `confirmed-spec.json` (after
stamping), `result.json` (solver output), `compare.out` (template vs canonical), the step logs
(`compile.out`, `validate-draft.out`, `confirm.out`, `solve.out`, `verify.out`) and `summary.md`.

Usage:
    python3 run_five_templates.py --repo . --out <fresh directory>
    python3 run_five_templates.py --repo . --out run1 --templates-dir templates
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

CASES = "ABCDE"

#: The confirmation identity each canonical document carries, and the timestamp it was given. Reproduced
#: verbatim so that a template-compiled case can be compared with its canonical document *including* the
#: hash: if the compiled body were one byte different, the recomputed `content_hash` would not match.
#: `test-only:` is the schema's synthetic tag; the validator warns about it and never treats it as a human
#: approval (docs/LIMITATIONS.md §1).
CONFIRMATION = {
    "A": ("test-only:reconstructed-benchmark-A", "2026-11-22T17:50:00+08:00"),
    "B": ("test-only:reconstructed-benchmark-B", "2026-11-22T17:50:00+08:00"),
    "C": ("test-only:reconstructed-benchmark-C", "2026-11-22T17:50:00+08:00"),
    "D": ("test-only:reconstructed-benchmark-D", "2026-11-22T17:50:00+08:00"),
    "E": ("test-only:rf6a-002r-F", "2026-12-08T19:05:00+08:00"),
}

#: The confirmation fields are the *only* keys a template does not produce; everything else must match.
CONFIRMATION_KEYS = ("status", "confirmed_by", "confirmed_at", "content_hash")

#: `(expected Z, {component: expected value})`; `None` means "no schedule, so no cost".
EXPECTED = {
    "A": (Decimal("400"), {"overtime_hkd": "400", "outsourcing_hkd": "0",
                           "surcharge_hkd": "0", "internal_hkd": "0"}),
    "B": (Decimal("400"), {"overtime_hkd": "400", "outsourcing_hkd": "0",
                           "surcharge_hkd": "0", "internal_hkd": "0"}),
    "C": (Decimal("500"), {"overtime_hkd": "0", "outsourcing_hkd": "500",
                           "surcharge_hkd": "0", "internal_hkd": "0"}),
    "D": (None, None),
    "E": (Decimal("980"), {"overtime_hkd": "100", "outsourcing_hkd": "600",
                           "surcharge_hkd": "50", "internal_hkd": "230"}),
}

#: A draft is refused by `validate_document` for exactly these reasons -- and for no other reason.
DRAFT_RULES = {"BLK-01", "M-BLK-09"}

COST_KEYS = {"overtime_hkd": "overtime_total_hkd", "outsourcing_hkd": "outsourcing_total_hkd",
             "surcharge_hkd": "surcharge_total_hkd", "internal_hkd": "internal_processing_total_hkd"}

#: Differences a compiled case is allowed to carry against its canonical document: E's template states one
#: source block per quotation and cites it from five pointers, so the canonical per-pointer locator suffixes
#: are not reproduced. The allowance is decided by **path**, not by any text inside the difference: a value
#: is never waved through because its own message happens to contain a certain substring. Only the single
#: key `<_sources pointer>/locator` may differ, and only under E; anything else -- a missing key, a number, a
#: date, an array length -- fails the case. Reported with its real count and every pointer, never silently.
ALLOWED_DIFFERENCES = {"E": "/(root)/_sources/"}
ALLOWED_DIFF_LEAF = "/locator"


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def command(repo, log, *args):
    """Keep the complete output and the real return code of every script invocation."""
    cmd = [sys.executable, *map(str, args)]
    print("  $", " ".join(cmd[len(cmd) - len(args):]))
    started = time.monotonic()
    completed = subprocess.run(cmd, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log.write_text(completed.stdout, encoding="utf-8")
    print("    exit %d (%.2fs)" % (completed.returncode, time.monotonic() - started))
    return completed.returncode, completed.stdout


def pointer_diff(compiled, canonical, skip=CONFIRMATION_KEYS, path="/(root)"):
    """Every place the compiled document and its canonical document disagree.

    Each difference is `(pointer, message)` -- a tuple, so that the path a decision is made on can never be
    confused with the text of the values it compares, even when a value contains a colon.
    """
    found = []
    if isinstance(compiled, dict) and isinstance(canonical, dict):
        for key in sorted(set(compiled) | set(canonical)):
            if path == "/(root)" and key in skip:
                continue
            child = path + "/" + key
            if key not in compiled:
                found.append((child, "absent from the template output"))
            elif key not in canonical:
                found.append((child, "not in the canonical document"))
            else:
                found.extend(pointer_diff(compiled[key], canonical[key], skip, child))
    elif isinstance(compiled, list) and isinstance(canonical, list):
        if len(compiled) != len(canonical):
            found.append((path, "length %d != %d" % (len(compiled), len(canonical))))
        for index, (left, right) in enumerate(zip(compiled, canonical)):
            found.extend(pointer_diff(left, right, skip, path + "/" + str(index)))
    elif compiled != canonical:
        found.append((path, "%r != %r" % (compiled, canonical)))
    return found


def permitted_difference(pointer, case):
    """Is this one pointer one the case may differ from its canonical document on?"""
    prefix = ALLOWED_DIFFERENCES.get(case)
    if not prefix:
        return False
    # Path-only test: `<_sources>/.../locator` is a citation's free text. `.../locator_hkd`,
    # `.../locators`, `.../surcharge_hkd` and every other key are not.
    return pointer.startswith(prefix) and pointer.endswith(ALLOWED_DIFF_LEAF)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="the public Skill repository root")
    parser.add_argument("--templates-dir", type=Path, default=Path("templates"),
                        help="directory holding <CASE>.template.txt (default: templates)")
    parser.add_argument("--cases-dir", type=Path, default=Path("benchmark-five-cases"),
                        help="directory holding <CASE>/spec.json, the canonical comparison oracle")
    parser.add_argument("--out", type=Path, required=True, help="a fresh output directory")
    args = parser.parse_args(argv)

    repo = args.repo.resolve()
    out = args.out.resolve()
    if not (repo / "scripts" / "solve.py").is_file():
        parser.error("--repo must point to the public regufin-scheduler-skill checkout")
    templates = (args.templates_dir if args.templates_dir.is_absolute() else repo / args.templates_dir)
    canonical_dir = (args.cases_dir if args.cases_dir.is_absolute() else repo / args.cases_dir)
    missing = [str(templates / (c + ".template.txt")) for c in CASES
               if not (templates / (c + ".template.txt")).is_file()]
    if missing:
        parser.error("Missing templates: " + ", ".join(missing))
    if out.exists():
        parser.error("output directory already exists; choose a fresh --out")

    sys.path.insert(0, str(repo))
    from regufin.spec import validate as spec_validate
    from regufin.template import TemplateRefusal, compile_file
    from regufin.validate import validate_document
    from regufin.validate.checks import compute_content_hash
    from regufin.verify.inputs import content_hash as recompute_content_hash

    out.mkdir(parents=True)
    rows = []
    failed = False

    for case in CASES:
        folder = out / case
        folder.mkdir()
        expected_z, expected_parts = EXPECTED[case]
        row = {"case": case, "compiled": "NO", "draft_rules": "", "confirmed": "NO",
               "solver_rc": "", "status": "", "z": "", "verify_rc": "", "verify": "",
               "diffs": "", "diffs_allowed": "", "hash_matches_canonical": "", "result": "FAIL"}
        print("\n========== CASE", case, "==========")

        # 1. compile ---------------------------------------------------------------------------------
        template = templates / (case + ".template.txt")
        try:
            document = compile_file(template)
        except TemplateRefusal as refusal:
            # A refusal on a shipped template is a defect in the template, not a run-time condition.
            first = refusal.items[0] if refusal.items else {}
            report = "REFUSED rc=2 %s at %s:%s (pointer %s)\n" % (
                refusal.kind, template.name, first.get("line"), first.get("pointer"))
            (folder / "compile.out").write_text(report, encoding="utf-8")
            print(" ", report.strip())
            rows.append(row)
            failed = True
            continue
        write_json(folder / "spec.json", document)
        row["compiled"] = "YES"
        (folder / "compile.out").write_text(
            "ACCEPTED (compiled)\n  template     : %s\n  status       : %s\n  employees    : %d\n"
            "  tasks        : %d\n  _sources     : %d pointers\n"
            % (template.name, document["status"], len(document["employees"]), len(document["tasks"]),
               len(document["_sources"])), encoding="utf-8")
        print("  compiled: %d employees, %d tasks, _sources=%d, status=%s"
              % (len(document["employees"]), len(document["tasks"]), len(document["_sources"]),
                 document["status"]))
        if "status" in document and document["status"] != "draft":
            failed = True
        if any(key in document for key in ("confirmed_by", "confirmed_at", "content_hash")):
            print("  REFUSED: a template must not emit confirmation fields")
            failed = True

        # 2. the compiler's own gate: the specification validator accepts the compiled body ------------
        spec_result = spec_validate(document)
        (folder / "validate-draft.out").write_text(
            "regufin.spec.validate (compiled draft): %s\n"
            % ("ACCEPTED" if spec_result.accepted else "REFUSED"), encoding="utf-8")
        print("  regufin.spec.validate(draft): %s" % ("ACCEPTED" if spec_result.accepted else "REFUSED"))
        if not spec_result.accepted:
            failed = True

        # 3. the adapter's validator refuses a draft, and only for the confirmation rules -------------
        draft_verdict = validate_document(document)
        draft_rules = sorted(draft_verdict.rule_ids)
        row["draft_rules"] = ",".join(draft_rules) or "(none)"
        lines = ["regufin.validate.validate_document (compiled draft)",
                 "  accepted     : %s" % draft_verdict.accepted,
                 "  rule ids     : %s" % (", ".join(draft_rules) or "(none)")]
        for violation in draft_verdict.violations:
            lines.append("    - [%s] %s: %s" % (violation.rule_id, violation.path, violation.reason))
        lines.append("  reading      : a draft is unconfirmed input by construction, so refusal here is the")
        lines.append("                 expected outcome; %s" % (
            "no rule other than confirmation fired" if set(draft_rules) <= DRAFT_RULES
            else "MORE THAN CONFIRMATION FIRED -- the compiled body is at fault"))
        (folder / "validate-draft.out").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("  validate_document(draft): accepted=%s rules=%s"
              % (draft_verdict.accepted, ",".join(draft_rules) or "(none)"))
        if draft_verdict.accepted or not set(draft_rules) <= DRAFT_RULES:
            failed = True

        # 4. deterministic confirmation: status -> confirmed_by -> confirmed_at -> content_hash --------
        confirmed_by, confirmed_at = CONFIRMATION[case]
        stamped = json.loads(json.dumps(document))
        stamped["status"] = "confirmed"
        stamped["confirmed_by"] = confirmed_by
        stamped["confirmed_at"] = confirmed_at
        stamped["content_hash"] = compute_content_hash(stamped)
        confirmed = validate_document(stamped)
        agreed = recompute_content_hash(stamped) == stamped["content_hash"]
        no_confirmed_at_key = "confirmed_at" in stamped  # written before the hash, never after
        lines = ["deterministic confirmation (order: status, confirmed_by, confirmed_at, content_hash)",
                 "  confirmed_by : %s" % stamped["confirmed_by"],
                 "  confirmed_at : %s" % stamped["confirmed_at"],
                 "  content_hash : %s" % stamped["content_hash"],
                 "  validate_document(confirmed).accepted : %s" % confirmed.accepted,
                 "  rule ids     : %s" % (", ".join(sorted(confirmed.rule_ids)) or "(none)"),
                 "  warnings     : %s" % (", ".join(sorted(confirmed.warning_rule_ids)) or "(none)"),
                 "  verify.inputs.content_hash agrees with the stored hash : %s" % agreed,
                 "  confirmed_at present before the hash was taken : %s" % no_confirmed_at_key]
        (folder / "confirm.out").write_text("\n".join(lines) + "\n", encoding="utf-8")
        write_json(folder / "confirmed-spec.json", stamped)
        row["confirmed"] = "YES" if confirmed.accepted else "NO"
        print("  confirmed: accepted=%s hash=%s… (recompute agrees: %s)"
              % (confirmed.accepted, stamped["content_hash"][:12], agreed))
        if not confirmed.accepted or not agreed:
            failed = True

        # 5-7. the three scripts ---------------------------------------------------------------------
        spec_path = folder / "confirmed-spec.json"
        result_path = folder / "result.json"
        solve_rc, _ = command(repo, folder / "solve.out", "scripts/solve.py", spec_path,
                              "--threads", "1", "--time-limit", "60", "--out", result_path)
        row["solver_rc"] = solve_rc
        if not result_path.is_file():
            print("  no result document was written")
            rows.append(row)
            failed = True
            continue
        payload = json.loads(result_path.read_text())
        row["status"] = payload.get("status", "UNKNOWN")
        cost = payload.get("cost_report", {}).get("incremental_scheduling_cost", {})
        parts = {key: (None if cost.get(source) is None else Decimal(str(cost[source])))
                 for key, source in COST_KEYS.items()}

        verify_rc, verify_out = command(repo, folder / "verify.out",
                                        "scripts/verify_result.py", spec_path, result_path)
        row["verify_rc"] = verify_rc
        row["verify"] = next((line.split(":", 1)[1].strip() for line in verify_out.splitlines()
                              if line.startswith("VERIFICATION:")), "?")
        if verify_rc == 0:
            command(repo, folder / "summarise.out", "scripts/summarise.py", result_path, "--markdown")
            (folder / "summary.md").write_text((folder / "summarise.out").read_text(), encoding="utf-8")
        else:
            # Recorded, never skipped silently: for D there is no schedule, so UNCHECKED is correct.
            (folder / "summary.md").write_text(
                "no cost summary: the checker reported %s (rc %d), so there is nothing to summarise\n"
                % (row["verify"], verify_rc), encoding="utf-8")

        # 8. compare against the canonical document --------------------------------------------------
        canonical = json.loads((canonical_dir / case / "spec.json").read_text())
        differences = pointer_diff(stamped, canonical)
        canonical_hash = canonical.get("content_hash")
        row["diffs"] = len(differences)
        row["hash_matches_canonical"] = "YES" if stamped["content_hash"] == canonical_hash else "NO"
        refused = [pointer for pointer, _ in differences if not permitted_difference(pointer, case)]
        ok_diffs = not refused
        row["diffs_allowed"] = "YES" if ok_diffs else "NO"
        verdict_lines = []
        if not differences:
            verdict_lines.append("  %s: 0 difference(s) -- the compiled document reproduces the canonical "
                                 "document field for field" % case)
        elif ok_diffs:
            verdict_lines.append("  %s: %d difference(s) accepted, all of them locator free text"
                                 % (case, len(differences)))
            verdict_lines.extend("    %s  (%s)" % (pointer, message) for pointer, message in differences)
        else:
            verdict_lines.append("  %s: %d difference(s), %d of them NOT accepted:"
                                 % (case, len(differences), len(refused)))
            verdict_lines.extend("    %s  (%s)" % (pointer, message) for pointer, message in differences)
        (folder / "compare.out").write_text(
            "template-compiled document vs %s\n" % (canonical_dir / case / "spec.json")
            + "  fields excluded from this comparison: %s (they are the confirmation step's output)\n"
            % ", ".join(CONFIRMATION_KEYS)
            + "  differences: %d\n" % len(differences)
            + "".join("    %s  (%s)\n" % (pointer, message) for pointer, message in differences)
            + "  allowed to differ: pointers under %s ending in %r, for case(s) %s\n"
            % ("/(root)/_sources/", ALLOWED_DIFF_LEAF, ", ".join(sorted(ALLOWED_DIFFERENCES)) or "(none)")
            + "  content_hash of the stamped document  : %s\n" % stamped["content_hash"]
            + "  content_hash of the canonical document: %s\n" % canonical_hash
            + "\n".join(verdict_lines) + "\n",
            encoding="utf-8")
        print("\n".join(verdict_lines))
        print("  compare: %d difference(s); content_hash matches canonical: %s"
              % (len(differences), row["hash_matches_canonical"]))

        # expected outcome ---------------------------------------------------------------------------
        if case == "D":
            # No schedule: exit 3 with INFEASIBLE_PROVEN is the correct answer, and the checker's
            # non-zero exit is recorded. Nothing here asks an unsolvable case for a PASS.
            ok = (solve_rc == 3 and row["status"] == "INFEASIBLE_PROVEN"
                  and payload.get("objective_value") is None and ok_diffs)
        else:
            row["z"] = "" if parts["overtime_hkd"] is None else str(
                (parts["overtime_hkd"] + parts["outsourcing_hkd"] + parts["surcharge_hkd"]
                 + parts["internal_hkd"]).quantize(Decimal("0.01")))
            components_ok = all(parts[key] == Decimal(value) for key, value in expected_parts.items())
            z = payload.get("objective_value")
            ok = (solve_rc == 0 and row["status"] == "OPTIMAL_PROVEN" and verify_rc == 0
                  and z is not None and Decimal(str(z)) == expected_z and components_ok and ok_diffs)
            if z is not None and Decimal(str(z)) != expected_z:
                print("  expected Z %s, solver reported %s" % (expected_z, z))
            if not components_ok:
                print("  cost components %s != expected %s" % (parts, expected_parts))
        row["result"] = "PASS" if ok else "FAIL"
        failed |= not ok
        rows.append(row)

    # summary ---------------------------------------------------------------------------------------
    header = ("case", "compiled", "draft_rules", "confirmed", "solve_rc", "status", "Z", "verify_rc",
              "verify", "diffs", "hash==canonical", "result")
    widths = [4, 8, 22, 9, 8, 18, 7, 9, 9, 5, 15, 6]
    table = ["  ".join(value.ljust(width) for value, width in zip(header, widths))]
    for row in rows:
        values = (row["case"], row["compiled"], row["draft_rules"], row["confirmed"],
                  str(row["solver_rc"]), row["status"], row["z"], str(row["verify_rc"]), row["verify"],
                  str(row["diffs"]), row["hash_matches_canonical"], row["result"])
        table.append("  ".join(value.ljust(width) for value, width in zip(values, widths)))
    report = "\n".join(table)
    print("\n" + report)
    print("\nExpected: A 400.00, B 400.00, C 500.00, D INFEASIBLE_PROVEN (exit 3, checker UNCHECKED), "
          "E 980.00 = 100.00 + 600.00 + 50.00 + 230.00")
    print("Artefacts:", out)
    if failed:
        print("OVERALL: FAIL")
        return 1
    print("OVERALL: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
