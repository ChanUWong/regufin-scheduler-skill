---
name: regufin-scheduler
description: Cost-optimal scheduling of Hong Kong company-secretarial preparation packages (Form NAR1 annual returns) under deadlines, staff capacity, eligibility, approved budget and approved outsourcing routes — with an independent verifier that re-derives the schedule and the incremental cost. Use when asked to schedule preparation tasks, to minimise overtime plus outsourcing cost (with optional route surcharge, task-level price override and internal processing rate), to check a proposed schedule for constraint or cost errors, or to report a three-line cost summary that keeps committed salaries and statutory fees out of the optimisation objective.
---

# ReguFin Scheduler

Turn one *scheduling specification* (JSON) into a cost-minimal schedule, then verify that schedule
independently. The optimiser and the checker share no code: the checker re-derives dates, load,
overtime and cost from the specification and compares them with what the solver reported.

## What it optimises

    Z = incremental overtime cost + approved outsourcing cost + route surcharge + internal processing cost

The last two terms are optional leaves of the specification and are **exactly 0 when the document does
not state them**, so a specification that names neither costs the same as before they existed:

* `routes[].surcharge_hkd` — charged only when that route is the one selected;
* `tasks[].outsourcing.price_override_hkd` — **replaces** the selected route's list price, never added to it;
* `tasks[].internal_cost_per_hour_hkd` — prices a task's own processing at `rate × duration_hours`,
  charged only when the task is done in house.

A present but malformed leaf (negative, not 2 dp, or not a number) is refused by the validator with
`M-BLK-17` before the model sees it.

"Committed salaries" and "fixed statutory filing fees" are **reported separately and are never part
of Z**. Nothing here is presented as a saving created by scheduling.

Hard constraints, none of which may be relaxed to reduce cost: every package prepared exactly once;
deadlines met; required documents ready before work starts; staff capacity respected; eligibility and
authorisation respected; approved budget respected; mandatory deadlines never relaxed. One package =
one employee, one working day (regular + permitted overtime), or outsourced as one approved package
— never split.

## Install

    # nothing to install for validation, verification, summarising or the tests: standard library only
    python3 -m unittest discover -s tests -v

Only `scripts/solve.py` needs COPT. `coptpy` is **not on PyPI** and is proprietary: obtain the wheel
and a licence from Cardinal Operations and install the wheel into the interpreter you use —
`docs/COPT_SETUP.md`. No COPT binary, licence file or key is distributed with this package.

## Use it

From the skill root (any working directory works — all paths resolve relative to the skill):

    # 1. validate the input; refusals name the field path and the rule
    python3 scripts/validate_input.py examples/case-A/spec.json

    # 2. solve (needs COPT + a licence)
    python3 scripts/solve.py examples/case-A/spec.json --threads 1 --time-limit 60 --out result.json

    # 3. verify the result independently: PASS / FAIL / UNCHECKED
    python3 scripts/verify_result.py examples/case-A/spec.json result.json

    # 4. three-line cost summary (Z / committed salaries / fixed statutory fees)
    python3 scripts/summarise.py result.json
    python3 scripts/summarise.py result.json --markdown

Expected output for the walkthrough is in `examples/case-A/expected/`:
`result.json`, `summary.md`, and `run.out` (the four commands captured verbatim, with exit codes).

Four cases ship, and they are the four cases the ReguFin-Agent final report evaluates:

| case | demonstrates | measured |
|---|---|---|
| `examples/case-A/` | basic financial/scheduling correctness under overtime | `Z = 400.00`, `PASS` 12/12 |
| `examples/case-B/` | limited regular capacity, different overtime rates | `Z = 400.00`, `PASS` 12/12 |
| `examples/case-C/` | two packages competing for one employee (global vs sequential) | `Z = 500.00`, `PASS` 12/12 |
| `examples/case-D/` | zero approved incremental budget → infeasibility | exit 3 `INFEASIBLE_PROVEN`, no schedule, checker `UNCHECKED` |

`case-D` is a negative control, not a failure: there is no schedule to verify, so 11 checks do not run and
no `PASS` is claimed. Read `examples/case-D/README.md` before quoting anything from it.

## Read the exit codes, not the prose

`scripts/solve.py`

| code | meaning |
|---|---|
| 0 | a schedule exists (`OPTIMAL_PROVEN` or `FEASIBLE_NOT_PROVEN`) |
| 2 | the adapter refused the document; no model was built |
| 3 | `INFEASIBLE_PROVEN` — the solver asserts the feasible set is empty |
| 4 | `TIME_LIMIT_NO_SOLUTION` — unresolved, **not** infeasible |
| 5 | `NO_INCUMBENT_OTHER` — unresolved, named technical cause |
| 9 | COPT/coptpy unavailable (see `docs/COPT_SETUP.md`) |

`scripts/verify_result.py`: `0` PASS, `1` FAIL, `4` UNCHECKED, `2` unreadable input.
UNCHECKED means "nothing failed, but at least one check could not run" — it is never reported as PASS.
`objective_value`, `best_bound` and the gaps are the **solver's self-reported** measurements; the
independent figure is the one the checker recomputes.

## Specification input

Required fields, ranges and the field-by-field contract: `docs/INPUT_SCHEMA.md`. The walkthrough document
is `examples/case-A/spec.json`. Two things bite:

* `status` must be `"confirmed"`, and a confirmed document must carry a 64-hex `content_hash`,
  a `confirmed_at` and a tagged `confirmed_by` (`human:<name>` or `test-only:<label>`). **This skill has
  no confirmation gate**: the tag is a document-level statement, nothing more. See
  `docs/LIMITATIONS.md`.
* `_sources` is a required object of JSON pointers. Any `outsourcing.permitted = true` route needs a
  recorded approval basis there, or it is excluded (adapter layer, `M-BLK-14` warning) or refused
  (code layer, `SPEC_RELAXES_CONSTRAINT`).

## Layout

    SKILL.md README.md LICENSE ATTRIBUTION.md requirements.txt .gitignore
    scripts/    validate_input.py  solve.py  verify_result.py  summarise.py
    regufin/    vendored core: spec/ validate/ verify/ model/ baseline/   (no LLM, no runtime)
    examples/   case-A/ case-B/ case-C/ case-D/   (each: spec.json README.md expected/{result.json,summary.md,run.out})
    tests/      offline tests: validation, checker mutations, cost separation, packaging
    docs/       INPUT_SCHEMA.md  LIMITATIONS.md  COPT_SETUP.md

## Tests

    python3 -m unittest discover -s tests -v      # 43 tests, no COPT, no network

## Limits, stated up front

No natural-language extraction, no production compliance automation, no dynamic constraint
generation, and no confirmation gate. Full list: `docs/LIMITATIONS.md`.
