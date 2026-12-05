# case-02 — a three-day, three-employee instance with a binding budget

Synthetic. No client data, no real filing, no real person. This example exists to prove that the
packaged skill can be **reused** on an instance it was not built around: it is not `case-01` and not a
parameter variation of the Phase 4 cases A–E.

## What this case tests

Every item below is falsifiable by a mutation that was actually run — see *Mutation evidence*. An item
with no mutation behind it is not claimed here.

1. **A three-day horizon that must contain every deadline.** T1 is due 03‑02, T2 03‑03, T3 ready and
   due 03‑03, T4 03‑04, so the window cannot be shrunk to a single day.
   *Mutation `M4`*: `planning_window.end_date` → `2027-03-02`. *Measured*: the document is refused
   before any model is built — `exit=2`, `REFUSED - no model was built`,
   `[BLK-08] /tasks/1,2,3/deadline_date … lies outside the planning window`.
2. **A stated availability that is enforced, and that is not a cost lever in this instance.** E1 cannot
   work 2027‑03‑03, and T2 is due 03‑03 with E1 as its only authorised worker, so the date does restrict
   T2's admissible days.
   *Mutation `M2b`*: move E1's unavailable date onto 2027‑03‑02, the day the optimum wants him →
   T2 relocates to 2027‑03‑03 with **Z unchanged at 1300.00**: the predicate is enforced.
   *Mutation `M2a`*: clear the date entirely → schedule and **Z identical (1300.00)**. Availability is
   therefore a guard here: enforced, demonstrable, and **not** a source of cost difference. This file
   claims nothing more for it.
3. **Capacity forces an outsourced package.** T3 needs 9 h on its single admissible day 2027‑03‑03; the
   only eligible worker E2 has 8 h of ceiling there, so no in-house schedule exists.
   *Mutation `M3`*: `E2.regular_hours_per_day` 8.0 → 9.0. *Measured*: T3 is prepared in house on 03‑03
   and **Z falls to 480.00** — the 820.00 of outsourcing existed only because of that capacity bound.
4. **Authorisation is cost-bearing: it is the only thing keeping an 80.00 cheaper plan out.** E3 is
   eligible for T2 and, with 8 h regular plus 2 h of overtime at 200.00/h, it *can* take the 10 h
   package for 400.00. It is `authorised: false`.
   *Mutation `M1`*: `E3.authorised` → `true`. *Measured*: `OPTIMAL_PROVEN`, **Z = 1220.00** with
   T2→E3 on 03‑02 at 400.00 — 80.00 below the compliant optimum and **still inside the approved budget
   of 1300.00**, so the budget predicate does not catch a scheduler that skips the authorisation gate.
5. **A budget that binds to the cent.** `approved_amount_hkd = 1300.00` and the optimum is exactly
   1300.00, so the slack is 0.00.
   *Mutation `M5a`*: budget → 1299.99 → `exit=3`, `INFEASIBLE_PROVEN` (one cent less, no admissible
   schedule). *Mutation `M5b`*: budget → 1300.01 → feasible, `Z = 1300.00`, residual 0.01.

## The instance

| field | value |
|---|---|
| window | 2027‑03‑02 … 2027‑03‑04 (Mon–Wed), working weekdays 1–5 |
| budget | **1300.00 HKD** |
| E1 | 8 h regular, **2 h** overtime at **240.00/h**, eligible T1 T2, authorised, **unavailable 2027‑03‑03**, salary 24000.00 |
| E2 | 8 h regular, **0 h** overtime, eligible T1 T3 T4, authorised, salary 16000.00 |
| E3 | 8 h regular, **2 h** overtime at **200.00/h**, eligible T2, **authorised: false**, salary 12000.00 |
| T1 | 6 h, ready 03‑02, deadline **03‑02** (single day) |
| T2 | 10 h, ready 03‑02, deadline **03‑03** |
| T3 | 9 h, ready **03‑03**, deadline **03‑03** (single day), outsourcing permitted, route R3 = 820.00, intake 03‑03, promised 03‑03 |
| T4 | 4 h, ready 03‑03, deadline 03‑04 |
| statutory fees | **not supplied** — reported UNCHECKED, never 0, never in Z |

## Hand computation (the expected result)

* **T3 must be outsourced.** Only E2 is eligible; on 2027‑03‑03 E2 has 8 + 0 = 8 h of ceiling and T3
  needs 9 h, and one task is one worker on one day so the package cannot be split. Route R3 is the only
  admissible route: **820.00**.
* **T2 goes to E1 with 2 h of overtime.** A 10 h package needs a 10 h ceiling. E2's ceiling is 8 h, so
  E2 cannot take it. E3's ceiling is exactly 10 h, but E3 is `authorised: false` and that constraint is
  mandatory, so E3 is out whatever it would cost. That leaves E1, whose ceiling is 8 + 2 = 10 h:
  2 × 240.00 = **480.00**. E1 is unavailable on 03‑03 and T2 is due 03‑03, so T2's only admissible day
  is 03‑02.
* **T1 goes to E2 on 03‑02.** T1 (6 h) is pinned to 03‑02 by its deadline and E1 is at his 10 h ceiling
  that day, so T1 falls to E2 (6 h ≤ 8 h): **0.00**.
* **T4 goes to E2** on 03‑03 or 03‑04 (4 h ≤ 8 h): **0.00**. Its day is the only freedom left in the
  schedule and it does not change the cost.
* **Z = 820.00 + 480.00 = 1300.00**, which equals the approved budget exactly (residual **0.00**).
* Committed salaries 24000 + 16000 + 12000 = **52000.00** — reported on their own line, never in Z.
* Statutory filing fees: **UNCHECKED** (none supplied, never counted as 0).

A lower bound that needs no solver: T3 can only be outsourced (820.00); a 10 h package needs a 10 h
ceiling, and the only workers with one are E1 (480.00) and E3 (400.00 — unauthorised, therefore
excluded), so the cheapest admissible arrangement for T2 is 480.00. No admissible schedule can cost
less than 820.00 + 480.00 = 1300.00.

## Mutation evidence

Each mutant is the shipped `spec-conformant.json` with one field changed and `content_hash` re-stamped
by the rule the package itself applies (`regufin/validate/checks.py:172`,
`compute_content_hash(doc, drop_confirmation=False)`), so every mutant is a valid, runnable document.
`M0-control` re-stamps the unmutated document: it shows that re-stamping alone changes nothing.

```bash
python3 scripts/solve.py <mutant>.json --threads 1 --time-limit 60 --out <mutant>.result.json
```

| tag | mutation | measured | expected |
|---|---|---|---|
| M0-control | none, re-stamped only | exit 0, `OPTIMAL_PROVEN`, **1300.00**, schedule identical to the shipped run | unchanged |
| M1 | `E3.authorised` false → true | exit 0, `OPTIMAL_PROVEN`, **1220.00**, T2→E3 03‑02 at 400.00, feasible and inside budget | the gate is the only thing keeping 1220.00 out |
| M2a | `E1.unavailable_dates` → `[]` | exit 0, `OPTIMAL_PROVEN`, **1300.00**, schedule identical | availability is not a cost lever here |
| M2b | `E1.unavailable_dates` → `['2027-03-02']` | exit 0, `OPTIMAL_PROVEN`, **1300.00**, T2 moves to 03‑03 | the predicate is enforced, and cost-neutral |
| M3 | `E2.regular_hours_per_day` 8.0 → 9.0 | exit 0, `OPTIMAL_PROVEN`, **480.00**, T3 in house 03‑03, T4 moved to 03‑04 | the 820.00 was caused by capacity |
| M4 | `planning_window.end_date` → 2027‑03‑02 | **exit 2**, refused, `[BLK-08]` on `/tasks/1,2,3/deadline_date` | the horizon must span the deadlines |
| M5a | budget 1300.00 → 1299.99 | **exit 3**, `INFEASIBLE_PROVEN`, no incumbent | the budget binds at the cent |
| M5b | budget 1300.00 → 1300.01 | exit 0, `OPTIMAL_PROVEN`, **1300.00**, residual 0.01 | the slack was exactly 0.00 |

## Why there are two specification files

The task that produced this example asked for a case that carries **no `_sources` block and no
`test-only:` label**. The packaged validator makes both mandatory, so that pair of requirements cannot
coexist with a runnable document:

* `docs/INPUT_SCHEMA.md` (top-level table): `_sources` is **required**; it may be `{}` *only* when no
  leaf claims an approval basis.
* `regufin/validate/checks.py:430` refuses a missing `_sources` (`BLK-14`), and
  `checks.py:1318` refuses a route whose `package_price_hkd`, `intake_date` and
  `promised_completion_date` leaves carry no pointer (`M-BLK-12`).
* `docs/LIMITATIONS.md` §1: "The tag is required … and `test-only:` is the only honest one for a
  synthetic example" — the alternative, `human:<name>`, would be a false claim of human approval.

So the example ships both shapes:

| file | what it is | what the validator does |
|---|---|---|
| `spec.json` | the brief taken literally: no `_sources`, no confirmation identity, no `test-only:` | **refuses** it: `BLK-01` (`/confirmed_at`), `BLK-01` (`/confirmed_by`) and `BLK-14` (`/_sources`) |
| `spec-conformant.json` | the **same business data** plus only the two mandatory objects, hash re-stamped | accepts it, with non-blocking warnings |

The business content of the two files is identical; the only added keys are `confirmed_at`,
`confirmed_by` and `_sources` (and the `content_hash` they force). The authoring script that produced
both files — kept outside this package, in the verifier's own workspace — asserts that difference
mechanically and prints the key-level diff.

## Commands (run from the package root)

```bash
# 1. the brief taken literally: expected to be REFUSED (non-zero exit)
python3 scripts/validate_input.py examples/case-02/spec.json

# 2. the conformant form: expected ACCEPTED (exit 0), with warnings
python3 scripts/validate_input.py examples/case-02/spec-conformant.json

# 3. solve (needs coptpy + a COPT licence)
python3 scripts/solve.py examples/case-02/spec-conformant.json --threads 1 --time-limit 60 --out result.json

# 4. independent verification by the packaged checker
python3 scripts/verify_result.py examples/case-02/spec-conformant.json result.json

# 5. the three financial lines
python3 scripts/summarise.py result.json --markdown
```

`expected/` holds the captured stdout/stderr and exit codes of an actual run in a clean copy of this
package (`validate-literal.out`, `validate.out`, `solve.out`, `verify.out`, `summary.md`, `result.json`,
plus `run.out`, the whole transcript with every exit code).

## How this differs from the Phase 4 cases A–E

| | A–E (phase 4) | case-02 |
|---|---|---|
| horizon | all single-day (2026‑12‑01) | 3 days; the window must contain every deadline (M4) |
| employees | 1 (A, C, D, E), 2 (B) | 3, one of them `authorised: false` |
| unavailability | none anywhere | E1 cannot work 03‑03 (M2b: enforced, cost-neutral) |
| outsourcing | permitted on paper, never required | **required** by capacity (M3: one extra hour of capacity removes 820.00) |
| budget | 0.00 (D) or 1500.00, never tight | 1300.00 = the optimum, and 1299.99 is infeasible (M5a) |
| tasks | 2–3 | 4 |
| authorisation | always true | decides the answer: 1300.00 versus an invalid 1220.00 (M1) |

The packaged example `case-01` is one day, one employee, two in-house tasks, no outsourcing, budget
1500.00 against an optimum of 400.00 (slack 1100.00). case-02 shares none of those properties.
