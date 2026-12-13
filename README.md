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
python3 scripts/validate_input.py examples/case-01/spec.json
python3 -m unittest discover -s tests -v

# needs coptpy and a COPT licence (docs/COPT_SETUP.md)
python3 scripts/solve.py examples/case-01/spec.json --threads 1 --time-limit 60 --out result.json
python3 scripts/verify_result.py examples/case-01/spec.json result.json
python3 scripts/summarise.py result.json --markdown
```

Expected artefacts for the shipped example live in `examples/case-01/expected/`.

## What the example shows

`examples/case-01` is one day, one employee, two packages: 10 h of work against 8 h of regular
capacity, 2 h of permitted overtime at 200 HKD/h. The optimum is 400.00 (2 h overtime, nothing
outsourced); the independent checker re-derives it and passes all 12 checks; the summary prints
`Z 400.00 = overtime 400.00 + outsourcing 0.00`, with committed salary 20000.00 and fixed statutory
fees **UNCHECKED** (no fee supplied — never totalled as 0).

## Honesty statements

* The example is **synthetic**. No client data, no real filing, no real person.
* It carries **no human approval**. The upstream validator requires a *tagged* identity on a confirmed
  document, so the example is stamped `test-only:synthetic-example-01` and the validator itself warns,
  verbatim, that this "is a synthetic confirmation, not a human approval". This skill ships **no
  confirmation gate** at all: the tag prohibits a reader from treating it as an approval, and nothing
  more. See `docs/LIMITATIONS.md` §1.
* `_sources` is present but **empty** in the example (`{}`), because no outsourcing route is claimed.
  It is a required schema object, not a provenance claim.
* All figures in `examples/case-01/expected/` come from an actual run; `run.out` is the captured
  output of the four commands above, COPT banner included.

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
| `examples/case-01/` | a runnable synthetic case with its expected output |
| `examples/case-02/` | three days, three employees, a forced outsourced package and a budget that binds |
| `examples/case-03/` | the four cost terms on one hand-checkable day (`Z = 980.00`) |
| `examples/case-04/` | a 3-day, 2-employee case whose optimum is `Z = 220.00` |
| `tests/` | 43 offline tests (validation, optional cost leaves, checker mutations, cost separation, portability) |
| `docs/` | input schema, limitations, COPT setup |
