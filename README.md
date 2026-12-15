# ReguFin Scheduler

ReguFin Scheduler is a reusable Skill for cost-efficient scheduling of company-secretarial work. It combines Mixed-Integer Linear Programming (MILP) with independent schedule verification and financial reporting.

Given a structured scheduling specification, the Skill determines how work packages should be assigned to employees or approved external service providers, while respecting the declared operational constraints and budget.

This package contains the non-LLM core of the ReguFin-Agent project. It was developed with WorkSwarm / JiuwenSwarm, part of the [openJiuwen](https://github.com/openJiuwen-ai) ecosystem.

## Release

**[v1.0.1](https://github.com/ChanUWong/regufin-scheduler-skill/releases/tag/v1.0.1)** · [Source commit](https://github.com/ChanUWong/regufin-scheduler-skill/commit/cb2b33a5b36f785789159b3b20714ed3fbeab909)

- 139 automated tests passed with COPT installed.
- 133 tests passed without COPT, with six solver-dependent tests intentionally skipped.
- All five benchmark cases reproduced their expected financial results through both supported input interfaces.

This release strengthens operational and financial verification, including weekly overtime, outsourcing dates, effective outsourcing prices, infeasibility certificates, salary and statutory fee reconciliation, and numerical precision. The five benchmark inputs and their optimization results remain unchanged.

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
git clone --branch v1.0.1 https://github.com/ChanUWong/regufin-scheduler-skill.git
cd regufin-scheduler-skill

python3 -m venv ../regufin-v101-venv
source ../regufin-v101-venv/bin/activate
```

The virtual environment is created outside the repository to keep the source tree clean. On Windows, use the corresponding activation command for your shell, such as `..\regufin-v101-venv\Scripts\activate.bat` in Command Prompt.

### 2. Run Solver-Free Checks

```bash
python scripts/validate_input.py examples/case-A/spec.json
python -m unittest discover -s tests -v
```

Expected in the fresh environment without COPT: 133 tests passed and six intentionally skipped.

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

Generated results are available under the directory displayed by:

```bash
echo "$OUT"
```

On Windows, replace the temporary-directory command and shell variable syntax with an appropriate fresh output directory for your shell.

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
Ran 139 tests
OK
```

Expected without COPT:

```text
Ran 139 tests
OK (skipped=6)
```

The six skipped tests exercise statutory fee reporting through the optimization module and an end-to-end fractional-hour optimization check. Skips are not counted as passes.

## Known Limitations

- This package supports structured inputs and deterministic template compilation; it does not provide general natural-language extraction.
- The examples use synthetic test-only confirmation labels. The package does not provide a genuine human-approval or identity-verification mechanism.
- Provenance entries describe declared sources; the package does not independently authenticate external documents or approvals.
- Only documented scheduling constraints and financial parameters are supported. New business requirements may require an explicit model extension.
- Financial verification compares declared reporting amounts with the specification. Omitted reporting fields do not establish that the corresponding amounts have been verified.
- The benchmark uses small synthetic scenarios. The results do not establish performance or savings for large real-world workloads.
- COPT is proprietary and requires a separately obtained licence.

See [Known Limitations](docs/LIMITATIONS.md) for further details.

## Repository Structure

| Path | Description |
| --- | --- |
| [SKILL.md](SKILL.md) | Skill instructions and usage |
| `regufin/` | Validation, model, verification, baseline and template compiler |
| `scripts/` | Command-line entry points |
| `examples/` | Four walkthrough cases and expected results |
| `benchmark-five-cases/` | Five benchmark specifications and recorded results |
| `templates/` | Example input templates and key reference |
| `tests/` | Automated regression and boundary tests |
| `run_five_cases.py` | JSON benchmark runner |
| `run_five_templates.py` | Template benchmark runner |
| `docs/` | Installation, schema and limitations |

## Attribution and Licence

ReguFin Scheduler packages the non-LLM scheduling core of the ReguFin-Agent project. Its development was supported by WorkSwarm / JiuwenSwarm; the mathematical model is solved using COPT.

Reused components and attribution details are provided in [ATTRIBUTION.md](ATTRIBUTION.md).

The distributed source code is available under the [MIT Licence](LICENSE). COPT is proprietary software and is not included in, or covered by, this licence. No COPT binaries, licence files or private credentials are distributed in this repository.
