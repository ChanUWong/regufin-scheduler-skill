# Five-case benchmark: A, B, C, D, E

A reproducible five-case benchmark for this skill, with the artefacts of one full run kept next to the
specifications. It answers a different question from `../examples/`: `examples/` walks a reader through
the four commands on the report's cases, while this directory is the fixed input set the report's
figures were measured on, stored so that a reader can re-derive them instead of trusting them.

Case **E** is the archived public demonstration case. It used to ship as `examples/case-03/`; that
directory was deleted from this repository in commit `c97a22b`, and its specification now lives here as
`E/spec.json`. The hash is the same file, not a lookalike:

    $ git show 10b3f2c:examples/case-03/spec.json | shasum -a 256
    18da1f85155274003eb69e8d992d25bde5339a334fb26cb27cbddd896a414634  -
    $ shasum -a 256 benchmark-five-cases/E/spec.json
    18da1f85155274003eb69e8d992d25bde5339a334fb26cb27cbddd896a414634  benchmark-five-cases/E/spec.json

So a reader who follows a reference to `examples/case-03` from the report should read it as
`benchmark-five-cases/E/`. It is also the **only** case shipped with this repository whose optimum makes
the surcharge and the internal processing rate non-zero, which is why the four cost terms are
demonstrable here and nowhere else.

## Reproduce it

From the skill root. `scripts/solve.py` needs `coptpy` and a COPT licence (`docs/COPT_SETUP.md`);
everything else is standard library.

    # 1. validate the specification
    python3 scripts/validate_input.py benchmark-five-cases/A/spec.json

    # 2. solve it (exit 0 = a schedule exists, 3 = INFEASIBLE_PROVEN)
    python3 scripts/solve.py benchmark-five-cases/A/spec.json --threads 1 --time-limit 60 --out results/A/copt.json

    # 3. verify the result independently: PASS / FAIL / UNCHECKED
    python3 scripts/verify_result.py benchmark-five-cases/A/spec.json results/A/copt.json

    # 4. the cost summary, with the four terms shown separately
    python3 scripts/summarise.py results/A/copt.json --markdown

    # or all five cases at once, into a fresh directory (it refuses an existing --out)
    python3 run_five_cases.py --cases-dir benchmark-five-cases --out results/five-case

Commands 1-4 for cases B, C, D and E are the same four lines with the letter changed; E's fourth
command is the summary of `E/copt.json` and it is the only case whose summary shows all four terms.
Write fresh output somewhere outside this directory: re-running over the archived files would destroy
the record these figures are read from.

`--offline-only` skips the solver for A-D, still runs the deterministic baseline and the enumeration,
and validates the archived `E/copt.json` instead of solving E. It needs no licence:

    python3 run_five_cases.py --cases-dir benchmark-five-cases --out results/five-case-offline --offline-only

## What was measured

Every figure below is read from a file in this directory; the last column is the file it comes from.

| case | Z (HKD) | overtime | outsourcing | surcharge | internal | baseline | reference | evidence |
|---|---|---|---|---|---|---|---|---|
| A | 400.00 | 400.00 | 0.00 | 0.00 | 0.00 | EDF 400.00 (0.00% lower) | EDF, `MATCH` | `A/copt.json`, `A/edf.json`, `results.csv` |
| B | 400.00 | 400.00 | 0.00 | 0.00 | 0.00 | EDF 400.00 (0.00% lower) | EDF, `MATCH` | `B/copt.json`, `B/edf.json`, `results.csv` |
| C | 500.00 | 0.00 | 500.00 | 0.00 | 0.00 | EDF 650.00 (23.08% lower) | EDF, `MATCH` | `C/copt.json`, `C/edf.json`, `results.csv` |
| D | — | — | — | — | — | no schedule (`NO_INCUMBENT_OTHER`) | EDF, `MATCH` | `D/copt.json`, `D/copt-verify.out`, `results.csv` |
| E | 980.00 | 100.00 | 600.00 | 50.00 | 230.00 | not applicable | own enumeration, 980.00 | `E/copt.json`, `E/enumeration.json`, `E/copt-verify.out`, `results.csv` |

Why each case lands where it does, from the specification itself:

* **A** — `A/spec.json`: one employee E1 (8.0 h regular, overtime cap 2.0 h, 200.00 HKD/h), tasks TA
  6.0 h and TB 4.0 h on one day, no outsourcing route. The day needs 10.0 h, i.e. 2.0 h of permitted
  overtime: `Z = 2.0 x 200.00 = 400.00`. EDF reaches the same schedule, so the reduction is exactly
  `0.00` — this is a tie, not an improvement.
* **B** — `B/spec.json`: two employees (E1 8.0 h regular, 4.0 h cap, 100.00 HKD/h; E2 the same
  capacities at 400.00 HKD/h), tasks TA 8.0 h, TB 8.0 h, TC 4.0 h = 20.0 h of work. E2's 8.0 h regular
  time is free, so the remaining 12.0 h splits into E1's 8.0 h regular plus 4.0 h overtime at
  100.00 HKD/h: `Z = 400.00`. EDF ties again (`0.00`).
* **C** — `C/spec.json`: one employee E1 (8.0 h regular, 2.0 h cap, 200.00 HKD/h), tasks TA 10.0 h
  (route R1 at 500.00) and TB 6.0 h (route R2 at 250.00) on one day, so 16.0 h of work against at most
  10.0 h of in-house capacity: at least one task must be outsourced. Outsourcing **TA** (500.00) and
  keeping TB's 6.0 h in house fits the regular 8.0 h with no overtime: `Z = 500.00`. The alternative —
  TA in house (8.0 h regular + 2.0 h overtime = 400.00) and TB outsourced (250.00) — costs 650.00. A
  deadline-first baseline takes the second one, so EDF reports 650.00 and the reduction is
  `(650.00 - 500.00) / 650.00 = 23.08%`, i.e. 150.00 HKD. Two different optima do not exist here: the
  solver proves 500.00 (`C/copt.json`), the checker recomputes it (`C/copt-verify.out`: PASS).
* **D** — `D/spec.json` is C's structure with the budget set to 0.00: tasks TA 6.0 h and TB 4.0 h, one
  employee with 8.0 h regular and a 2.0 h cap, no outsourcing route. The 10.0 h day cannot fit in 10.0
  h of capacity without overtime, and any overtime costs more than a budget of 0.00, so the feasible set
  is empty. The solver returns exit code 3 with `INFEASIBLE_PROVEN` and `"schedule": []` — **no schedule
  exists**, and the checker's verdict is UNCHECKED (exit 4), never PASS. See the honesty statement below.
* **E** — `E/spec.json`: one employee E1 (8.0 h regular, 2.0 h cap, 100.00 HKD/h, 20 000.00 HKD monthly
  salary), tasks TA 5.0 h at 30.00 HKD/h internal, TB 4.0 h at 20.00 HKD/h internal, and TC 6.0 h at
  60.00 HKD/h internal with an approved outsourcing route R-C1 (500.00, surcharge 50.00) or R-C2
  (480.00, surcharge 120.00) and a stated `price_override_hkd` of 600.00, budget 980.00. The optimum is
  TA and TB in house (5.0 + 4.0 = 9.0 h, i.e. 1.0 h of permitted overtime) with TC outsourced on R-C1:
  `Z = 100.00 (overtime) + 600.00 (effective package price) + 50.00 (R-C1 surcharge) + 230.00 (150.00
  for TA + 80.00 for TB) = 980.00`, which is exactly the budget (`residual_budget_hkd: 0.00` in
  `E/copt.json`). `E/summary.md` shows the four terms as separate lines.

## Case E has no baseline comparison, and why

`reference_method` is `EDF` for A-D and `exhaustive enumeration` for E. This is deliberate, not an
omission. The baseline in `regufin/baseline/edf.py` is defined with **two** cost terms — line 304:
`"definition": "Z = overtime cost + approved outsourcing cost; exactly two terms (MODEL_NOTE §6.1)"`,
and line 543: `recomputed = overtime_total + outsourcing_total`. The file contains no occurrence of
`surcharge` or of the internal processing rate at all. Its figure is therefore a different quantity from
this skill's four-term Z: comparing them would charge E's 50.00 surcharge and 230.00 internal cost to one
side only and manufacture a "saving" of 280.00 HKD that no schedule created. E's reference is instead a
bounded enumeration over the same four terms — one employee, one working day, atomic tasks
(`E/enumeration.json`, `"feasible_count": 1`), whose best assignment is TA/TB internal and TC on R-C1 at
980.00. Both the solver and the enumeration arrive at the same four components, and `E/copt-verify.out`
records the independent checker's PASS.

That enumeration is a hand-written exhaustive check of three candidate assignments, not a solver proof:
it can corroborate E's optimum, and it cannot stand in for COPT's certificate. `E/copt.out` is the solver's
own output, and it is the one that says `OPTIMAL_PROVEN`.

## Honesty statements

* **The specifications are synthetic.** No client data, no real filing, no real person.
* **No human approved any of them.** `confirmed_by` is `test-only:reconstructed-benchmark-A`,
  `-B`, `-C`, `-D` and `test-only:rf6a-002r-F` for E — synthetic tags, which each `validate.out`
  reports verbatim as "a synthetic confirmation, not a human approval". This skill ships **no
  confirmation gate**; the tag prohibits a reader from treating it as an approval, and nothing more.
* **A-D are reconstructions, not the report's input files.** Their `input_kind` in `results.csv` is
  `reconstructed-synthetic`: they were rebuilt to be equivalents of the report's cases (same shapes,
  same optima — 400.00, 400.00, 500.00, and infeasible), not copied from its Phase 4 specifications,
  whose hashes differ. Only E is a verbatim published case (`published-case-03`).
* **D is not a pass.** Its solver exit code is 3, `copt_status` is `INFEASIBLE_PROVEN`,
  `"schedule": []`, and its checker exit code is 4 (UNCHECKED) — 11 checks could not run because there
  is no candidate schedule to check. `results.csv` records `report_cost_match = MATCH` for D, which
  refers to the solver-and-baseline agreement on infeasibility, never to a verification verdict. No
  run of this directory may report D as verified.
* **Committed salaries and fixed statutory filing fees are outside Z.** `E/copt.json` shows a
  20 000.00 HKD committed salary reported unchanged, and `fixed_statutory_filing_fees.amount_hkd: null`
  with three tasks carrying no outstanding fee supplied: it is UNCHECKED there, not 0.00. Neither enters
  Z, and neither is a saving created by scheduling.
* **The `*.out` files are machine transcripts.** `copt.out`, `copt-verify.out`, `edf-verify.out`,
  `summary.md` and `enumeration.json` are the verbatim output of one run on one machine, including the
  COPT banner (`Cardinal Optimizer v8.0.7. Build date Sep 20 2026`) and its absolute paths; the wall
  clock in `results.csv`'s `copt_wall_s` column (0.0748-0.0765 s) is that machine's timing and will not
  reproduce exactly. The five `validate.out` files are the same validator output re-captured inside this
  repository so that no personal path travels with the package: the only line that differs from the
  original capture is the echoed `spec :` line (absolute path -> repository-relative path). Everything
  else — `ACCEPTED`, classification, stages, objects, budget and the full warning list — is identical.

## Provenance

The specifications, one hash each, all of which match the source directory they were copied from:

    c93308c8d078be9d2069996489759b8bbe5fd404f996073876f4e445281654d4  A/spec.json
    ab0031381ae98e39b4442eaad75ee7e858ae38f8ba442b95aa9cbd2af3f839f8  B/spec.json
    04e7bcb1a70601a3fbe0a79a8c840198f1e8e5a9fa7f30589327be342c204180  C/spec.json
    19ebe92b4e8df3b60e1a56ae9499b6ec62580fb4d4d688664c84ec73fe30cb34  D/spec.json
    18da1f85155274003eb69e8d992d25bde5339a334fb26cb27cbddd896a414634  E/spec.json

Each case directory holds `spec.json`, `validate.out`, `copt.out`, `copt.json`, `copt-verify.out`,
`edf.json` and `edf-verify.out`, plus `summary.md` (all cases except D, which has no cost summary
because it has no schedule) and `enumeration.json` (E only — the case has no EDF run). `results.csv`
is the driver's own per-case record and is the column-by-column source of the table above.

`run_five_cases.py` at the skill root regenerates all of it into a fresh directory:
`--cases-dir benchmark-five-cases` reads each case from `benchmark-five-cases/<CASE>/spec.json`,
`--offline-only` validates `E/copt.json` instead of solving E.
