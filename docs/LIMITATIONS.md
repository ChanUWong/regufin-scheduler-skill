# Limitations

Short and precise. Each item says what the package does **not** do, and what that means for a reader.

## 1. There is no confirmation gate

The upstream project gated the solver behind a signed confirmation record bound to the specification's
digest and verified against a confirmer roster. **That gate is not part of this package** (it lives in
the LLM layer, which is deliberately not vendored).

Consequences, stated plainly:

* `status: "confirmed"` plus a `content_hash` proves only that the document was stamped and not edited
  since. It is **not** evidence that a person approved anything.
* The shipped cases carry `confirmed_by: test-only:...` (`test-only:synthetic reference case rc-1` for
  `case-A`, `test-only:phase4-B`, `-C`, `-D` for the others). The validator itself emits a warning that
  this "is a synthetic confirmation, not a human approval of this specification, and no run may present it
  as one". The tag is required: the validator refuses an untagged `confirmed_by`, and it refuses
  `status: "draft"` as unconfirmed input. So a *runnable* document necessarily carries one of the two tags,
  and `test-only:` is the only honest one for a synthetic case.
* If you need approval control, wrap `scripts/solve.py` with your own gate. Do not read a `confirmed`
  status as approval.
* **The shipped cases are not for production use.** If you replace one with real business data, the
  document must be confirmed by a named person — `human:<name>` — rather than by a synthetic label, and
  that approval has to be obtained **outside this package**: this package ships no confirmation gate, no
  confirmer roster and no signed record, so it cannot verify that a person ever approved anything.

## 2. No natural-language input

There is no extraction, no prompt, no provider client and no API key anywhere in this package. The input
must already be a specification object. If you have instructions in prose, they have to be converted to
JSON **somewhere else**, and the conversion is not audited by this skill.

## 3. Not production compliance automation

* It does not submit filings, does not produce or apply signatures, and does not create documents.
* It does not derive statutory dates from the NAR1 rules. Deadlines must be supplied. If only
  `deadline_date` is supplied, the statutory basis is **UNCHECKED** (`DEF-02` warning): the scheduler
  then optimises against the firm's operative date without claiming a statutory check.
* It is not a legal or accounting opinion. All examples are synthetic.

## 4. No dynamic constraint generation, no relaxation

The constraint set is fixed: one package prepared exactly once; deadlines met; documents ready before
work; capacity; eligibility and authorisation; approved budget; mandatory deadlines. There is no mode
that relaxes a constraint to find a cheaper schedule, and no "advice" about which constraint to drop. A
document that would require relaxing one is refused or proven infeasible.

## 5. What Z is, and what it is not

`Z = incremental overtime cost + approved outsourcing cost`. Committed salaries and fixed statutory
filing fees are reported on their own lines, are never inside Z, and are never described as savings.
An unsupplied statutory fee is reported `UNCHECKED`; it is never totalled as 0 (`tests/test_cost_separation.py`).
Both of those reported lines are reconciled by the checker against the specification instead of being trusted
(`_reconcile_reporting_lines`, `tests/test_audit_fees.py`): a claimed complete fee total is refused while some
task supplies no fee, and money is compared at cent precision because the producer writes those blocks as
floats.

The statutory leg of H is the one part of a `PASS` that can be vacuous, so it is always reported separately.
Where a task supplies no `statutory_deadline_date` there is no mandatory date to compare, and
`scripts/verify_result.py` prints `statutory deadlines : NOT CHECKED` naming each such task (the JSON verdict
carries the same list as `statutory_deadlines`). Case A is the standing example: both tasks carry a confirmed
deadline and neither carries a statutory date, so the verdict is `PASS` *and* the output says the statutory
deadlines were not checked. `PASS` there means "nothing in this record contradicts the rules that could be
checked", never "the statutory filing deadlines were met". A missing date is never invented, never a block,
and never reported as infeasibility — a confirmed deadline already past its statutory date is the opposite
case and is refused as unusable input (`DEADLINE_RELAXED`). Regression tests:
`tests/test_statutory_deadlines.py`.

## 6. The cost figures come from two different places

* The result document's `objective_value`, `best_bound` and gaps are the **solver's self-reported**
  measurements. They are labelled as such in `scripts/solve.py` output and in the JSON.
* The verified figure is the one the checker recomputes from the schedule in exact Decimal arithmetic.
  `scripts/verify_result.py` reports PASS only when every check ran and none failed; a schedule-bearing
  record with any check that could not run is reported **UNCHECKED**, never PASS.

## 7. Determinism and COPT

COPT is proprietary, versioned and licence-gated. `--threads 1` is used to make runs repeatable, but a
different COPT version can print a different `solver_version` (and, on larger models, a different search
path). The tie-break stage's printed objective is a lexicographic index, **not money** — the cost figure
is the one computed from the returned schedule.

## 8. Scope of the model

Multi-day horizons are supported by the model (day indices, calendar, per-day capacity), but all four
shipped cases are a single day. Multi-day chaining and document readiness are implemented upstream and
vendored here; they are simply not exercised by any shipped case, so treat them as
supported-but-not-demonstrated in this package.

Per-week overtime caps are the exception, and the distinction is worth keeping straight: no shipped
case declares one (measured: `overtime_cap_hours_per_week` appears in none of A–E), but the mechanism is
not merely vendored — it is **enforced end to end and covered by tests**. A document that declares
`calendar.week_partition` and `employees[].overtime_cap_hours_per_week` is accepted by both gates (the
compiler gate `regufin/spec/validate` and the contract layer `regufin/validate`), the model adds a weekly
row per employee (`regufin/model/optimizer.py:255`), and the checker re-derives the overtime of every day,
aggregates it over the week the document itself assigns, and refuses an over-cap week by name — including
a week whose every day is inside its own daily cap (`regufin/verify/checks.py:734`). The refusal is
exercised through the product entry point, not only by calling the checker directly:
`tests/test_review_fixes.py::WeeklyCapThroughTheGates` feeds `scripts/verify_result.py` a four-day
10 h schedule against a 3 h weekly cap and requires `rc=1` with the week named. A declared cap whose week
boundary cannot be read is reported as unenforceable, never as satisfied, and an infeasibility proof over
such a document is withheld rather than claimed (`regufin/verify/infeasible.py`).

The same applies to the optional route surcharge and internal processing rate, with one exception: the four
`examples/` cases state neither leaf,
so both are 0.00 there by construction, while `benchmark-five-cases/E/` states both and prices them —
its optimum is `Z = 980.00 = 100.00 overtime + 600.00 outsourcing + 50.00 surcharge + 230.00 internal
processing`, which is the one place in this package where the two optional terms are demonstrated on a
solved case rather than only in the schema and the unit tests. `docs/INPUT_SCHEMA.md` specifies both
leaves and `tests/test_optional_cost_leaves.py` exercises them; `tests/test_surcharge_tamper.py` shows
that the checker refuses a result whose surcharge, internal cost or objective total disagrees with its
own recomputation.

## 9. Parking: known residuals carried in from upstream

* The document-layer identity check for `confirmed_by` subtracts a closed deny list, so
  `human:<any unlisted name>` passes that layer. Irrelevant without a gate, and documented here rather
  than silently fixed, because changing it would alter upstream behaviour.
* `cost_report` totals are the producer's own report. The checker re-derives them from the schedule
  (the `COST` check does run and does catch an inflated total, see `tests/test_verify_mutations.py`), but
  when a result carries no schedule at all there is nothing to re-derive.
