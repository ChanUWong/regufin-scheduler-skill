# Template keys → specification JSON Pointers

One row per key the template format defines (`src/regufin/template/mapping.py` is the executable copy of
this table; a key that is not listed there is refused, never ignored). `<i>` and `<j>` are the zero-based
position of the block among the `[employee]`, `[task]` and `[route]` blocks that carry it.

## `[batch]` — document root

| template key | JSON Pointer | kind | required |
|---|---|---|---|
| `spec_version` | `/spec_version` | string | yes |
| `schema_version` | `/schema_version` | string | yes |
| `currency` | `/currency` | string | yes |
| `hours_unit` | `/hours_unit` | string | yes |

`status` is written by the compiler as `"draft"` and has no template key: a template carries no
`confirmed_by` and no `content_hash`, so it cannot claim a confirmation it does not have.

## `[planning_window]`

| template key | JSON Pointer | kind | required |
|---|---|---|---|
| `start_date` | `/planning_window/start_date` | date | yes |
| `end_date` | `/planning_window/end_date` | date | yes |

## `[calendar]`

| template key | JSON Pointer | kind | required |
|---|---|---|---|
| `working_weekdays` | `/calendar/working_weekdays` | int list, each 1–7 (ISO, Monday = 1) | yes |
| `non_working_dates` | `/calendar/non_working_dates` | date list | yes |

## `[budget]`

| template key | JSON Pointer | kind | required |
|---|---|---|---|
| `approved_amount_hkd` | `/budget/approved_amount_hkd` | number, non-negative | yes |

## `[employee]` — one block per employee, in order

| template key | JSON Pointer | kind | required |
|---|---|---|---|
| `employee_id` | `/employees/<i>/employee_id` | string | yes |
| `regular_hours_per_day` | `/employees/<i>/regular_hours_per_day` | number | yes |
| `overtime_cap_hours` | `/employees/<i>/overtime_cap_hours` | number | yes |
| `overtime_rate_hkd_per_hour` | `/employees/<i>/overtime_rate_hkd_per_hour` | number | yes when `overtime_cap_hours` > 0; **omit it** when the cap is `0` |
| `salary_hkd_per_period` | `/employees/<i>/salary_hkd_per_period` | number | yes |
| `authorised` | `/employees/<i>/authorised` | bool | yes |
| `eligible_task_ids` | `/employees/<i>/eligible_task_ids` | string list (may be empty) | yes |
| `unavailable_dates` | `/employees/<i>/unavailable_dates` | date list (may be empty) | yes |

## `[task]` — one block per task, in order

| template key | JSON Pointer | kind | required |
|---|---|---|---|
| `task_id` | `/tasks/<i>/task_id` | string | yes |
| `client_id` | `/tasks/<i>/client_id` | string | yes |
| `duration_hours` | `/tasks/<i>/duration_hours` | number | yes |
| `ready_date` | `/tasks/<i>/ready_date` | date | yes |
| `deadline_date` | `/tasks/<i>/deadline_date` | date | one of the two deadline ways |
| `statutory_deadline_date` | `/tasks/<i>/statutory_deadline_date` | date | one of the two deadline ways |
| `deadline_buffer_days` | `/tasks/<i>/deadline_buffer_days` | int (days) | no; required by the validator when `statutory_deadline_date` is given |
| `statutory_filing_fee_hkd` | `/tasks/<i>/statutory_filing_fee_hkd` | number | no |
| `internal_cost_per_hour_hkd` | `/tasks/<i>/internal_cost_per_hour_hkd` | number | no; absent ⇒ the model treats it as 0 |
| `outsourcing.permitted` | `/tasks/<i>/outsourcing/permitted` | bool | yes |
| `outsourcing.price_override_hkd` | `/tasks/<i>/outsourcing/price_override_hkd` | number | no; absent ⇒ no override |

A task must state its deadline one of two ways: `deadline_date`, or `statutory_deadline_date` together with
`deadline_buffer_days`. The buffer is supplied directly (D-157 is not re-opened here) and is never derived
from prose.

`/tasks/<i>/outsourcing/routes` is assembled from the `[route]` blocks that name this task; a task with no
route gets `[]`.

## `[route]` — one block per outsourcing route

| template key | JSON Pointer | kind | required |
|---|---|---|---|
| `task` | *(template only — addresses the parent)* | string, a declared `task_id` | yes |
| `route_id` | `/tasks/<i>/outsourcing/routes/<j>/route_id` | string | yes |
| `provider_id` | `/tasks/<i>/outsourcing/routes/<j>/provider_id` | string | yes |
| `package_price_hkd` | `/tasks/<i>/outsourcing/routes/<j>/package_price_hkd` | number | yes |
| `surcharge_hkd` | `/tasks/<i>/outsourcing/routes/<j>/surcharge_hkd` | number | no; absent ⇒ exactly 0 |
| `intake_date` | `/tasks/<i>/outsourcing/routes/<j>/intake_date` | date | yes |
| `promised_completion_date` | `/tasks/<i>/outsourcing/routes/<j>/promised_completion_date` | date | yes |
| `permitted` | `/tasks/<i>/outsourcing/routes/<j>/permitted` | bool | yes |

## `[source:NAME]` — a citation, referenced by `[provenance]`

| template key | JSON Pointer | kind | required |
|---|---|---|---|
| `kind` | `/_sources/<pointer>/kind` | string | yes |
| `ref_id` | `/_sources/<pointer>/ref_id` | string | yes |
| `locator` | `/_sources/<pointer>/locator` | text (spaces allowed) | yes |
| `retrieved_at` | `/_sources/<pointer>/retrieved_at` | string (ISO timestamp) | yes |
| `verification` | `/_sources/<pointer>/verification` | string | yes |

## `[provenance]` — pointer → source name

| template key | value |
|---|---|
| any JSON Pointer into the compiled document | the `NAME` of a `[source:NAME]` block |

Each pointer must exist in the compiled document and name a defined source; an unknown pointer, an unknown
source name, or a pointer listed twice is refused with the line that caused it. Whether a given leaf *needs*
a citation is decided by `regufin.spec.validate` (M-BLK-12), not by this table.

## Value syntax

| kind | accepted text |
|---|---|
| string | one token, no whitespace: `[A-Za-z0-9][A-Za-z0-9._:+/-]*` |
| text | free text; surrounding whitespace trimmed |
| number | a decimal literal, e.g. `980.00`, `8.0`. Lexing, finiteness and non-negativity (and, for `int`, whole-number) checks all run on a `Decimal`; the value is then written into the document as a **JSON number via `float`**, so a reader of the output gets a JSON number (`980.0`), not a `Decimal` object. The two-decimal-place rule that money leaves must satisfy is enforced by the existing `regufin.spec.validate`, not by this format. |
| int | a whole decimal literal |
| bool | exactly `true` or `false` |
| date | `YYYY-MM-DD` and an existing calendar date |
| list | comma separated; `key =` (empty right-hand side) means the empty list; empty items are refused |
## Schema leaves this format does not expose

Three leaves of the specification schema have no template key, so a template cannot state them. They are
refused by name (`reason: unknown-key`, the offending `file:line`, exit 2, **no document written**) rather
than silently dropped:

| schema leaf | why it has no template key | measured refusal |
|---|---|---|
| `/calendar/week_partition` | an array of `{date, week_id}` objects; the grammar has no nested-object list form | — |
| `/employees/<i>/overtime_cap_hours_per_week` | a weekly cap is only meaningful together with the partition above | `problem: `overtime_cap_hours_per_week` is not a key of `[employee]`` |
| `/tasks/<i>/documents` | an array of objects (the readiness evidence for constraint C) | — |

A weekly overtime cap therefore has to be declared in **JSON**, which is the path that carries it: the
independent checker re-derives overtime per day, aggregates it over the declared `week_partition` and
refuses a week over its cap by name. Adding these keys is one row each in `mapping.py` plus a grammar form
for object lists — a change to the input format, not to this package's behaviour, and deliberately not made
here.

## Two names in the task brief that this schema does not have

The FT-9 brief lists `outsourcing.routes[].rate_hkd_per_hour` and `outsourcing.routes[].price_override_hkd`.
Neither leaf exists in the specification schema this package targets (`src/regufin/spec/validator.py`:
`grep -nE "rate_hkd_per_hour"` finds only the employee's overtime rate), and `regufin.spec.validate`
rejects a document that carries them. What the schema does have — and therefore what this format exposes —
is:

| brief name | what the schema actually has | where it is written |
|---|---|---|
| `routes[].rate_hkd_per_hour` | `routes[].package_price_hkd`, required, > 0, 2 dp (`validator.py:202`, `:614-617`) | `[route]` |
| `routes[].price_override_hkd` | `tasks[].outsourcing.price_override_hkd`, a **task-level** price that **replaces** the selected route's list price and is never added to it (`validator.py:195-197`, `:640-652`, D-188) | `[task]` |

This is a naming difference between the brief and the schema, nothing more: no value was invented, no leaf
was dropped, and the schema was not changed. A template is a view of the schema, not a second schema — a
leaf the validator does not know would produce a document `regufin.spec.validate` refuses, and mapping the
brief's name onto a different leaf would be exactly the guess this format forbids. If the schema ever gains
those leaves, one row in `src/regufin/template/mapping.py` exposes them.

Line numbers used in this section: `validator.py:163` (the only `*rate_hkd_per_hour` leaf in the schema —
the *employee's* overtime rate), `:201-202` (`_ROUTE.package_price_hkd`, the only route-level price leaf),
`:195-197` and `:640-652` (the task-level `outsourcing.price_override_hkd`, D-188: it replaces the selected
route's list price, and the two-decimal rule hangs off M-BLK-17 there).
