# ReguFin Scheduler

A self-contained, portable slice of the ReguFin-Agent project: the non-LLM core that takes a
**scheduling specification** for Hong Kong company-secretarial preparation work (Form NAR1 annual
returns for local private companies with share capital) and

1. **validates** it (required fields, ranges, calendar, `_sources` coverage), giving a field path and a
   rule id for every refusal;
2. **solves** it to cost optimality with COPT —
   `Z = incremental overtime + approved outsourcing + route surcharge + internal processing`
   (the last two are optional leaves that are exactly 0 when the document does not state them);
3. **verifies** the result independently (a checker that shares no code with the solver and re-derives
   dates, load, overtime attribution and cost, exact Decimal arithmetic);
4. **summarises** the money in three lines that never merge: Z, committed salaries, fixed statutory
   filing fees.

It is packaging work, not a new product: the mathematical and financial definitions are the upstream
project's, unmodified (see `ATTRIBUTION.md`).

## Built on openJiuwen

Developed and executed with **WorkSwarm / JiuwenSwarm**, the multi-agent platform used in the
course: https://github.com/openJiuwen-ai

## Quickstart

```bash
# stdlib only — no COPT needed
python3 scripts/validate_input.py examples/case-A/spec.json
python3 -m unittest discover -s tests -v

# needs coptpy and a COPT licence (docs/COPT_SETUP.md)
python3 scripts/solve.py examples/case-A/spec.json --threads 1 --time-limit 60 --out result.json
python3 scripts/verify_result.py examples/case-A/spec.json result.json
python3 scripts/summarise.py result.json --markdown
```

Expected artefacts for the walkthrough case live in `examples/case-A/expected/`.

## What the examples show

The four shipped cases are the four cases the ReguFin-Agent final report evaluates. They are the same
specifications, byte for byte; the figures below are what *this* repository measures on them.

| case | what it demonstrates (the report's own framing) | measured |
|---|---|---|
| `examples/case-A/` | basic financial/scheduling correctness under overtime | `OPTIMAL_PROVEN`, **Z = 400.00** (overtime 400.00 + outsourcing 0.00), checker `PASS` 12/12 |
| `examples/case-B/` | limited regular capacity, different overtime rates | `OPTIMAL_PROVEN`, **Z = 400.00** (overtime 400.00, all of it on the 100.00/h employee), checker `PASS` 12/12 |
| `examples/case-C/` | two packages competing for one employee (global vs sequential) | `OPTIMAL_PROVEN`, **Z = 500.00** (outsource the 10 h package, keep the 6 h one in house), checker `PASS` 12/12 |
| `examples/case-D/` | zero approved incremental budget → infeasibility | **`INFEASIBLE_PROVEN`, exit 3, no schedule**; checker `UNCHECKED` (`INFEASIBILITY_CORROBORATED`), 11 checks not run |

`case-A` is the tutorial walkthrough: one day, one employee, two packages, 10 h of work against 8 h of
regular capacity, 2 h of permitted overtime at 200 HKD/h, and two approved outsourcing routes (700.00 and
450.00) that are both dearer than the 400.00 of overtime. The optimum is therefore 400.00, nothing is
outsourced, the independent checker re-derives it and passes all 12 checks, and the summary prints
`Z 400.00 = overtime 400.00 + outsourcing 0.00`, with committed salary 20 000.00 and fixed statutory fees
**UNCHECKED** (no fee supplied — never totalled as 0).

None of the four cases states a surcharge, a price override or an internal processing rate, so those two
optional terms are 0.00 by construction here; they are specified in `docs/INPUT_SCHEMA.md` and exercised
by `tests/test_optional_cost_leaves.py`.

## Honesty statements

* The examples are **synthetic**. No client data, no real filing, no real person.
* They carry **no human approval**. The upstream validator requires a *tagged* identity on a confirmed
  document, so each case is stamped `test-only:...` (`test-only:synthetic reference case rc-1` for
  `case-A`, `test-only:phase4-B`, `-C`, `-D` for the rest) and the validator itself warns, verbatim, that
  this "is a synthetic confirmation, not a human approval". This skill ships **no confirmation gate** at
  all: the tag prohibits a reader from treating it as an approval, and nothing more. See
  `docs/LIMITATIONS.md` §1.
* `_sources` is a required schema object, and a provenance claim only where it is filled in: `case-A`,
  `case-C` and `case-D` record a basis for each approved outsourcing route (without it the route could not
  be used at all), while `case-B` permits no route and ships `_sources: {}`.
* All figures in `examples/case-*/expected/` come from an actual run of this repository's own scripts;
  `run.out` is the captured output of the four commands, COPT banner included, with every exit code.
* `case-D` has **no schedule** and its checker run is `UNCHECKED`, not `PASS`. Exit code 3
  (`INFEASIBLE_PROVEN`) is the recorded answer for that case, not a failed run.

## Requirements

* Python 3.8+ (developed on 3.9).
* `coptpy` + a COPT licence, **only** for `scripts/solve.py`. Not distributed here; see
  `docs/COPT_SETUP.md`.
* Everything else is standard library.

## Licence

MIT (`LICENSE`). COPT is proprietary, is not distributed here, and is not covered by that licence.

## Where things are

| path | what |
|---|---|
| `SKILL.md` | usage-oriented skill description (commands, exit codes) |
| `regufin/` | vendored non-LLM core: `spec/`, `validate/`, `verify/`, `model/`, `baseline/` |
| `scripts/` | four entry points (validate, solve, verify, summarise) |
| `examples/case-A/` | the walkthrough case: overtime against two approved routes, `Z = 400.00` |
| `examples/case-B/` | limited regular capacity on two employees with different overtime rates, `Z = 400.00` |
| `examples/case-C/` | two packages competing for one employee's day, global optimum `Z = 500.00` |
| `examples/case-D/` | zero approved incremental budget: `INFEASIBLE_PROVEN`, exit 3, no schedule |
| `tests/` | 43 offline tests (validation, optional cost leaves, checker mutations, cost separation, portability) |
| `docs/` | input schema, limitations, COPT setup |
