# Specification input — field contract

A scheduling specification is one JSON object. Every object level is **closed**: an unknown key is
refused, not ignored, so a typo cannot silently become a default. Unknown-name refusals carry the rule
id `BLK-01` and the offending path.

Two validators exist and both are shipped:

| layer | entry point | refusals you will see |
|---|---|---|
| code level (`regufin.spec`) | `regufin.spec.validate(doc)` | `SPEC_MISSING_FIELD`, `SPEC_VALUE_OUT_OF_RANGE`, `SPEC_RELAXES_CONSTRAINT`, `SPEC_UNKNOWN_FIELD` |
| adapter level (`regufin.validate`) | `regufin.validate.validate_document(doc)` — used by `scripts/validate_input.py` and by the solver's adapter | `BLK-01…BLK-16`, `M-BLK-*`, plus non-blocking `warnings` (e.g. `DEF-02`, `M-BLK-14`) |

`scripts/solve.py` re-validates through the adapter layer before building any model: "it validated
earlier" is not a property of the document.

## Top level

| field | type | required | notes |
|---|---|---|---|
| `spec_version` | string | yes | e.g. `"spec-0001"` |
| `schema_version` | string | yes | semver `MAJOR.MINOR.PATCH`; the supported major/minor set is fixed — an unknown minor is refused |
| `status` | string | yes | `"draft"` or `"confirmed"`; **`draft` is refused downstream** (`M-BLK-09`: unconfirmed input is not processed) |
| `content_hash` | string (64 hex) | when `status = confirmed` | SHA-256 of the canonical document; must recompute |
| `confirmed_at` | ISO-8601 timestamp | when `status = confirmed` | |
| `confirmed_by` | string | when `status = confirmed` | must be tagged: `human:<name>` or `test-only:<label>`; an untagged value is refused |
| `currency` | string | yes | only `"HKD"` |
| `hours_unit` | string | yes | only `"decimal_hours"` |
| `planning_window` | object | yes | `start_date`, `end_date` (ISO dates), inclusive |
| `calendar` | object | yes | `working_weekdays` (non-empty int array, ISO 1..7), `non_working_dates` (date array), optional `week_partition` |
| `budget` | object | yes | `approved_amount_hkd` ≥ 0 |
| `employees` | array | yes | non-empty |
| `tasks` | array | yes | non-empty |
| `_sources` | object | yes | JSON pointers → source objects; may be `{}` **only** when no leaf claims an approval basis |

### `content_hash` in one line

`content_hash` is computed over the canonical JSON (sorted keys, no insignificant whitespace, UTF-8)
**excluding** the `content_hash` key itself:

```python
import hashlib, json
body = {k: v for k, v in document.items() if k != "content_hash"}
hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False).encode("utf-8")).hexdigest()
```

Stamping a document changes what the digest covers, so re-stamp in this order: set `status`,
`confirmed_at`, `confirmed_by` first, compute the hash last. The adapter layer refuses a document whose
hash no longer recomputes (`BLK-01`/`M-BLK-09`, "the input was edited after confirmation").

## `employees[]`

| field | type | required | notes |
|---|---|---|---|
| `employee_id` | string | yes | unique |
| `regular_hours_per_day` | number | yes | `0 < v ≤ 24` (`BLK-04`) |
| `overtime_cap_hours` | number | yes | `≥ 0` and `regular + cap ≤ 24` (`BLK-05`); absent is refused — "absent as 0" and "absent as unlimited" are both fabrications |
| `overtime_rate_hkd_per_hour` | number | when cap > 0 | `> 0`; forbidden when `overtime_cap_hours = 0` (`BLK-06`, `M-BLK-02`) |
| `eligible_task_ids` | string array | yes | which packages this employee may prepare (`BLK-12`) |
| `authorised` | bool | yes | an unauthorised employee cannot be assigned work |
| `unavailable_dates` | date array | yes | may be empty |
| `salary_hkd_per_period` | number | yes | committed cost — reported separately, never in Z |
| `overtime_cap_hours_per_week` | number | optional | only legal together with a declared `week_partition` |

## `tasks[]`

One task = one client's preparation package, prepared whole on one day by one employee, or outsourced
whole as one approved route. Splitting is not expressible.

| field | type | required | notes |
|---|---|---|---|
| `task_id` | string | yes | unique |
| `client_id` | string | yes | |
| `duration_hours` | number | yes | `> 0` (`BLK-07`) |
| `ready_date` | date | yes | work may not start earlier |
| `deadline_date` | date | one of these two | the firm's operative deadline (`deadline_basis = supplied`) |
| `statutory_deadline_date` | date | one of these two | the statutory basis; supplying it requires `deadline_buffer_days` |
| `deadline_buffer_days` | integer | with `statutory_deadline_date` | internal deadline = statutory date − buffer |
| `documents` | array | no | `{doc_id, ready_date}` — required documents must be ready before work starts |
| `outsourcing` | object | yes | `{permitted: bool, routes: [...]}`; `routes` may be empty |
| `statutory_filing_fee_hkd` | number | no | fixed and non-differential: reported separately, never in Z. If not supplied the fee is **UNCHECKED**, never 0 |
| `internal_cost_per_hour_hkd` | number | no | optional cost leaf: prices this task's own processing at `rate × duration_hours`, charged **only when the task is done in house**. Absent = switched off at exactly 0; present must be `≥ 0` and 2 dp, else `M-BLK-17`. Salaries stay outside Z |

`outsourcing.routes[]`: `route_id`, `provider_id`, `package_price_hkd` (strictly positive, **whole
package**, not per hour), `intake_date`, `promised_completion_date`, `permitted` (bool), and the
optional `surcharge_hkd` (`≥ 0`, 2 dp) — charged **only when this route is the one selected**.

`outsourcing.price_override_hkd` (optional, `> 0`, 2 dp) **replaces** the selected route's
`package_price_hkd` for that task; it is never added on top of it.

Both leaves are off at **exactly 0** when absent — declared behaviour, not a substituted default. A
present leaf that is negative, not 2 dp or not a number is refused (`M-BLK-17`) at the exact field path,
before the adapter or the solver sees the document.

## `_sources` — the approval basis

A pointer is an exact RFC-6901 leaf address, positional (`/tasks/0/outsourcing/permitted`) or
identity-based (`/tasks/TA/outsourcing/routes/R-A1/permitted`). A source object is:

```json
{"kind": "instruction", "ref_id": "...", "locator": "...", "retrieved_at": "...", "verification": "verified"}
```

`verification` must be **stated** and not `unverified`; `kind` must be `instruction` for an approval
basis (a `rule` citation with `verification: verified` is what a derived statutory date needs).

An `outsourcing.permitted = true` route with no basis is either **refused**
(`SPEC_RELAXES_CONSTRAINT`, code level) or **excluded with an `M-BLK-14` warning** (adapter level):
such a route would enter the model unapproved and enlarge the schedule. Both behaviours are asserted in
`tests/test_example_validation.py`.

## Warnings you should expect, and that are not errors

* `DEF-02` — `statutory_deadline_date` not supplied while `deadline_date` is: the date is accepted as
  the firm's operative deadline and the statutory basis is marked **UNCHECKED**. This is a disclosure,
  not a defect.
* `M-BLK-14` — an unapproved route was excluded (see above).

## A minimal accepted document

`examples/case-A/spec.json`: one day, one employee (8 h regular, 2 h overtime cap at 200 HKD/h), two
packages (6 h + 4 h), one approved outsourcing route per package (700.00 and 450.00) each carrying its own
`_sources` pointer, `status: "confirmed"` with a recomputed hash. Its optimum is exactly
400.00 = 2 h × 200, because both routes cost more than the overtime does.

For a document that permits no route at all, `examples/case-B/spec.json` is the same shape with
`outsourcing.permitted: false` everywhere and `_sources: {}`.
