# Example case-A — basic financial/scheduling correctness under overtime

**This is a synthetic case.** No client, no real filing, no real person, no human approval. It is one of
the four cases the ReguFin-Agent final report evaluates, and it is the walkthrough used by `README.md` and
`SKILL.md`, because it is the smallest of the four that still exercises all four scripts end to end.

## What the case demonstrates

The report states this case's purpose as *basic financial/scheduling correctness under overtime*: the
cheapest admissible plan is found by comparing permitted overtime against two approved outsourcing
quotations on the same day, and the independent checker re-derives both the schedule and the money.

## The data

| item | value |
|---|---|
| planning window | 2026-12-01 to 2026-12-01 (one working day) |
| employee `E1` | 8 h regular, 2 h overtime cap, 200.00 HKD/h overtime, salary 20 000.00, authorised, eligible for `TA` and `TB` |
| package `TA` | 6.0 h, ready and due 2026-12-01; outsourcing permitted, route `R-A1` at **700.00** per package |
| package `TB` | 4.0 h, ready and due 2026-12-01; outsourcing permitted, route `R-B1` at **450.00** per package |
| approved budget | 1 500.00 HKD |
| statutory filing fees | not supplied — deliberately, so the summary shows the UNCHECKED path |

## Hand check

10.0 h of work against 8.0 h of regular capacity ⇒ 2.0 h must be overtime, within the 2 h cap:

    2.0 h x 200.00 = 400.00 HKD

Both approved routes are strictly more expensive (700.00 and 450.00 > 400.00), so nothing is outsourced:

    Z = overtime 400.00 + outsourcing 0.00 + surcharge 0.00 + internal 0.00 = 400.00     residual 1 100.00

Committed salary 20 000.00 and the statutory fee are **not** in Z. With no fee supplied, the fee line
reads UNCHECKED — never 0.

## Run it

```bash
python3 scripts/validate_input.py examples/case-A/spec.json
python3 scripts/solve.py examples/case-A/spec.json --threads 1 --time-limit 60 --out examples/case-A/expected/result.json
python3 scripts/verify_result.py examples/case-A/spec.json examples/case-A/expected/result.json
python3 scripts/summarise.py examples/case-A/expected/result.json --markdown
```

## Why `spec.json` looks the way it does

* `spec.json` is byte-identical to the specification the report evaluates (SHA-256
  `7cdcdaba2091a745faf35225d60761c550d7fb59baf9bdb0c1a5c33de6c586cb`). It was copied, not retyped.
* `status: "confirmed"` with a `content_hash`, `confirmed_at` and tagged `confirmed_by`: the validator
  refuses `draft`, and refuses a confirmed document without those three fields. The tag is
  `test-only:synthetic reference case rc-1`, and the validator itself warns, verbatim, that this "is a
  synthetic confirmation, not a human approval". This skill ships **no confirmation gate**; the tag is a
  document-level statement and nothing more. See `docs/LIMITATIONS.md` §1.
* `_sources` is **not** empty here: every approved outsourcing route carries a recorded basis
  (`kind: instruction`, `verification: verified`) at the exact JSON pointer it governs. Remove one and the
  route can no longer be used — that behaviour is asserted in `tests/test_example_validation.py`.
* `statutory_deadline_date` is absent, so the validator prints a non-blocking `DEF-02` disclosure that the
  statutory basis is UNCHECKED and the supplied `deadline_date` is used as the firm's operative deadline.

## Expected artefacts

| file | what it is |
|---|---|
| `expected/result.json` | the solver's result document, as produced by `scripts/solve.py` |
| `expected/summary.md` | the three-line cost summary (`scripts/summarise.py --markdown`) |
| `expected/run.out` | the four commands above, captured verbatim with their exit codes (COPT banner included) |

Measured, from `expected/result.json`: `status = OPTIMAL_PROVEN`, `objective Z = 400.00` =
overtime 400.00 + outsourcing 0.00 + surcharge 0.00 + internal 0.00, `gap_relative = 0.0`, schedule
`TA in_house E1 day 1 (6.0 h, no overtime)` and `TB in_house E1 day 1 (4.0 h, 2.0 h overtime)`,
budget 1 500.00 / residual 1 100.00. `expected/run.out` shows `exit=0` four times and
`VERIFICATION: PASS` with all 12 checks run and none unchecked.
