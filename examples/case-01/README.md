# Example case-01 — one day, one employee, two packages

**This is a synthetic example.** No client, no real filing, no real person, no human approval. It exists
to be hand-checkable and to exercise the four scripts end to end.

## The data

| item | value |
|---|---|
| planning window | 2026-12-01 to 2026-12-01 (one working day) |
| employee `E1` | 8 h regular, 2 h overtime cap, 200 HKD/h overtime, salary 20 000 HKD/period, authorised, eligible for `TA` and `TB` |
| package `TA` | 6.0 h, ready and due 2026-12-01 |
| package `TB` | 4.0 h, ready and due 2026-12-01 |
| outsourcing | not permitted for either package (`routes: []`) |
| approved budget | 1 500 HKD |
| statutory filing fees | not supplied — deliberately, so the summary shows the UNCHECKED path |

## Hand check

10 h of work against 8 h of regular capacity ⇒ 2 h of overtime, unavoidable and admissible (cap 2 h):

    Z = 2 h × 200 HKD/h = 400.00 HKD     outsourcing = 0.00

Committed salary 20 000.00 and the statutory fee are **not** in Z. With no fee supplied, the fee line
reads UNCHECKED — never 0.

## Run it

```bash
python3 scripts/validate_input.py examples/case-01/spec.json
python3 scripts/solve.py examples/case-01/spec.json --threads 1 --time-limit 60 --out examples/case-01/expected/result.json
python3 scripts/verify_result.py examples/case-01/spec.json examples/case-01/expected/result.json
python3 scripts/summarise.py examples/case-01/expected/result.json --markdown
```

## Why `spec.json` looks the way it does

* `status: "confirmed"` with a real `content_hash`, `confirmed_at` and `confirmed_by`: the validator
  refuses `draft` (unconfirmed input is not processed) and refuses a `confirmed` document without those
  three fields. So a *runnable* example must be stamped. The tag used is
  `test-only:synthetic-example-01`, and the validator itself warns it is not a human approval. The digest
  is the SHA-256 of the canonical document with `content_hash` removed; it was computed, not invented, and
  the adapter re-checks it (`HASH_MISMATCH` if you edit the file).
* `_sources: {}` — present because the schema requires the object, empty because this example claims no
  approval basis. Nothing is being asserted about provenance here.
* `outsourcing.permitted: false` with empty `routes`: a permitted route would need a recorded basis in
  `_sources`, and this example deliberately carries no provenance entries.
* `statutory_deadline_date` is absent, so the validator prints a non-blocking `DEF-02` disclosure that the
  statutory basis is UNCHECKED and the supplied `deadline_date` is used as the firm's operative deadline.

## Expected artefacts

| file | what it is |
|---|---|
| `expected/result.json` | the solver's result document, as produced by `scripts/solve.py` |
| `expected/summary.md` | the three-line cost summary (`scripts/summarise.py --markdown`) |
| `expected/run.out` | the four commands above, captured verbatim with their exit codes (COPT banner included) |

`expected/run.out` shows `exit=0` four times and `VERIFICATION: PASS` with all 12 checks run.
