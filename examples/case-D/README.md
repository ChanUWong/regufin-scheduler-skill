# Example case-D — zero approved incremental budget: no schedule exists

**This is a synthetic case.** No client, no real filing, no real person, no human approval. It is one of
the four cases the ReguFin-Agent final report evaluates.

**There is no schedule in this directory, and nothing here is a passing verification.** Case D is the
negative control: it is the same day and the same two packages as `case-A`, with the approved budget cut to
0.00 HKD.

## What the case demonstrates

The report states this case's purpose as *zero approved incremental budget → infeasibility*. The approved
budget is a hard constraint that may not be relaxed to produce a number, so when no admissible plan fits
inside it the correct answer is "infeasible", stated as such.

## The data

| item | value |
|---|---|
| planning window | 2026-12-01 to 2026-12-01 (one working day) |
| employee `E1` | 8 h regular, 2 h overtime cap, 200.00 HKD/h overtime, salary 20 000.00, eligible for both packages |
| package `TA` | 6.0 h, ready and due 2026-12-01; outsourcing permitted, route `R-A1` at **700.00** per package |
| package `TB` | 4.0 h, ready and due 2026-12-01; outsourcing permitted, route `R-B1` at **450.00** per package |
| approved budget | **0.00 HKD** |
| statutory filing fees | not supplied |

## Hand check

10.0 h of work against 8.0 h of regular capacity forces paid capacity somewhere: 2.0 h of overtime at
200.00 = 400.00, or a route at 700.00 / 450.00. The cheapest admissible plan on this data therefore costs
**400.00** — which is exactly the optimum `examples/case-A/expected/result.json` reports for the same
document with a 1 500.00 budget. Since 400.00 > 0.00, no plan fits the approved budget.

    400.00 (cheapest admissible) > 0.00 (approved budget)  =>  the feasible set is empty

## What the run produces — read this before quoting anything

| step | exit | what it says |
|---|---|---|
| `validate_input.py` | 0 | `ACCEPTED` — the *document* is well formed; the budget being small is not a malformed field |
| `solve.py` | **3** | `INFEASIBLE_PROVEN` — COPT asserts the feasible set is empty. Exit **3 is a recorded outcome, not a failure of the run** |
| `verify_result.py` | **4** | `VERIFICATION: UNCHECKED`, checker verdict `INFEASIBILITY_CORROBORATED`: **11 checks did not run** because there is no schedule to check, and `nothing failed, but 11 check(s) did not run, so no PASS is claimed` |
| `summarise.py` | 0 | `Z … UNCHECKED`, budget 0.00, residual budget `UNCHECKED` |

`expected/result.json` carries **no schedule** (`schedule: []`) and **no objective value** (`objective_value:
null`). The checker corroborates infeasibility rather than assuming it: its own note reads `no schedule
exists to verify; the claim is corroborated by exhaustion — 2 atomic assignment space(s) searched, none
admissible`.

An infeasibility verdict is not a pass. Do not read the missing schedule as "nothing to report"; read it as
the answer. Nothing is synthesised for a run without an incumbent, and no figure is invented to fill the gap.

## Run it

```bash
python3 scripts/validate_input.py examples/case-D/spec.json
python3 scripts/solve.py examples/case-D/spec.json --threads 1 --time-limit 60 --out examples/case-D/expected/result.json
python3 scripts/verify_result.py examples/case-D/spec.json examples/case-D/expected/result.json
python3 scripts/summarise.py examples/case-D/expected/result.json --markdown
```

Expect `exit=0`, `exit=3`, `exit=4`, `exit=0` in that order. `expected/run.out` is the captured transcript.

## Why `spec.json` looks the way it does

* `spec.json` is byte-identical to the specification the report evaluates (SHA-256
  `f082d039bf9a66c26ebd9627e494350108609655dd6c02f4b1e736d8be814dcb`). It was copied, not retyped.
* `status: "confirmed"` with a `content_hash`, `confirmed_at` and tagged `confirmed_by`
  (`test-only:phase4-D`); the validator warns that this "is a synthetic confirmation, not a human
  approval". The tag is a document-level statement, not a gate. See `docs/LIMITATIONS.md` §1.
* `_sources` carries a basis for every approved route at the exact pointer it governs, so the routes in
  this document are genuinely usable and the infeasibility is caused by the budget, not by an unapproved
  route being silently excluded.
* `statutory_deadline_date` is absent, so the validator prints a non-blocking `DEF-02` disclosure that the
  statutory basis is UNCHECKED and each supplied `deadline_date` is used as the firm's operative deadline.

## Expected artefacts

| file | what it is |
|---|---|
| `expected/result.json` | the solver's result document for an infeasible run: no schedule, no objective |
| `expected/summary.md` | the cost summary, with `Z … UNCHECKED` and residual budget `UNCHECKED` |
| `expected/run.out` | the four commands above, captured verbatim with their exit codes (COPT banner included) |
