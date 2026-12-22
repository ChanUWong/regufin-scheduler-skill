---
name: regufin-scheduler
description: Cost-optimal scheduling of Hong Kong company-secretarial preparation packages (Form NAR1 annual returns) under deadlines, staff capacity, eligibility, approved budget and approved outsourcing routes — with an independent verifier that re-derives the schedule and the incremental cost. Use when asked to schedule preparation tasks, to minimise overtime plus outsourcing cost (with optional route surcharge, task-level price override and internal processing rate), to check a proposed schedule for constraint or cost errors, or to report a three-line cost summary that keeps committed salaries and statutory fees out of the optimisation objective.
---

# ReguFin Scheduler

Turn one *scheduling specification* (JSON) into a cost-minimal schedule, then verify that schedule
independently. The optimiser and the checker share no code: the checker re-derives dates, load,
overtime and cost from the specification and compares them with what the solver reported.

**Release v1.1.0.** 160 tests pass with COPT, 154 without it (6 stated skips); the five benchmark cases are
unchanged: A 400.00, B 400.00, C 500.00, D `INFEASIBLE_PROVEN`, E 980.00.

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

Only `scripts/solve.py` needs COPT. `coptpy` **is on public PyPI**, so the solver install is
`python3 -m pip install "coptpy==8.0.7"` — pinned to the version verified here — but COPT is
proprietary and solving needs a licence from Cardinal Operations; no COPT binary, licence file or key
is distributed with this package. Installing `coptpy` alone does not give you a licence. Note that
8.0.7 is published as binary wheels only (no source distribution), so the platform needs a matching
wheel. Details: `docs/COPT_SETUP.md`.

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

Confirmation is a step of its own, and it happens **outside** the skill: `scripts/confirm_spec.py` records the
decision a person made, it does not make or authenticate one. `confirmed_by` must be tagged `human:<name>` (a
person confirmed it) or `test-only:<label>` (a synthetic fixture); a run never presents the second as the
first, and the validator warns whenever it sees one. A first-time walkthrough from template to independent
check, with every command and its real output, is in `docs/TUTORIAL.md`.

## What PASS covers, and what it does not

The verifier prints three coverage lines on every run, because a verdict word alone cannot say what was
examined:

* **company deadlines** — verified: every scheduled date is compared with the task's confirmed deadline;
* **operational and financial constraints** — verified: assignment, readiness, capacity, overtime caps,
  budget, outsourcing routes, cost arithmetic, atomicity;
* **statutory deadlines** — checked only where the specification supplies a `statutory_deadline_date`. Where
  it does not, the output says `statutory deadlines : NOT CHECKED` and names each task, and the JSON verdict
  carries the same list as `statutory_deadlines: {state, checked, unchecked, breached, detail}`.

A missing statutory date is never invented, never turned into a silent `PASS`, and never reported as
infeasibility: it is valid input with a disclosure (`tests/test_statutory_deadlines.py`).

**Required of every final user-facing response.** When a verdict's `statutory_deadlines.unchecked` is not
empty, the response *must* state it: how many statutory deadlines were not checked, and which tasks they
belong to — copy the verifier's own line, for example `statutory deadlines : NOT CHECKED — 2 of 2 task(s)
supply no statutory_deadline_date (TA, TB)`. Reporting `PASS` without that sentence is a defect, not a matter
of tone: it leaves the reader to infer statutory compliance that was never checked. The same applies when
summarising a saved run, quoting `--json` output, or reporting a schedule for a client — and the sentence is
owed even when nothing failed and every other check ran.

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

## Template input (a readable alternative to writing JSON)

`templates/A.template.txt` … `templates/E.template.txt` compile **deterministically** into the same
specification documents the JSON path consumes — no model, no network, standard library only. JSON input
is unchanged and still supported; the two paths ship side by side.

    # one command for all five cases: compile -> validate -> confirm -> solve -> verify -> summarise
    python3 run_five_templates.py --repo . --out <fresh directory>

    # one case, by hand (the first two lines need no COPT)
    python3 -m regufin.template templates/A.template.txt --out A.json
    python3 scripts/validate_input.py A.json

Grammar, in full — one `key = value` per line, `#` starts a comment:

| form | meaning |
|---|---|
| `[batch]` `[planning_window]` `[calendar]` `[budget]` | single sections, at most one each |
| `[employee]` `[task]` `[route]` | repeatable; a `[route]` names its task with `task = <task_id>` |
| `key = value` | a list key may be written `key =` for the empty list |
| `[source:NAME]` … `[provenance]` | a citation and the pointers that cite it (omit them and the document carries `_sources: {}`) |

Key-by-key reference: `templates/KEYS.md`. A refusal is a result, not a half-written file: exit 2, a
`file:line`, and the JSON Pointer the missing value would have occupied.

| template | measured |
|---|---|
| `A` | `Z = 400.00` (overtime 400.00) |
| `B` | `Z = 400.00` (overtime 400.00) |
| `C` | `Z = 500.00` (outsourcing 500.00) |
| `D` | exit 3 `INFEASIBLE_PROVEN`, no schedule, checker `UNCHECKED` — a negative control, not a failure |
| `E` | `Z = 980.00 = 100.00 + 600.00 + 50.00 + 230.00` |

A template emits `status: "draft"` only: no `confirmed_by`, no `confirmed_at`, no `content_hash`. Confirming
is a separate step (status → `confirmed_by` → `confirmed_at` → `content_hash` last, over the final bytes),
which is why `validate_document` refuses a freshly compiled draft for `BLK-01`/`M-BLK-09` and for nothing
else. `run_five_templates.py` does that step deterministically and prints every case's exit code.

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
    regufin/    vendored core: spec/ validate/ verify/ model/ baseline/ template/   (no LLM, no runtime)
    templates/  A-E templates (`.template.txt`) + KEYS.md, the key reference
    run_five_templates.py   the same five cases, from templates, in one command
    examples/   case-A/ case-B/ case-C/ case-D/   (each: spec.json README.md expected/{result.json,summary.md,run.out})
    tests/      offline tests: validation, checker mutations, cost separation, the weekly overtime cap
                (through both gates), the outsourced completion day, four-term infeasibility billing,
                partial statutory fees, template compilation, packaging
    docs/       INPUT_SCHEMA.md  LIMITATIONS.md  COPT_SETUP.md

## Tests

    python3 -m unittest discover -s tests -v      # 160 tests, rc 0, no COPT, no network
                                                  # without coptpy: OK (skipped=6), stated not hidden

The 5 that need `coptpy` live in `PartialStatutoryFees` (they call `regufin.model.optimizer`, which imports
it); the other 93 run everywhere. The skip is reported by the runner, never counted as a pass.

## Limits, stated up front

No natural-language extraction, no production compliance automation, no dynamic constraint
generation, and no confirmation gate. Full list: `docs/LIMITATIONS.md`.
