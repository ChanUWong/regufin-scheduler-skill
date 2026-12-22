# ReguFin Scheduler

## Start here: case C, and the HK$150 the optimiser finds

**What you provide.** One confirmed scheduling specification: one employee with 8 h of regular capacity and
2 h of permitted overtime at 200.00 HKD/h, an approved incremental budget of 1 500.00 HKD, two preparation
packages both due on 2026-12-01 (TA = 10 h, TB = 6 h), and one approved outsourcing quote per package
(TA 500.00, TB 250.00).

**What you get back.** A schedule, its cost, and an independent check of both. The two packages compete for
the same ten hours of capacity, so something has to leave the office:

| plan | TA (10 h package) | TB (6 h package) | incremental cost |
|---|---|---|---|
| deadline-first, in-house first (`edf.json`) | in house: 8 h regular + 2 h overtime = 400.00 | outsourced: 250.00 | **650.00** |
| cost-optimal (`copt.json`) | outsourced: 500.00 | in house: 6 h regular, no overtime | **500.00** |

That is the outsourcing decision this case turns on. Overtime on the 10-hour package (2 h x 200.00 = 400.00)
plus a 250.00 package costs 650.00; buying the 500.00 package instead and using the freed capacity for the
6-hour one costs 500.00. So the optimiser outsources the *longer* package and keeps the shorter one in house
— the counter-intuitive move, and the reason a baseline that fills the day in deadline order misses it. The
reduction is 150.00 of 650.00, **23.08 %** on this case (150.00 / 650.00 = 23.0769 %). Both rows are
measured, not asserted: `benchmark-five-cases/C/edf.json` (`FEASIBLE_NOT_PROVEN`, Z = 650.00) and
`benchmark-five-cases/C/copt.json` (`OPTIMAL_PROVEN`, Z = 500.00).

**One limitation, up front.** Neither package in case C carries a statutory filing date, so the checker
prints `PASS` for everything it can compare and, on its own line, `statutory deadlines : NOT CHECKED` naming
both tasks. It never invents a date, and it never calls the missing date an infeasibility — see
[Statutory deadlines: what PASS does and does not mean](#statutory-deadlines-what-pass-does-and-does-not-mean).

### Verify the saved case C schedule yourself — no COPT, no licence

The checker is a separate implementation that imports neither `coptpy` nor the solver, so a saved schedule
can be re-checked on a machine where COPT is not installed at all:

```bash
python3 scripts/verify_result.py benchmark-five-cases/C/spec.json benchmark-five-cases/C/copt.json
```

Exit code 0 and this output (abridged to the lines that matter):

```text
VERIFICATION: PASS
  statutory deadlines : NOT CHECKED — 2 of 2 task(s) supply no statutory_deadline_date (TA, TB): their statutory deadlines were not checked
      - task TA: statutory deadline not checked — the specification supplies no statutory_deadline_date
      - task TB: statutory deadline not checked — the specification supplies no statutory_deadline_date
  verified            : company deadlines (verified)
  verified            : operational and financial constraints (A, C, D, E, F, G, ATOMICITY, TIGHTNESS, COST, STATUS)
  not verified        : statutory deadlines (H statutory leg)
  checker verdict  : PASS
  checks run       : ATOMICITY, A, B, C, H, E, D, F, COST, G, TIGHTNESS, STATUS
  checks unchecked : (none)
  failures         : none
```

Add `--json` for the same verdict as a machine-readable record (it carries the `statutory_deadlines` block
verbatim). A first-time walkthrough that starts from a template and ends at this command is in
[`docs/TUTORIAL.md`](docs/TUTORIAL.md).

A self-contained, portable slice of the ReguFin-Agent project: the non-LLM core that takes a
**scheduling specification** for company-secretarial preparation work (Form NAR1 annual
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

## Release

**v1.1.0** is the community-review release of this package. v1.0.0 and v1.0.1 remain as published, and no
history was rewritten to produce this one.

* **Case C leads the documentation**, including the outsourcing decision it turns on: 650.00 for the
  deadline-first plan, 500.00 for the cost-optimal one, a 23.08 % reduction on this case, both figures read
  from the saved runs rather than asserted.
* **Statutory deadlines are disclosed, never invented.** The verifier prints `statutory deadlines :
  NOT CHECKED` naming every task whose specification supplies no `statutory_deadline_date`, and the JSON
  verdict carries the same list as `statutory_deadlines`. `PASS` keeps its meaning — nothing refuted — and
  now always travels with the statement of what could not be checked.
* **Confirmation is recorded, not authenticated.** `scripts/confirm_spec.py` records the decision a person
  made outside the skill, requires a tagged identity (`human:` or `test-only:`), and says on every run that
  it does not verify who confirmed the document. `docs/TUTORIAL.md` walks the whole path from a template to
  an independent check.
* 160 tests pass with COPT; 154 pass without it, with 6 intentional skips, stated never hidden.
* The five benchmark cases are unchanged: A 400.00, B 400.00, C 500.00, D `INFEASIBLE_PROVEN` (checker
  `UNCHECKED`, as a proof of infeasibility must be), E 980.00 = 100.00 + 600.00 + 50.00 + 230.00.
* `Z`, the model, the schema, the verdict vocabulary and the exit codes are the same as in v1.0.1; the
  additions are a disclosure field, a few output lines, one script and 19 tests.

## Where to get it, and the one prompt to paste

* **Source:** <https://github.com/ChanUWong/regufin-scheduler-skill> (branch `main`).
* **Download:** the repository tree itself — the skill *is* the folder, `SKILL.md` at its root, folder name
  `regufin-scheduler` matching the `name:` field. Releases and release notes:
  <https://github.com/ChanUWong/regufin-scheduler-skill/releases>.
* **Requirements and cost:** Python 3.8+; nothing to install for validating, verifying, summarising or the
  tests. `coptpy` + a COPT licence is needed **only** to solve (`docs/COPT_SETUP.md`); the licence comes from
  Cardinal Operations and is not distributed here. No paid API is called anywhere in this package.

In WorkSwarm (or any agent that loads a skill folder), install the `regufin-scheduler` folder from the Skills
panel, enable it, and paste one of these:

```text
Verify benchmark-five-cases/C/copt.json against benchmark-five-cases/C/spec.json, and tell me which
deadlines were checked and which were not.
```

```text
Run the case C walkthrough in docs/TUTORIAL.md from templates/C.template.txt, stop at the draft, and show me
what still needs a human confirmation.
```

Sample files to attach or point at, all inside the folder: `templates/C.template.txt` (readable input),
`benchmark-five-cases/C/spec.json` (the compiled, confirmed document), `benchmark-five-cases/C/copt.json`
(the saved schedule to check). An offline demo needs no installer and no licence:

```bash
python3 scripts/verify_result.py benchmark-five-cases/C/spec.json benchmark-five-cases/C/copt.json
```

## Built on openJiuwen

Developed and executed with **WorkSwarm / JiuwenSwarm**, the multi-agent platform used in the
course: https://github.com/openJiuwen-ai

## Quickstart

```bash
# stdlib only — no COPT needed. 160 tests; without coptpy the runner prints OK (skipped=6): 5 statutory-fee
# tests that import regufin.model.optimizer (which imports coptpy) and the fractional-hour round trip, which
# solves. Skips are stated, never counted as passes.
python3 scripts/validate_input.py examples/case-A/spec.json
python3 -m unittest discover -s tests -v

# needs coptpy and a COPT licence (docs/COPT_SETUP.md)
python3 scripts/solve.py examples/case-A/spec.json --threads 1 --time-limit 60 --out result.json
python3 scripts/verify_result.py examples/case-A/spec.json result.json
python3 scripts/summarise.py result.json --markdown
```

Expected artefacts for the walkthrough case live in `examples/case-A/expected/`.

The same chain also runs from a **template** instead of a JSON file — a line-oriented input that compiles
deterministically into exactly the document above (see *Template input* below):

```bash
# stdlib only — compile one template, and run all five end to end (the run needs COPT)
python3 -m regufin.template templates/A.template.txt --out A.json
python3 run_five_templates.py --repo . --out <fresh directory>
```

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

None of the four `examples/` cases states a surcharge, a price override or an internal processing rate, so
those two optional terms are 0.00 by construction there; they are specified in `docs/INPUT_SCHEMA.md`,
exercised by `tests/test_optional_cost_leaves.py`, and demonstrated on a solved case by
`benchmark-five-cases/E/` (see below).

## Statutory deadlines: what PASS does and does not mean

`PASS` is a statement about the record that was checked, and it is printed next to a statement of what could
not be. The verifier keeps three kinds of coverage apart, and prints all three every time:

| group | what it means | where it comes from |
|---|---|---|
| company deadlines — **verified** | every scheduled date is compared with the confirmed `deadline_date` of its task, and the schedule's own deadline assertion is compared with the confirmed one | check `B` and the deadline leg of `H` |
| operational and financial constraints — **verified** | assignment, readiness, daily capacity, overtime caps, budget, outsourcing route approval, cost arithmetic and atomicity | checks `A`, `C`, `D`, `E`, `F`, `G`, `COST`, `TIGHTNESS`, `ATOMICITY`, `STATUS` |
| statutory deadlines — **checked, or explicitly not checked** | the confirmed deadline may not sit after a `statutory_deadline_date`; where the specification supplies no such date there is nothing to compare | the statutory leg of `H` |

Case A is the standing example: both of its tasks carry a confirmed deadline and neither carries a statutory
date, so the verdict is `PASS` and the output says

```text
VERIFICATION: PASS
  statutory deadlines : NOT CHECKED — 2 of 2 task(s) supply no statutory_deadline_date (TA, TB): their statutory deadlines were not checked
      - task TA: statutory deadline not checked — the specification supplies no statutory_deadline_date
      - task TB: statutory deadline not checked — the specification supplies no statutory_deadline_date
```

The same list is in the JSON verdict as `statutory_deadlines` (`state`, `checked`, `unchecked`, `breached`,
`detail`), so a caller cannot consume the verdict word without having the disclosure available. Three things
the skill will never do with a missing statutory date:

* **never fabricate one** — no date is derived from an incorporation anniversary or a "typical" filing
  period: this schema has no such field, and guessing would turn an unknown into an assertion;
* **never convert it into a silent PASS** — the disclosure is printed whether or not anything failed, and
  `state` is `NOT_CHECKED` or `PARTIALLY_CHECKED` (never `CHECKED`) whenever a task has no statutory date;
* **never reclassify it as infeasibility** — a missing date is valid input (D-024.1), so it cannot produce
  `INFEASIBLE_PROVEN`, `INFEASIBILITY_CORROBORATED` or a block. The one neighbouring case that *is* a
  refusal is different in kind: a confirmed deadline already past its statutory date makes the document
  unusable input (`DEADLINE_RELAXED`), because the model would be handed a mandatory date already relaxed.

`tests/test_statutory_deadlines.py` pins all of it: the disclosure on the shipped cases, the command-line and
the `--json` output, the `CHECKED` and `PARTIALLY_CHECKED` states when dates *are* supplied, the refusal of a
relaxed statutory date, and the fact that a missing one stays non-blocking.

## The five-case benchmark

`benchmark-five-cases/` is the fixed five-case benchmark A-E with the artefacts of one full run kept
beside each specification (`spec.json`, `validate.out`, `copt.out`, `copt.json`, `copt-verify.out`,
`edf.json`, `edf-verify.out`, `summary.md`, `enumeration.json`, and the driver's `results.csv`). It
answers a different question from `examples/`, and the two are not interchangeable:

| directory | what it is for |
|---|---|
| `examples/case-A/` … `examples/case-D/` | the four commands walked through on the report's four cases, one command at a time, with the expected output of each run |
| `benchmark-five-cases/` | the same four cases plus **E**, as a fixed input set with all five runs' output stored, so the report's figures can be re-derived instead of taken on trust |

The extra case, **E**, is the archived public demonstration case that used to ship as `examples/case-03/`
(deleted from this repository in commit `c97a22b`; the specification is byte-identical, SHA-256
`18da1f85…a414634`). It is the only shipped case whose optimum makes the two optional terms non-zero:
`Z = 980.00 = 100.00 overtime + 600.00 outsourcing + 50.00 surcharge + 230.00 internal processing`, on one
employee, one working day and three packages. It is also the only case with no baseline comparison, for a
stated reason: the EDF baseline in `regufin/baseline/edf.py` is a **two-term** cost (`regufin/baseline/edf.py:304`,
`recomputed = overtime_total + outsourcing_total` at `regufin/baseline/edf.py:543`, and no surcharge or
internal rate anywhere in the file), so comparing it with E's four-term Z would charge 280.00 HKD to one
side only. E is checked against a bounded enumeration of the same four terms instead.

Reproduce the benchmark with `python3 run_five_cases.py --cases-dir benchmark-five-cases --out <fresh dir>`
(add `--offline-only` to skip the solver and validate the archived `E/copt.json`); the figures, their
sources, the honesty statements and the provenance hashes are in `benchmark-five-cases/README.md`.

## Template input: a readable front end to the same JSON

`templates/` holds a **second input path**. A line-oriented template is compiled *deterministically* into
exactly the specification document the JSON path consumes — no model, no network, no paid service, standard
library only — and then the same four scripts run on it, unchanged. Nothing downstream knows where the
document came from, and `run_five_cases.py` / `benchmark-five-cases/` are untouched: **JSON input still
works exactly as before**, both paths ship side by side.

    # one command, five cases: compile -> validate -> confirm -> solve -> verify -> summarise
    python3 run_five_templates.py --repo . --out <fresh directory>

    # or one case at a time, by hand (this pair needs no COPT)
    python3 -m regufin.template templates/A.template.txt --out A.json
    python3 scripts/validate_input.py A.json

The grammar is the whole grammar (`templates/KEYS.md` is the key-by-key reference):

| form | meaning |
|---|---|
| `# comment` | `#` starts a comment anywhere on the line |
| `[batch]` `[planning_window]` `[calendar]` `[budget]` | single sections, at most one each |
| `[employee]` `[task]` `[route]` | repeatable blocks; a `[route]` names its task with `task = <task_id>` |
| `key = value` | one key per line; a *list* key may be written `key =` for the empty list |
| `[source:NAME]` … `[provenance]` | a citation, and the JSON Pointers that cite it (optional: with no such block the document carries `_sources: {}`) |
| unknown key, duplicate key, missing required value | refused: exit 2, a `file:line` and the JSON Pointer the value would have occupied — and **nothing is written** |

Five templates ship, one per benchmark case, each compiling to that case's canonical specification:

| template | case | measured by `run_five_templates.py` |
|---|---|---|
| `templates/A.template.txt` | A | `OPTIMAL_PROVEN`, **Z = 400.00** (overtime 400.00) |
| `templates/B.template.txt` | B | `OPTIMAL_PROVEN`, **Z = 400.00** (overtime 400.00, all on the 100/h employee) |
| `templates/C.template.txt` | C | `OPTIMAL_PROVEN`, **Z = 500.00** (outsource the 10 h package) |
| `templates/D.template.txt` | D | **no schedule**: exit 3 `INFEASIBLE_PROVEN`, checker `UNCHECKED` (never `PASS`) |
| `templates/E.template.txt` | E | `OPTIMAL_PROVEN`, **Z = 980.00 = 100.00 + 600.00 + 50.00 + 230.00** |

Three properties of the compile step are worth stating, because they are the reason it can be trusted:

* a template emits **`status: "draft"`** and never `confirmed_by`, `confirmed_at` or `content_hash`.
  Confirmation is a separate, explicit step; the runner performs it deterministically and takes the hash
  **last**, over the final bytes (`status` → `confirmed_by` → `confirmed_at` → `content_hash`).
* `regufin.validate.validate_document` therefore refuses a freshly compiled draft — for exactly the two
  confirmation rules (`BLK-01`, `M-BLK-09`) and no others. That is the designed outcome, and
  `tests/test_template_interface.py` asserts that *only* those two fire: anything else would mean the
  compiled body itself is wrong.
* A–D compile to their canonical documents field for field (the runner reports the diff count; it is 0).
  E's template states one quotation block per route and cites it from five pointers, so **10 citation
  `locator` strings** read shorter than the canonical per-pointer ones. No cost, date, identifier or
  array length differs, the runner prints every accepted path, and any difference outside
  `_sources/…/locator` fails the run.
* The grammar is a **subset** of the schema, and the gap is named rather than silent: `calendar.week_partition`,
  `employees[].overtime_cap_hours_per_week` and `tasks[].documents` have no template key, so a template that
  states one is refused with `unknown-key`, the `file:line` and no document written. A weekly overtime cap
  must therefore be declared in **JSON** — the path that carries it, and the one the checker enforces.
  `templates/KEYS.md` lists the three leaves.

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
* The checker re-derives overtime **per day**, aggregates it over the document's own
  `calendar.week_partition` and enforces `employees[].overtime_cap_hours_per_week`
  (`regufin/verify/checks.py:687`, `:700`, `:734`). It never trusts the solver's own overtime line, and it
  refuses a week that exceeds the cap **by name** (`week W1`) — a per-day check alone would pass that week.
  The five shipped benchmark cases declare no weekly cap, so no weekly cap takes part in any figure printed
  here; the mechanism is exercised by `tests/test_review_fixes.py::WeeklyOvertimeCap` and
  `::WeeklyCapThroughTheGates`.
* The completion day of an outsourced package is not free text: it is checked against the **approved route
  the schedule actually selected** (`regufin/verify/checks.py:798`, `:809`, `:825`, `:839`). A record with no
  `promised_completion_date`, an earlier date than the quotation promises, a completion before intake, or an
  intake date that differs from the route's, is refused. Readiness is judged from the route as well: a route
  whose own `intake_date` precedes the task's `ready_date` is refused **even when the record omits the field**
  (`regufin/verify/checks.py:370`–`:377`), and a route that hands over after `deadline_date` is refused
  whatever the record states (`:813`–`:820`).
* An infeasibility proof bills the **same four terms** as the objective (`regufin/verify/infeasible.py:56`):
  overtime, the effective outsourcing price (a task-level `price_override_hkd` is applied once — the list
  price is not billed as well), the selected route's surcharge, and internal processing cost. The
  corroboration note names only the mechanisms the document itself declares. The money certificates inside
  the proof bill through that same accessor (`Task.billed_outsourcing_cost`, `regufin/verify/derive.py:304`)
  and weigh only routes that survive every qualification (`:357`), so a certificate built from list prices
  cannot stand in for the question the search actually asked; a truncated enumeration is corroborated only by
  a certificate **re-derived from the inputs** (`regufin/verify/infeasible.py:249`), and otherwise reports
  `INFEASIBILITY_ASSERTED_UNPROVEN`.
* Fixed statutory filing fees stay **outside Z** and a **partial** set is reported as a subtotal with the
  complete total `UNCHECKED` and the missing tasks named (`regufin/model/optimizer.py:832`–`:852`). A fee
  that was never supplied is never counted as 0. Both outside-Z lines — the fee subtotal and the committed
  salary — are **reconciled** by the checker, not trusted (`regufin/verify/checks.py`,
  `_reconcile_reporting_lines`): the figures are recomputed from the specification, money is compared at cent
  precision because the producer writes floats, a claimed complete fee total is refused while some task
  supplies none, and nothing here enters `incremental` — being reported is not the same as being charged.

## Requirements

* Python 3.8+ (developed on 3.9).
* `coptpy` + a COPT licence, **only** for `scripts/solve.py` (and for the 5 `PartialStatutoryFees` tests,
  which import `regufin.model.optimizer` — the module that imports `coptpy`):
  `python3 -m pip install "coptpy==8.0.7"` (the verified version). 8.0.7 is published as binary
  wheels **only** — no source distribution — for CPython 3.8–3.14, so the interpreter and platform
  need a matching wheel. The package installs from PyPI; the licence does not, and neither a wheel
  nor a licence file is distributed here. 9.0.1 is the current release but is **not** the tested
  one — do not upgrade. See `docs/COPT_SETUP.md`.
* Everything else is standard library.

## Licence

MIT (`LICENSE`). COPT is proprietary, is not distributed here, and is not covered by that licence.

## Where things are

| path | what |
|---|---|
| `SKILL.md` | usage-oriented skill description (commands, exit codes) |
| `regufin/` | vendored non-LLM core: `spec/`, `validate/`, `verify/`, `model/`, `baseline/`, and the `template/` compiler |
| `scripts/` | five entry points: validate, solve, verify, summarise, and `confirm_spec.py` (records the confirmation someone else made; it authenticates nobody) |
| `examples/case-A/` | the walkthrough case: overtime against two approved routes, `Z = 400.00` |
| `examples/case-B/` | limited regular capacity on two employees with different overtime rates, `Z = 400.00` |
| `examples/case-C/` | two packages competing for one employee's day, global optimum `Z = 500.00` |
| `examples/case-D/` | zero approved incremental budget: `INFEASIBLE_PROVEN`, exit 3, no schedule |
| `benchmark-five-cases/` | the five-case benchmark A-E with one full run's output stored beside each specification; `E/` is the archived `examples/case-03`, `Z = 980.00` with all four cost terms priced |
| `run_five_cases.py` | driver for the five-case benchmark from **JSON** (fresh `--out` required; `--offline-only` needs no licence) |
| `templates/` | the five line-oriented templates `A`–`E` and the key reference `KEYS.md` |
| `regufin/template/` | the deterministic compiler behind `templates/` (no LLM, no network) |
| `run_five_templates.py` | driver for the same five cases from **templates**: compile → validate → confirm → solve → verify → summarise |
| `tests/` | 160 tests, **all passing** (`python3 -m unittest discover -s tests`, rc 0): validation, optional cost leaves, checker mutations, cost separation, cost-tamper refusal, the weekly overtime cap through both gates, the outsourced completion day, four-term infeasibility billing, partial statutory fees, the two outside-Z money lines, the six hard constraints at their exact limit and one step either side, template compilation and refusals, portability, statutory-deadline disclosure, the confirmation recorder, the obligation on a final response to disclose it, and the case-C figures above re-read from the artefacts they cite. 154 of them also run in an interpreter **without** `coptpy`; the remaining 6 — `PartialStatutoryFees` and the fractional-hour round trip, which exercise `regufin.model.optimizer` — are then reported as skipped: `OK (skipped=6)`, stated, never silently counted as passing |
| `docs/` | input schema, limitations, COPT setup, and `TUTORIAL.md` — the first-time walkthrough from template to independent check |
