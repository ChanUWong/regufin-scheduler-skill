# Attribution and change log

Base commit of the upstream project: **`77ee503`** ("Phase 4: COPT vs deadline-first baseline on five
hand-checkable cases, with independent re-computation").

Everything under `regufin/` is a byte-identical copy of the corresponding file in `src/regufin/` at that
commit, **except** for the five comment-only edits listed in §3. No algorithm, no mathematical
definition, no financial definition, no threshold and no exit-code mapping was touched.

## 1. What was vendored

| vendored path | upstream source | role |
|---|---|---|
| `regufin/__init__.py` | `src/regufin/__init__.py` | package root |
| `regufin/spec/__init__.py`, `regufin/spec/validator.py` | `src/regufin/spec/` | "is this document a well-formed, non-relaxing specification?" |
| `regufin/validate/__init__.py`, `checks.py`, `derive.py`, `dates.py`, `provenance.py`, `result.py`, `__main__.py` | `src/regufin/validate/` | "may this confirmed input be scheduled?" — day indices, calendar, `_sources` coverage |
| `regufin/verify/__init__.py`, `checks.py`, `derive.py`, `infeasible.py`, `inputs.py`, `vocabulary.py` | `src/regufin/verify/` | the independent checker (12 checks, exact Decimal arithmetic) |
| `regufin/model/__init__.py`, `adapter.py`, `optimizer.py`, `result.py` | `src/regufin/model/` | document → model parameters → COPT MILP → result document |
| `regufin/baseline/__init__.py`, `edf.py` (= `edf.py` upstream) | `src/regufin/baseline/` | deterministic deadline-first baseline, kept so a user can compare |

## 2. What was deliberately **not** vendored

| upstream path | why not |
|---|---|
| `src/regufin/model/__main__.py` | the only non-LLM module that imports the LLM layer (`from ..llm import authority`, `from ..llm import confirm`), because it wires a **human confirmation gate** into the CLI. Vendoring it would have required either an LLM stub or a faked gate, and a stub that answers "confirmed" is worse than no gate. `scripts/solve.py` therefore calls the same chain (`adapt → solve → result`) directly and reproduces the CLI's exit-code vocabulary. This is the one capability whose *entry point* is new code rather than a copy. |
| `src/regufin/llm/` | LLM extraction, normalisation, provider client, confirmation records and the confirmer roster. Out of scope: this skill is not a natural-language front end, and shipping provider credentials plumbing would be a liability. |
| `src/regufin/runtime/` | the result-contract/runtime layer used by the agent orchestration. Not needed to schedule. |

## 3. Modifications to vendored files: comment-only, five blocks

Portability required removing references to internal directories and to modules this package does not
ship. Every change is inside a comment or docstring; **no executable line was altered**.

Measured, not asserted. Two separate checks are reported, because they prove different things:

| conclusion | evidence | what it establishes |
|---|---|---|
| no executable statement differs | `ast.dump` of each file with every docstring stripped: **equal** for both files (identical digest, identical length) | the syntax tree — statements, expressions, signatures, literal values, branches — is the same. This is machine-decided, not read by eye. |
| the changes fall only in prose | `diff -u` changed-line counts, each line classified as comment / docstring / executable | of **32** changed lines, **26 are `#` / `#:` comment lines**, **6 are docstring lines**, **0 are executable** |

Neither row stands alone. A docstring is not part of the syntax tree, so AST equality can only say
"no code changed" — it cannot say "only comments changed". The classification supplies that, and would
be an opinion without the AST check. Together they close the claim.

How the counts were taken: `diff -u <upstream file> <shipped file>`, body lines of every hunk starting
with `-` or `+` (the `---`/`+++` headers excluded), so a rewritten comment block counts both its old and
its new lines. Both invocations exit **1**, which is `diff`'s "the files differ" — expected and required
here, since exit 0 would mean no portability edit was made at all and exit 2 would mean a file was
unreadable.

| file | hunks | removed | added | changed lines | comment | docstring | executable |
|---|---|---|---|---|---|---|---|
| `regufin/spec/validator.py` | 2 | 5 | 5 | 10 | 6 | 4 | **0** |
| `regufin/validate/checks.py` | 3 | 12 | 10 | 22 | 20 | 2 | **0** |
| **total** | **5** | **17** | **15** | **32** | **26** | **6** | **0** |

The 4 docstring lines in `spec/validator.py` are the "what it deliberately is not" bullet of the module
docstring; the 2 in `validate/checks.py` are the first line of the `_week_partition` docstring.

Scope of the AST row: **these two files only.** The other 20 vendored modules are equal by a different
check — `sha256` byte-equality against the upstream copies — recorded separately; that check is not
implied by, and does not lean on, the AST comparison.

| file | location | what the comment said | what it says now |
|---|---|---|---|
| `regufin/validate/checks.py` | week-partition registry comment | pointed at an internal contract file in the upstream project's agent workspace | "the week contract lives in the upstream project's decision record, not in this skill" |
| `regufin/validate/checks.py` | `KNOWN RESIDUAL` block on `confirmed_by` | described the upstream record-level gate by module path and an internal report path | same facts, phrased without internal paths; adds that **this skill has no confirmation gate at all** |
| `regufin/validate/checks.py` | `_week_partition` docstring | cited an internal week-contract file by path | "Contract: the upstream project's week-partition contract, §1-§2" |
| `regufin/spec/validator.py` | module docstring, "what it deliberately is not" | named the LLM/runtime modules and an upstream test path | names no module: "no LLM client, no agent runtime, no HTTP client, no SDK" |
| `regufin/spec/validator.py` | field registry, `status` comment | pointed at an internal notes file | "the unimplemented range checks are listed in the upstream project's notes, not in this skill" |

Nothing else differs. `git diff --no-index` between `src/regufin/<file>` and `regufin/<file>` shows only
these comment blocks for the two files above; every other vendored file compares equal.

## 4. New material written for this skill (not from the upstream project)

| path | nature |
|---|---|
| `SKILL.md`, `README.md`, `ATTRIBUTION.md`, `LICENSE`, `.gitignore`, `requirements.txt` | packaging |
| `scripts/validate_input.py` | thin CLI over `regufin.validate.validate_document` |
| `scripts/solve.py` | CLI over `adapt → solve → result`; replaces the un-vendored `model/__main__.py` |
| `scripts/verify_result.py` | CLI over `regufin.verify.check`, plus a three-state (PASS/FAIL/UNCHECKED) summary that never promotes an unchecked surface to PASS |
| `scripts/summarise.py` | three-line cost summary with Decimal→string money; UNCHECKED for unsupplied fees |
| `examples/case-01/*` | a synthetic case and its captured expected output |
| `tests/*` | 27 offline tests: validator refusals, checker mutations, cost separation, packaging/portability |
| `docs/INPUT_SCHEMA.md`, `docs/LIMITATIONS.md`, `docs/COPT_SETUP.md` | documentation written for this package |

The example's values were chosen to be hand-checkable (10 h of work against 8 h of capacity, 2 h of
overtime at 200 HKD/h ⇒ Z = 400.00). The expected artefacts were produced by running the shipped
scripts, not by hand-editing JSON.

## 5. Upstream project

ReguFin-Agent — an LLM-powered compliance cost and resource optimisation system for Hong Kong company
secretarial firms. The upstream project is the source of every mathematical and financial definition
used here, including `Z = overtime + approved outsourcing`, the overtime attribution rule
`Σ max(0, W[e,d] − cap_reg[e]) × rate[e]` in exact Decimal arithmetic, and the rule that committed
salaries and fixed statutory filing fees are reported separately and are never part of Z.
