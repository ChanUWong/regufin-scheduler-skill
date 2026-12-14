# Example case-B — limited regular capacity, different overtime rates

**This is a synthetic case.** No client, no real filing, no real person, no human approval. It is one of
the four cases the ReguFin-Agent final report evaluates.

## What the case demonstrates

The report states this case's purpose as *limited regular capacity, different overtime rates*: three
packages must be placed on two employees whose overtime is priced very differently (100.00 against
400.00 HKD/h, with caps of 4 h and 1 h), and the optimum is decided by which employee absorbs the
overflow. In the report this case is a **tie** with the deterministic deadline-first baseline — it is not
presented as an improvement created by optimisation.

## The data

| item | value |
|---|---|
| planning window | 2026-12-01 to 2026-12-01 (one working day) |
| employee `E1` | 8 h regular, 4 h overtime cap, **100.00** HKD/h overtime, salary 20 000.00, eligible for all three packages |
| employee `E2` | 8 h regular, 1 h overtime cap, **400.00** HKD/h overtime, salary 30 000.00, eligible for all three packages |
| package `TA` | 8.0 h, ready and due 2026-12-01 |
| package `TB` | 8.0 h, ready and due 2026-12-01 |
| package `TC` | 4.0 h, ready and due 2026-12-01 |
| outsourcing | not permitted for any package, and `_sources` is empty because no approval basis is claimed |
| approved budget | 1 500.00 HKD |
| statutory filing fees | not supplied — deliberately, so the summary shows the UNCHECKED path |

## Hand check

20.0 h of work against 16.0 h of regular capacity (2 employees x 8 h) ⇒ **4.0 h must be overtime**, on
whichever employee and package. `E2`'s cap is 1 h, so at most 1 h could be placed there and it would cost
400.00/h; `E1` has a 4 h cap at 100.00/h and can absorb the whole overflow:

    4.0 h x 100.00 = 400.00 HKD

    Z = overtime 400.00 + outsourcing 0.00 + surcharge 0.00 + internal 0.00 = 400.00     residual 1 100.00

The optimum the solver returns is exactly this: `TA` 8.0 h on `E1` inside regular hours, `TB` 8.0 h on
`E2` inside regular hours, and `TC` 4.0 h on `E1`, all four hours attributed as overtime.

Committed salaries 20 000.00 + 30 000.00 and the statutory fee are **not** in Z. With no fee supplied, the
fee line reads UNCHECKED — never 0.

## Run it

```bash
python3 scripts/validate_input.py examples/case-B/spec.json
python3 scripts/solve.py examples/case-B/spec.json --threads 1 --time-limit 60 --out examples/case-B/expected/result.json
python3 scripts/verify_result.py examples/case-B/spec.json examples/case-B/expected/result.json
python3 scripts/summarise.py examples/case-B/expected/result.json --markdown
```

## Why `spec.json` looks the way it does

* `spec.json` is byte-identical to the specification the report evaluates (SHA-256
  `ff92ba6612de9047aa271bfefab2e39188736435d821a03071b751ecb8a835b4`). It was copied, not retyped.
* `status: "confirmed"` with a `content_hash`, `confirmed_at` and tagged `confirmed_by`
  (`test-only:phase4-B`); the validator warns that this "is a synthetic confirmation, not a human
  approval". The tag is a document-level statement, not a gate. See `docs/LIMITATIONS.md` §1.
* `_sources: {}` is present because the schema requires the object, and it is empty because this case
  claims no approval basis at all: outsourcing is not permitted for any package.
* `statutory_deadline_date` is absent, so the validator prints a non-blocking `DEF-02` disclosure that the
  statutory basis is UNCHECKED and each supplied `deadline_date` is used as the firm's operative deadline.

## Expected artefacts

| file | what it is |
|---|---|
| `expected/result.json` | the solver's result document, as produced by `scripts/solve.py` |
| `expected/summary.md` | the three-line cost summary (`scripts/summarise.py --markdown`) |
| `expected/run.out` | the four commands above, captured verbatim with their exit codes (COPT banner included) |

Measured, from `expected/result.json`: `status = OPTIMAL_PROVEN`, `objective Z = 400.00` =
overtime 400.00 + outsourcing 0.00 + surcharge 0.00 + internal 0.00, `gap_relative = 0.0`, schedule
`TA in_house E1 day 1 (8.0 h, no overtime)`, `TB in_house E2 day 1 (8.0 h, no overtime)`,
`TC in_house E1 day 1 (4.0 h, 4.0 h overtime)`, budget 1 500.00 / residual 1 100.00.
`expected/run.out` shows `exit=0` four times and `VERIFICATION: PASS` with all 12 checks run.
