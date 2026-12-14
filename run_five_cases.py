#!/usr/bin/env python3
"""Run benchmark cases A-E against this repository's own four scripts.

The five cases live in `benchmark-five-cases/` next to this script. A-D are the
report's synthetic benchmark; E is the archived public case-03.

Case E is the public demonstration example that used to ship as
`examples/case-03/`, which this repository removed in commit c97a22b. Its
specification is kept here byte for byte; it is the only shipped case that makes
the route surcharge and the internal processing rate non-zero
(Z = 980.00 = 100.00 + 600.00 + 50.00 + 230.00). Its SHA-256 is
18da1f85155274003eb69e8d992d25bde5339a334fb26cb27cbddd896a414634.

Differences from the upstream copy of this driver -- and nothing else:

  a. the `--reconstruct` mode is gone. It built synthetic equivalents from
     `examples/case-01/spec.json`, which this repository no longer has, and its
     unused `copy` import went with it;
  b. `--cases-dir DIR` resolves each case as `DIR/<CASE>/spec.json` (this
     repository's layout) and falls back to `DIR/<CASE>.spec.json` (the flat
     upstream layout);
  c. case E's specification is read from the same `--cases-dir` instead of
     `examples/case-03/spec.json`;
  d. `--offline-only` compares against the archived record at `DIR/E/copt.json`
     (the record shipped with this repository) instead of
     `examples/case-03/expected/result.json`;
  e. this header no longer claims the driver is pinned to commit 10b3f2c.

The decision logic is deliberately untouched: EXPECTED, the MATCH conditions, the
exit-code semantics, and the CSV column names and order are exactly as before.

The `input_kind` value written for A-D is therefore still the upstream literal
`reconstructed-synthetic` (and `published-case-03` for E). That label describes the
specifications themselves -- A-D were rebuilt to be equivalents of the report's cases,
they are not its Phase 4 input files -- not the way they were loaded, so removing
`--reconstruct` does not change it.

COPT is required unless --offline-only is selected.
"""
import argparse
import csv
import json
from itertools import product
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

BENCHMARK_CASES = "ABCD"
CASES = BENCHMARK_CASES + "E"
EXPECTED = {"A": (400, 400), "B": (400, 400),
            "C": (500, 650), "D": (None, None)}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def resolve_case_spec(cases_dir, case):
    """This repository's layout first, then the flat upstream layout.

    `benchmark-five-cases/A/spec.json` wins when both exist, so a checkout of
    this repository is never silently read as if it were the upstream tree.
    """
    for candidate in (cases_dir / case / "spec.json", cases_dir / (case + ".spec.json")):
        if candidate.is_file():
            return candidate
    return None


def command(repo, log, *args):
    """Retain complete output and actual return code for every invocation."""
    cmd = [sys.executable, *map(str, args)]
    print("$", " ".join(cmd), flush=True)
    started = time.monotonic()
    completed = subprocess.run(cmd, cwd=repo, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
    log.write_text(completed.stdout, encoding="utf-8")
    print(completed.stdout, end="")
    print("Exit code:", completed.returncode)
    return completed.returncode, round(time.monotonic() - started, 4)


def cost(record):
    if not record or not record.get("schedule"):
        return None
    value = record.get("objective_value")
    return Decimal(str(value)) if value is not None else None


def enumerate_extended(doc):
    """Independent finite enumeration, restricted to this one-day example."""
    day = doc["planning_window"]["start_date"]
    if day != doc["planning_window"]["end_date"] or len(doc["employees"]) != 1:
        raise ValueError("Case E enumeration supports one day and one employee only")
    emp = doc["employees"][0]
    if not emp["authorised"] or day in emp["unavailable_dates"]:
        raise ValueError("Case E expects an authorised, available employee")
    from datetime import date
    if (date.fromisoformat(day).isoweekday() not in doc["calendar"]["working_weekdays"]
            or day in doc["calendar"]["non_working_dates"]):
        raise ValueError("Case E day must be a working day")
    D = lambda v: Decimal(str(v))
    regular = D(emp["regular_hours_per_day"])
    cap = D(emp["overtime_cap_hours"])
    rate = D(emp["overtime_rate_hkd_per_hour"])
    budget = D(doc["budget"]["approved_amount_hkd"])
    tasks = doc["tasks"]
    choices = []
    for t in tasks:
        if (t.get("statutory_deadline_date") or t.get("deadline_buffer_days") is not None
                or emp.get("overtime_cap_hours_per_week") is not None):
            raise ValueError("Case E enumeration does not support statutory or weekly bounds")
        admissible = []
        if (t["task_id"] in emp["eligible_task_ids"]
                and t["ready_date"] <= day <= t["deadline_date"]):
            admissible.append(None)  # internal
        if t["outsourcing"]["permitted"]:
            for r in t["outsourcing"]["routes"]:
                if (r["permitted"] and t["ready_date"] <= r["intake_date"]
                        <= r["promised_completion_date"] <= t["deadline_date"]
                        and r["intake_date"] == day == r["promised_completion_date"]):
                    admissible.append(r)
        choices.append(admissible)
    rows = []
    for assignment in product(*choices):
        load = sum((D(t["duration_hours"]) for t, r in zip(tasks, assignment)
                    if r is None), Decimal(0))
        overtime = max(Decimal(0), load - regular)
        ot = overtime * rate
        outsource = surcharge = internal = Decimal(0)
        for t, r in zip(tasks, assignment):
            if r is None:
                internal += D(t["duration_hours"]) * D(t.get("internal_cost_per_hour_hkd", 0))
            else:
                outsource += D(t["outsourcing"].get("price_override_hkd", r["package_price_hkd"]))
                surcharge += D(r.get("surcharge_hkd", 0))
        total = ot + outsource + surcharge + internal
        rows.append({"assignment": {t["task_id"]: "internal" if r is None else r["route_id"]
                                    for t, r in zip(tasks, assignment)},
                     "load_hours": str(load), "overtime_hkd": str(ot),
                     "outsourcing_hkd": str(outsource), "surcharge_hkd": str(surcharge),
                     "internal_hkd": str(internal), "total_hkd": str(total),
                     "capacity_feasible": overtime <= cap,
                     "budget_feasible": total <= budget,
                     "feasible": overtime <= cap and total <= budget})
    feasible = [r for r in rows if r["feasible"]]
    best = min(feasible, key=lambda r: D(r["total_hkd"])) if feasible else None
    return {"scope": "one employee, one working day, atomic tasks; supplied deadlines",
            "assignments": rows, "feasible_count": len(feasible), "best": best}


def run_extended_case(repo, folder, spec, doc, row, offline, archived_path):
    """Compare COPT to enumeration, never to an incompatible EDF objective."""
    row["edf_status"] = "NOT_APPLICABLE"
    reference = enumerate_extended(doc)
    write_json(folder / "enumeration.json", reference)
    best = reference["best"]
    if best is None:
        print("No feasible enumerated assignment")
        return False
    row["enumerated_min_hkd"] = best["total_hkd"]
    for field in ("overtime_hkd", "outsourcing_hkd", "surcharge_hkd", "internal_hkd"):
        row[field] = best[field]
    print("Independent enumerated minimum:", best["total_hkd"], "HKD")
    print("Cost breakdown:", best)
    expected = {"overtime_hkd": Decimal(100), "outsourcing_hkd": Decimal(600),
                "surcharge_hkd": Decimal(50), "internal_hkd": Decimal(230)}
    reference_ok = (Decimal(best["total_hkd"]) == 980
                    and all(Decimal(best[k]) == v for k, v in expected.items()))
    if offline:
        # Validate the existing published artefact, not a newly executed COPT run.
        archived = folder / "archived-copt.json"
        archived.write_bytes(archived_path.read_bytes())
        cv, _ = command(repo, folder / "archived-verify.out",
                        "scripts/verify_result.py", spec, archived)
        row["archived_verify_rc"] = cv
        payload = json.loads(archived.read_text())
    else:
        cp = folder / "copt.json"
        rc, seconds = command(repo, folder / "copt.out", "scripts/solve.py", spec,
                              "--threads", "1", "--time-limit", "60", "--out", cp)
        row.update(copt_rc=rc, copt_wall_s=seconds)
        if rc != 0 or not cp.is_file():
            return False
        payload = json.loads(cp.read_text())
        row["copt_status"] = payload.get("status", "UNKNOWN")
        z = cost(payload)
        row["copt_cost_hkd"] = "" if z is None else str(z)
        cv, _ = command(repo, folder / "copt-verify.out", "scripts/verify_result.py", spec, cp)
        row["copt_verify_rc"] = cv
        sr, _ = command(repo, folder / "summary.md", "scripts/summarise.py", cp, "--markdown")
        if sr != 0:
            return False
    report = payload.get("cost_report", {}).get("incremental_scheduling_cost", {})
    keys = {"overtime_hkd": "overtime_total_hkd",
            "outsourcing_hkd": "outsourcing_total_hkd",
            "surcharge_hkd": "surcharge_total_hkd",
            "internal_hkd": "internal_processing_total_hkd"}
    match = (reference_ok and cv == 0 and payload.get("status") == "OPTIMAL_PROVEN"
             and cost(payload) == Decimal(best["total_hkd"])
             and all(report.get(v) is not None and Decimal(str(report[v])) == expected[k]
                     for k, v in keys.items()))
    row["report_cost_match"] = ("ARCHIVED_MATCH" if offline else "MATCH") if match else "MISMATCH"
    return match


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd(),
                        help="public Skill repository root")
    parser.add_argument("--cases-dir", type=Path, required=True,
                        help="directory of the five cases: each case is read from <DIR>/<CASE>/spec.json, "
                             "falling back to <DIR>/<CASE>.spec.json")
    parser.add_argument("--out", type=Path, default=Path("five-case-results"))
    parser.add_argument("--offline-only", action="store_true",
                        help="validate, run EDF A-D, enumerate E and check its archived result; no fresh COPT run")
    args = parser.parse_args()
    repo, out = args.repo.resolve(), args.out.resolve()
    if not (repo / "scripts/solve.py").is_file():
        parser.error("--repo must point to the public regufin-scheduler-skill checkout")
    if out.exists():
        parser.error("output directory already exists; choose a fresh --out")
    sys.path.insert(0, str(repo))
    from regufin.baseline.edf import construct

    source = args.cases_dir.resolve()
    paths = {c: resolve_case_spec(source, c) for c in CASES}
    missing = [str(source / c / "spec.json") + " (or " + str(source / (c + ".spec.json")) + ")"
               for c in CASES if paths[c] is None]
    if missing:
        parser.error("Missing case specifications: " + ", ".join(missing))
    archived_path = source / "E" / "copt.json"
    if args.offline_only and not archived_path.is_file():
        parser.error("--offline-only needs the archived record at " + str(archived_path))
    docs = {c: json.loads(paths[c].read_text()) for c in CASES}
    # Describes the specifications, not the loading path: unchanged from upstream.
    label = "reconstructed-synthetic"

    out.mkdir(parents=True)
    rows = []
    failed = False

    for c in CASES:
        folder = out / c
        folder.mkdir()
        spec = folder / "spec.json"
        # Preserve the original bytes, including the existing content hash.
        spec.write_bytes(paths[c].read_bytes())
        print("\n========== CASE", c, "==========")
        row = {"case": c, "input_kind": "published-case-03" if c == "E" else label, "validation_rc": "",
               "copt_rc": "", "copt_status": "NOT_RUN", "copt_cost_hkd": "",
               "copt_verify_rc": "", "copt_wall_s": "",
               "edf_status": "NOT_RUN", "edf_cost_hkd": "",
               "edf_verify_rc": "", "reduction_pct": "", "report_cost_match": "UNCHECKED",
               "reference_method": "exhaustive enumeration" if c == "E" else "EDF",
               "enumerated_min_hkd": "", "overtime_hkd": "",
               "outsourcing_hkd": "", "surcharge_hkd": "", "internal_hkd": "",
               "archived_verify_rc": ""}
        rc, _ = command(repo, folder / "validate.out", "scripts/validate_input.py", spec)
        row["validation_rc"] = rc
        if rc:
            failed = True
            rows.append(row)
            continue

        if c == "E":
            failed |= not run_extended_case(repo, folder, spec, docs[c], row,
                                            args.offline_only, archived_path)
            rows.append(row)
            continue

        # Both algorithms receive the very same validated specification.
        edf = construct(docs[c])
        ep = folder / "edf.json"
        write_json(ep, edf)
        row["edf_status"] = edf.get("status", "UNKNOWN")
        e = cost(edf)
        row["edf_cost_hkd"] = "" if e is None else str(e)
        ev, _ = command(repo, folder / "edf-verify.out",
                        "scripts/verify_result.py", spec, ep)
        row["edf_verify_rc"] = ev
        # A heuristic's failure is not an infeasibility proof.
        if (c != "D" and ev != 0) or (c == "D" and ev not in (0, 4)):
            failed = True
        if args.offline_only:
            if e != EXPECTED[c][1] or (c == "D" and row["edf_status"] != "NO_INCUMBENT_OTHER"):
                failed = True
            rows.append(row)
            continue

        cp = folder / "copt.json"
        rc, seconds = command(repo, folder / "copt.out", "scripts/solve.py", spec,
                              "--threads", "1", "--time-limit", "60", "--out", cp)
        row.update(copt_rc=rc, copt_wall_s=seconds)
        if rc not in (0, 3) or not cp.is_file():
            failed = True
            rows.append(row)
            continue
        result = json.loads(cp.read_text())
        z = cost(result)
        row["copt_status"] = result.get("status", "UNKNOWN")
        row["copt_cost_hkd"] = "" if z is None else str(z)
        cv, _ = command(repo, folder / "copt-verify.out",
                        "scripts/verify_result.py", spec, cp)
        row["copt_verify_rc"] = cv
        if z is not None:
            summary_rc, _ = command(repo, folder / "summary.md",
                                    "scripts/summarise.py", cp, "--markdown")
            failed |= summary_rc != 0
        if c == "D":
            # Explicitly allow UNCHECKED because no candidate schedule exists.
            match = (rc == 3 and row["copt_status"] == "INFEASIBLE_PROVEN"
                     and z is None and e is None
                     and row["edf_status"] == "NO_INCUMBENT_OTHER" and cv == 4)
        else:
            match = (rc == 0 and row["copt_status"] == "OPTIMAL_PROVEN"
                     and cv == 0 and ev == 0 and (z, e) == EXPECTED[c])
        row["report_cost_match"] = "MATCH" if match else "MISMATCH"
        failed |= not match
        if z is not None and e is not None and e > 0 and cv == 0 and ev == 0:
            row["reduction_pct"] = str(((e-z)/e*100).quantize(Decimal("0.01")))
        rows.append(row)

    with (out / "results.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("\nResults:", out / "results.csv")
    print((out / "results.csv").read_text())
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
