# Example case-C — two packages competing for one employee's capacity

**This is a synthetic case.** No client, no real filing, no real person, no human approval. It is one of
the four cases the ReguFin-Agent final report evaluates.

## What the case demonstrates

The report states this case's purpose as *two packages competing for one employee (global vs
sequential)*: the 16.0 h of work cannot fit one employee's day, and the choice is which package to keep in
house and which to outsource. Solved globally, the answer is the cheaper of the two orderings; solved
sequentially, a deadline-first rule can commit to the expensive one.

## The data

| item | value |
|---|---|
| planning window | 2026-12-01 to 2026-12-01 (one working day) |
| employee `E1` | 8 h regular, 2 h overtime cap, 200.00 HKD/h overtime, salary 20 000.00, eligible for both packages |
| package `TA` | 10.0 h, ready and due 2026-12-01; outsourcing permitted, route `R-A1` at **500.00** per package |
| package `TB` | 6.0 h, ready and due 2026-12-01; outsourcing permitted, route `R-B1` at **250.00** per package |
| approved budget | 1 500.00 HKD |
| statutory filing fees | not supplied — deliberately, so the summary shows the UNCHECKED path |

## Hand check

`E1`'s whole day is 8 h regular + 2 h cap = 10.0 h, and the two packages total 16.0 h, so at least one of
them must leave the firm. Enumerate the admissible plans:

| plan | cost |
|---|---|
| `TA` in house (10.0 h = 8 regular + 2 overtime) and `TB` outsourced at 250.00 | 400.00 + 250.00 = **650.00** |
| `TA` outsourced at 500.00 and `TB` in house (6.0 h, all regular) | 500.00 + 0.00 = **500.00** |
| both outsourced | 500.00 + 250.00 = 750.00 |

The global optimum is therefore 500.00 — outsource the *larger* package, keep the smaller one inside
regular hours:

    Z = overtime 0.00 + outsourcing 500.00 + surcharge 0.00 + internal 0.00 = 500.00     residual 1 000.00

A deadline-first rule that takes `TA` because it is due first lands on 650.00: that gap of 150.00 is the
point of the case. The sequential comparator lives in `regufin/baseline/` and is not one of the four CLI
steps, so this directory does not ship its output — the figure quoted here is the project report's, and the
500.00 is the one this repository measures itself.

Committed salary 20 000.00 and the statutory fee are **not** in Z. With no fee supplied, the fee line reads
UNCHECKED — never 0.

## Run it

```bash
python3 scripts/validate_input.py examples/case-C/spec.json
python3 scripts/solve.py examples/case-C/spec.json --threads 1 --time-limit 60 --out examples/case-C/expected/result.json
python3 scripts/verify_result.py examples/case-C/spec.json examples/case-C/expected/result.json
python3 scripts/summarise.py examples/case-C/expected/result.json --markdown
```

## Why `spec.json` looks the way it does

* `spec.json` is byte-identical to the specification the report evaluates (SHA-256
  `c0290548f16593b68703b65d952a29ed6f2b07702a4aecadad5b30a6e1d7b729`). It was copied, not retyped.
* `status: "confirmed"` with a `content_hash`, `confirmed_at` and tagged `confirmed_by`
  (`test-only:phase4-C`); the validator warns that this "is a synthetic confirmation, not a human
  approval". The tag is a document-level statement, not a gate. See `docs/LIMITATIONS.md` §1.
* `_sources` carries a basis for every approved route (`kind: instruction`, `verification: verified`) at
  the exact pointer it governs. Without those entries neither route could be used, and the case would lose
  its only non-overtime alternative.
* `statutory_deadline_date` is absent, so the validator prints a non-blocking `DEF-02` disclosure that the
  statutory basis is UNCHECKED and each supplied `deadline_date` is used as the firm's operative deadline.

## Expected artefacts

| file | what it is |
|---|---|
| `expected/result.json` | the solver's result document, as produced by `scripts/solve.py` |
| `expected/summary.md` | the three-line cost summary (`scripts/summarise.py --markdown`) |
| `expected/run.out` | the four commands above, captured verbatim with their exit codes (COPT banner included) |

Measured, from `expected/result.json`: `status = OPTIMAL_PROVEN`, `objective Z = 500.00` =
overtime 0.00 + outsourcing 500.00 + surcharge 0.00 + internal 0.00, `gap_relative = 0.0`, schedule
`TA outsourced via R-A1 (500.00)` and `TB in_house E1 day 1 (6.0 h, no overtime)`, budget 1 500.00 /
residual 1 000.00. `expected/run.out` shows `exit=0` four times and `VERIFICATION: PASS` with all 12
checks run.
