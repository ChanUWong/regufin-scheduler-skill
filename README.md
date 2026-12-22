# ReguFin Scheduler

ReguFin Scheduler is a reusable Skill for cost-efficient scheduling of company-secretarial work. It combines Mixed-Integer Linear Programming (MILP) with independent schedule verification and financial reporting.

Given a structured scheduling specification, the Skill determines how work packages should be assigned to employees or approved external service providers, while respecting the declared operational constraints and budget.

This package contains the non-LLM core of the ReguFin-Agent project. It was developed with WorkSwarm / JiuwenSwarm, part of the [openJiuwen](https://github.com/openJiuwen-ai) ecosystem.

## Start here: case C, and the HKD 150 the optimiser finds

**What you provide.** One confirmed scheduling specification: one employee with 8 hours of regular capacity and
2 hours of permitted overtime at HKD 200.00 per hour, an approved incremental budget of HKD 1,500.00, two
preparation packages both due on 2026-12-01 (TA = 10 hours, TB = 6 hours), and one approved outsourcing quote
per package (TA 500.00, TB 250.00).

**What you get back.** A schedule, its cost, and an independent check of both. The two packages compete for the
same ten hours of capacity, so something has to leave the office:

| Plan | TA (10-hour package) | TB (6-hour package) | Incremental cost |
| --- | --- | --- | ---: |
| Deadline-first, in-house first (`edf.json`) | in house: 8 h regular + 2 h overtime = 400.00 | outsourced: 250.00 | **650.00** |
| Cost-optimal (`copt.json`) | outsourced: 500.00 | in house: 6 h regular, no overtime | **500.00** |

That is the outsourcing decision this case turns on. Overtime on the 10-hour package (2 h x 200.00 = 400.00)
plus a 250.00 package costs 650.00; buying the 500.00 package instead, and using the freed capacity for the
6-hour package, costs 500.00. The optimiser therefore outsources the *longer* package and keeps the shorter one
in house — the counter-intuitive move, and the reason a baseline that fills the day in deadline order misses
it. The reduction is 150.00 of 650.00, **23.08 %** on this case (150.00 / 650.00 = 23.0769 %). Both rows are
measured rather than asserted: `benchmark-five-cases/C/edf.json` (`FEASIBLE_NOT_PROVEN`, 650.00) and
`benchmark-five-cases/C/copt.json` (`OPTIMAL_PROVEN`, 500.00).

**One limitation, stated up front.** Neither package in case C carries a statutory filing date, so the checker
reports `PASS` for everything it can compare and, on its own line, `statutory deadlines : NOT CHECKED` naming
both tasks. It never invents a date and never treats a missing date as infeasibility — see
[Statutory Deadlines](#statutory-deadlines-what-pass-does-and-does-not-mean).

### Verify the saved case C schedule without COPT

The checker is a separate implementation that imports neither `coptpy` nor the solver, so a saved schedule can
be re-checked on a machine where COPT is not installed at all:

```bash
python3 scripts/verify_result.py benchmark-five-cases/C/spec.json benchmark-five-cases/C/copt.json
```

Exit code 0, with this output (abridged to the lines that matter):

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

Add `--json` for the same verdict as one machine-readable record; it carries the `statutory_deadlines` block
verbatim. A first-time walkthrough from template to independent check is in
[docs/TUTORIAL.md](docs/TUTORIAL.md).

## Release

**[v1.1.0](https://github.com/ChanUWong/regufin-scheduler-skill/releases/tag/v1.1.0)** · annotated tag `v1.1.0` · the tree on `main` carries this release plus the documentation refinements merged after the tag was cut

- 160 automated tests passed with COPT installed.
- 154 tests passed without COPT, with six solver-dependent tests intentionally skipped.
- All five benchmark cases reproduced their expected financial results through both supported input interfaces.
- v1.0.0 and v1.0.1 remain as published; no history was rewritten.

This release is the community-review revision. Case C now leads the documentation, including the outsourcing
decision it turns on. The verifier discloses every statutory deadline it could not check instead of leaving a
`PASS` to imply compliance, and confirmation is recorded — never authenticated — by a separate step with a
tagged identity. The mathematical model, the financial objective, the schema, the verdict vocabulary, the exit
codes and the five benchmark inputs are unchanged.

## Key Features

- **Structured input:** JSON specifications or a readable scheduling template.
- **Input validation:** Checks required fields, financial parameters, calendars and authorization requirements before optimization.
- **Mathematical optimization:** Uses Cardinal Optimizer (COPT) to find a cost-minimizing schedule under the supported constraints.
- **Independent verification:** Reconstructs schedule feasibility and financial costs from the input specification and resulting schedule without relying on the solver's internal decision variables.
- **Financial reporting:** Presents incremental scheduling costs, committed salaries and statutory filing fees separately.

### Financial Model

The optimization objective is to minimize incremental scheduling costs:

```text
Z = overtime cost
  + effective outsourcing cost
  + outsourcing surcharge
  + variable internal processing cost
```

An authorized task-specific outsourcing price override replaces the original route price rather than being added to it. Surcharges apply only to selected routes, and variable internal processing expenses apply only to internally assigned work.

Committed salaries and statutory filing fees are reported separately and do not enter the optimization objective. Missing statutory fees are not assumed to be zero: the supplied subtotal is shown, missing tasks are identified and the complete total remains unchecked.

## Requirements

- Python 3.8 or later (developed on Python 3.9).
- COPT and a valid licence for optimization and end-to-end benchmark execution.
- The tested Python solver interface is `coptpy==8.0.7`, available on PyPI. A compatible wheel is required for the selected Python version and platform.

Input validation, template compilation, independent verification and financial summarization do not require COPT. Six automated tests depend on the solver and are intentionally skipped when it is unavailable.

See [COPT Setup](docs/COPT_SETUP.md) for installation and licence configuration.

## Quickstart

### 1. Set Up the Environment

```bash
git clone --branch v1.1.0 https://github.com/ChanUWong/regufin-scheduler-skill.git
cd regufin-scheduler-skill

python3 -m venv ../regufin-v110-venv
source ../regufin-v110-venv/bin/activate
```

The virtual environment is created outside the repository to keep the source tree clean. On Windows, use the corresponding activation command for your shell, such as `..\regufin-v110-venv\Scripts\activate.bat` in Command Prompt.

### 2. Run Solver-Free Checks

```bash
python scripts/validate_input.py examples/case-A/spec.json
python -m unittest discover -s tests -v
```

Expected in the fresh environment without COPT: 154 tests passed and six intentionally skipped.

### 3. Install COPT

```bash
python -m pip install coptpy==8.0.7
```

Configure a valid COPT licence as described in [COPT Setup](docs/COPT_SETUP.md) before proceeding.

### 4. Run the Scheduling Workflow

The following commands use an output directory outside the repository so that generated files do not contaminate the source tree. Run them in the same shell session.

```bash
OUT=$(mktemp -d)

# Validate the scheduling specification
python scripts/validate_input.py examples/case-A/spec.json

# Solve the optimization problem
python scripts/solve.py examples/case-A/spec.json \
  --threads 1 --time-limit 60 --out "$OUT/result.json"

# Independently verify the result
python scripts/verify_result.py examples/case-A/spec.json "$OUT/result.json"

# Generate a readable financial summary
python scripts/summarise.py "$OUT/result.json" --markdown
```

Case A contains 10 hours of work, eight regular working hours and an overtime rate of HKD 200 per hour. The optimal schedule costs HKD 400 in overtime, with no outsourcing. The expected optimization status is `OPTIMAL_PROVEN` and the independent checker returns `PASS`.

Case A's specification supplies no statutory filing date for either package, so the verifier prints the statutory disclosure as well:

```text
VERIFICATION: PASS
  statutory deadlines : NOT CHECKED — 2 of 2 task(s) supply no statutory_deadline_date (TA, TB): their statutory deadlines were not checked
```

`PASS` covers the dates, capacity, overtime, budget and cost arithmetic that were recomputed; it does not claim the statutory deadlines were checked. See [Statutory Deadlines](#statutory-deadlines-what-pass-does-and-does-not-mean).

Generated results are available under the directory displayed by:

```bash
echo "$OUT"
```

On Windows, replace the temporary-directory command and shell variable syntax with an appropriate fresh output directory for your shell.

### 5. Use it from an agent

The Skill is the folder itself: `SKILL.md` at its root, folder name `regufin-scheduler` matching the `name:` field. Install that folder where your agent loads skills, enable it, and paste one of these prompts:

```text
Verify benchmark-five-cases/C/copt.json against benchmark-five-cases/C/spec.json, and tell me which deadlines were checked and which were not.
```

```text
Run the case C walkthrough in docs/TUTORIAL.md from templates/C.template.txt, stop at the draft, and show me what still needs a human confirmation.
```

Sample files, all inside the folder: `templates/C.template.txt` (readable input), `benchmark-five-cases/C/spec.json` (the compiled, confirmed document) and `benchmark-five-cases/C/copt.json` (the saved schedule to check). The expected reply to the first prompt is the verification block shown above. No paid API is called anywhere in this package, and the offline demo needs neither an installer nor a licence.

## Input Interfaces

### JSON Specification

The JSON interface supports the full documented scheduling schema, including employee capacity and eligibility, task readiness and deadlines, approved outsourcing routes, prices, and financial restrictions.

Optional weekly overtime limits can be specified in JSON using `calendar.week_partition` and `employees[].overtime_cap_hours_per_week`.

See the [Input Specification](docs/INPUT_SCHEMA.md).

### Template Interface

Managers can enter scheduling requirements using a line-oriented template. The compiler converts the template into a draft JSON specification deterministically, without an LLM or network request.

```bash
python -m regufin.template templates/A.template.txt --out "$OUT/A.json"
```

The generated document is a draft and must be confirmed before optimization. The benchmark template runner performs a deterministic, explicitly synthetic confirmation for its test cases.

Both input interfaces use the same downstream validation, optimization and verification workflow. The Case E template has ten descriptive provenance-locator differences from its canonical JSON example, without changing its mathematical or financial parameters.

The template grammar is a subset of the JSON schema. Weekly overtime caps, explicit week partitions and task-document requirements must be supplied through JSON; unsupported template keys are rejected.

See the [Template Reference](templates/KEYS.md).

## Benchmark Evaluation

The repository contains four individual walkthrough examples (Cases A–D) and a five-case benchmark (Cases A–E). All examples are synthetic and contain no actual employee or client data.

| Case | Scenario | COPT status | Incremental cost (HKD) | Reference |
| --- | --- | --- | ---: | --- |
| A | Basic overtime scheduling | OPTIMAL_PROVEN | 400.00 | EDF: 400.00 |
| B | Limited capacity and different overtime rates | OPTIMAL_PROVEN | 400.00 | EDF: 400.00 |
| C | Competition for internal resources | OPTIMAL_PROVEN | 500.00 | EDF: 650.00 |
| D | Zero incremental budget | INFEASIBLE_PROVEN | N/A | No EDF incumbent |
| E | Four-component financial model | OPTIMAL_PROVEN | 980.00 | Exhaustive enumeration: 980.00 |

Case C achieves a 23.08% reduction in incremental cost relative to the EDF heuristic for that particular scenario. Cases A and B have equivalent financial outcomes. The results are controlled small-case examples, not estimates of average real-world savings.

Case D has no candidate schedule. The independent checker reports `UNCHECKED` for schedule verification while separately corroborating infeasibility. No schedule check is counted as a pass.

Case E demonstrates the extended financial objective:

```text
Overtime                       100.00 HKD
Effective outsourcing          600.00 HKD
Outsourcing surcharge           50.00 HKD
Internal processing            230.00 HKD
Total                          980.00 HKD
```

The formal benchmark verifies Case E through exhaustive enumeration rather than a direct EDF cost comparison, because the EDF implementation uses the original two-term cost function. The report's exploratory EDF scenario is distinct from this formal comparison.

### Reproduce the Five-Case Benchmark

From the repository root, using the COPT-enabled environment:

```bash
BENCH_OUT=$(mktemp -d)

# JSON interface
python run_five_cases.py \
  --cases-dir benchmark-five-cases --out "$BENCH_OUT/json"

# Template interface
python run_five_templates.py \
  --repo . --out "$BENCH_OUT/templates"
```

Each output subdirectory must be fresh. For recorded benchmark results, specifications and execution evidence, see [Benchmark Cases](benchmark-five-cases/README.md).

## Independent Verification and Testing

The independent checker re-derives constraints and financial calculations from the original specification and the reported schedule. Verification distinguishes between satisfied checks, violations and checks that cannot be completed.

- `PASS`: the applicable check was executed and satisfied.
- `FAIL`: a violation or discrepancy was identified.
- `UNCHECKED`: the required information or verification method is unavailable.

Infeasibility is corroborated only when supported by a completed search or a valid certificate derived from the input. If enumeration is incomplete and no valid proof is available, the claim remains unproven.

The regression suite covers input validation, authorization, daily and weekly capacity, outsourcing dates, financial calculations, infeasibility certificates, malformed results, template behavior, solver-free imports, missing fees and boundary conditions.

Run the suite:

```bash
python -m unittest discover -s tests -v
```

Expected with COPT installed and configured:

```text
Ran 160 tests
OK
```

Expected without COPT:

```text
Ran 160 tests
OK (skipped=6)
```

The six skipped tests exercise statutory fee reporting through the optimization module and an end-to-end fractional-hour optimization check. Skips are not counted as passes.

## Statutory Deadlines: What PASS Does and Does Not Mean

A company deadline and a statutory deadline are two different facts. The company deadline is what the firm
promised the client, and the specification states it. The statutory deadline is the last day the return may be
filed with the Companies Registry, and the specification states it only when the document supplies a
`statutory_deadline_date` per task. The verifier checks both, and reports them apart.

- **Company deadlines are verified.** Every scheduled date is compared with the confirmed company deadline.
- **Operational and financial constraints are verified.** `A` (assignment), `C` (readiness), `D` (daily hours),
  `E` (outsourcing and route intake), `F` (overtime caps), `G` (budget), `ATOMICITY`, `TIGHTNESS`, `COST` and
  `STATUS` are recomputed from the specification.
- **Statutory deadlines are checked only when the specification supplies them.** When a task supplies no
  `statutory_deadline_date`, the checker cannot compare, and it says so by name.

That last case is the one to read carefully, because a bare `PASS` would overstate it:

```text
VERIFICATION: PASS
  statutory deadlines : NOT CHECKED — 2 of 2 task(s) supply no statutory_deadline_date (TA, TB): their statutory deadlines were not checked
      - task TA: statutory deadline not checked — the specification supplies no statutory_deadline_date
      - task TB: statutory deadline not checked — the specification supplies no statutory_deadline_date
  verified            : company deadlines (verified)
  verified            : operational and financial constraints (A, C, D, E, F, G, ATOMICITY, TIGHTNESS, COST, STATUS)
  not verified        : statutory deadlines (H statutory leg)
```

The JSON verdict carries the same fact as `statutory_deadlines: {state, checked, unchecked, breached, detail}`,
with `state` one of `CHECKED`, `PARTIALLY_CHECKED` or `NOT_CHECKED`. The `PASS` verdict still means what it
always meant — nothing that was checked was refuted — and the disclosure states which part was never checked.

What the package will not do with a missing statutory date, in either direction:

- **It does not invent one.** No date is assumed from a duration, a rule of thumb or a similar case.
- **It does not fall silent.** The disclosure is printed next to the verdict and carried in the JSON record.
- **It does not call it infeasible.** A missing statutory date is a coverage gap, not a contradiction, so a
  schedule is still produced and still verified.
- **It does not let a confirmed deadline sit past a supplied statutory date.** That is the opposite error, and
  it is refused as unusable input (`DEADLINE_RELAXED`) before the model is built.

A reviewer who needs the statutory leg actually checked must supply `statutory_deadline_date` for each task.
`tests/test_statutory_deadlines.py` pins all four behaviours.

## Known Limitations

- This package supports structured inputs and deterministic template compilation; it does not provide general natural-language extraction.
- The examples use synthetic test-only confirmation labels. The package does not provide a genuine human-approval or identity-verification mechanism.
- Provenance entries describe declared sources; the package does not independently authenticate external documents or approvals.
- Only documented scheduling constraints and financial parameters are supported. New business requirements may require an explicit model extension.
- Financial verification compares declared reporting amounts with the specification. Omitted reporting fields do not establish that the corresponding amounts have been verified.
- The benchmark uses small synthetic scenarios. The results do not establish performance or savings for large real-world workloads.
- Statutory filing deadlines are checked only when the specification supplies them. When it does not, the
  verifier reports the statutory leg as not checked and names the affected tasks; it never infers the date.
- COPT is proprietary and requires a separately obtained licence.

See [Known Limitations](docs/LIMITATIONS.md) for further details.

## Repository Structure

| Path | Description |
| --- | --- |
| [SKILL.md](SKILL.md) | Skill instructions and usage |
| `regufin/` | Validation, model, verification, baseline and template compiler |
| `scripts/` | Command-line entry points: validate, solve, verify, summarise and the confirmation recorder |
| `examples/` | Four walkthrough cases and expected results |
| `benchmark-five-cases/` | Five benchmark specifications and recorded results |
| `templates/` | Example input templates and key reference |
| `tests/` | Automated regression and boundary tests |
| `run_five_cases.py` | JSON benchmark runner |
| `run_five_templates.py` | Template benchmark runner |
| `docs/` | Installation, schema, limitations and the first-time [tutorial](docs/TUTORIAL.md) |

## Attribution and Licence

ReguFin Scheduler packages the non-LLM scheduling core of the ReguFin-Agent project. Its development was supported by WorkSwarm / JiuwenSwarm; the mathematical model is solved using COPT.

Reused components and attribution details are provided in [ATTRIBUTION.md](ATTRIBUTION.md).

The distributed source code is available under the [MIT Licence](LICENSE). COPT is proprietary software and is not included in, or covered by, this licence. No COPT binaries, licence files or private credentials are distributed in this repository.
