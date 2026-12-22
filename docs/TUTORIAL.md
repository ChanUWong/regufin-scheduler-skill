# First-time walkthrough: template → confirmation → schedule → independent check

This is the whole path, in order, on the shipped case C. It starts from a template you adapt, produces a draft
specification, has that draft confirmed **outside this skill**, schedules it, and re-checks the schedule with
an implementation that shares no code with the solver. Every command and every output block below was run in
this repository; outputs are quoted as printed, abridged only where a block repeats itself and marked so.

Run every command from the root of this folder. Two of the five steps need COPT; three do not, and each step
says which.

| step | what it does | needs COPT |
|---|---|---|
| 1 | adapt an existing input template | no |
| 2 | generate the draft specification, and validate it | no |
| 3 | record the confirmation obtained outside the skill | no |
| 4 | load the confirmed specification and schedule it | **yes** |
| 5 | verify the resulting schedule independently | no |

## 1. Adapt an existing input template

Five templates ship, one per benchmark case. Case C's is `templates/C.template.txt`: a line-oriented file
where every value is stated literally, nothing is defaulted and no unit is guessed. Copy it and edit the
values you need to change.

```bash
cp templates/C.template.txt my-case.template.txt
```

The lines of case C that carry the decision (values exactly as shipped):

```text
[budget]
approved_amount_hkd = 1500.00

[employee]
employee_id = E1
regular_hours_per_day = 8.0
overtime_cap_hours = 2.0
overtime_rate_hkd_per_hour = 200.00
salary_hkd_per_period = 20000.00
authorised = true
eligible_task_ids = TA,TB

[task]
task_id = TA
client_id = CLIENT-TA
duration_hours = 10.0
ready_date = 2026-12-01
deadline_date = 2026-12-01
outsourcing.permitted = true

[route]
task = TA
route_id = R1
provider_id = SYNTH-PROVIDER
package_price_hkd = 500.00
intake_date = 2026-12-01
promised_completion_date = 2026-12-01
permitted = true
```

Two rules save time later. A `#` starts a comment anywhere on the line, so a template can be annotated before
it is edited. And a value whose basis you cannot name is **not** a value to guess: the key-by-key reference is
`templates/KEYS.md`, and a key that is not in it is refused rather than ignored.

## 2. Generate and validate the draft specification

The compiler both builds the JSON document and runs the schema/registry validator on it. Standard library
only — no COPT, no network, no model:

```bash
python3 -m regufin.template my-case.template.txt --out my-case.spec.json ; echo "exit $?"
```

```text
ACCEPTED - the template compiled and regufin.spec.validate accepted the document
  template     : my-case.template.txt
  wrote        : my-case.spec.json
  status       : draft (confirmation is a separate, later step)
  employees    : 1
  tasks        : 2
  provenance   : 10 pointers
  digest       : 41abec46b5de923157ab632a6f8d3ea3526795990a440aa210afe11b974967a6
exit 0
```

Exit code 0 means the document is schema-valid. Exit code 2 means it was refused, and **nothing was written**;
the refusal names the template line and the JSON Pointer the value would have occupied.

The *input* validator is a later gate and answers a different question — "may this confirmed input be
processed?" — so it refuses a draft on purpose:

```bash
python3 scripts/validate_input.py my-case.spec.json ; echo "exit $?"
```

```text
REFUSED - this document is not a usable specification (verdict REJECTED_INPUT)
  spec          : my-case.spec.json
  stages run    : [1, 2, 3]
  - [M-BLK-09] /status
      status is draft: unconfirmed input is not processed
      also: BLK-01
exit 1
```

(That run also prints two non-blocking warnings, one per task: `[DEF-02] … the statutory basis is unavailable
and constraint H is therefore UNCHECKED for this task …` — the same fact the verifier reports after
scheduling, see step 5.)

The refusal is the design, not a defect: the document says `"status": "draft"`, and only a confirmed document
is scheduled.

## 3. Obtain confirmation — outside the skill

Confirmation is a human decision made outside this skill: someone at the firm reads the draft, decides the
reading of the client's records is right, and says so. The skill ships a recorder for that decision, not a
substitute for it:

```bash
python3 scripts/confirm_spec.py my-case.spec.json \
  --by "human:A. Secretary, company secretarial manager" \
  --at 2026-12-01T09:00:00+08:00 \
  --out my-case.confirmed.json ; echo "exit $?"
```

```text
CONFIRMED - the document is now confirmed and can be scheduled
  wrote        : my-case.confirmed.json
  confirmed_by : human:A. Secretary, company secretarial manager
  confirmed_at : 2026-12-01T09:00:00+08:00
  content_hash : 9187e280d6c2e8be35fdba512cb1b61690a4c05982f41d6f7f8807cc5ae126ba
  treatment    : Confirmation recorded, not authenticated: this skill does not verify who confirmed the document, and no signature, identity check or approval workflow is performed by it. `confirmed_by` is supplied by the operator and must be tagged `human:` or `test-only:` so no run can present a fixture as an approval.
  next         : python3 scripts/solve.py my-case.confirmed.json --threads 1 --time-limit 60 --out result.json
exit 0
```

What the recorder does: refuses a document that is already confirmed, refuses a document that fails the
schema validator, sets `status`, `confirmed_by` and `confirmed_at`, and recomputes `content_hash` over the
canonical document. Editing the document afterwards therefore breaks the hash, and the next gate reports an
edit-after-confirmation instead of quietly scheduling something nobody approved.

What it does **not** do: it does not authenticate anybody. No signature is taken, no identity is checked, no
approval workflow runs, and the text after the tag is operator-supplied. **A confirmed document is a record of
a claim, not proof of who made it.** If your process needs proof, keep it where it belongs — in the firm's own
approval system — and treat this field as the pointer to it.

`confirmed_by` must carry one of two tags, and the difference between them is the whole point:

| tag | meaning | how the skill treats it |
|---|---|---|
| `human:<name>` | a person actually confirmed this document | the run is described as human-confirmed |
| `test-only:<label>` | a synthetic fixture, used to exercise the pipeline in tests | the run is reported as a synthetic confirmation and **never** as a human approval |

Every shipped example document carries `"confirmed_by": "test-only:synthetic reference case rc-1"`. That is
the test-only mechanism: it exists so the reference cases can run end to end without pretending that a
machine, or a test fixture, approved anything. The validator prints a warning about it on every run
(`confirmation … is tagged test-only: it is a synthetic confirmation, not a human approval of this
specification`), precisely so it cannot be mistaken for a real sign-off. Do not reuse that string in a
client's document — and do not read the walkthrough above as an approval either: `human:A. Secretary, …` is
an example string, and the recorder took it on the operator's word, which is all it can do.

## 4. Load the confirmed specification and schedule it

This step needs `coptpy` and a COPT licence (`docs/COPT_SETUP.md`). Validate the confirmed document first —
now the answer is different from step 2:

```bash
python3 scripts/validate_input.py my-case.confirmed.json ; echo "exit $?"
```

```text
ACCEPTED
  spec          : my-case.confirmed.json
  classification: ACCEPTED
  stages run    : [1, 2, 3, 4]
  horizon days  : 1
  objects       : 2 task(s), 1 employee(s)
exit 0
```

Then solve and summarise:

```bash
python3 scripts/solve.py my-case.confirmed.json --threads 1 --time-limit 60 --out my-case.result.json
python3 scripts/summarise.py my-case.result.json
```

```text
Z (incremental scheduling cost) : 500.00 HKD  = overtime 0.00 + outsourcing 500.00
  committed salaries            : 20000.00  (unchanged; not in Z; not a saving; supplied for 1 employee(s))
  fixed statutory filing fees   : UNCHECKED  (complete total UNCHECKED: 0 of 2 task(s) supplied, subtotal 0.00; missing fee for TA, TB; not totalled as 0)
  budget / residual             : 1500.00 / 1000.00
  solver outcome                : OPTIMAL_PROVEN
```

The schedule itself, from `my-case.result.json`, as a table a person can check by hand:

| task | assigned employee or outsourcing provider | scheduled date | incremental cost |
|---|---|---|---|
| TA (10 h package) | outsourced — provider `SYNTH-PROVIDER`, approved route `R1` | intake and promised completion 2026-12-01 | **500.00** |
| TB (6 h package) | employee `E1`, 6 h, no overtime attributed | 2026-12-01 | **0.00** |
| | | **Z** | **500.00** |

Read the two rows together with the capacity: `E1` has 8 h of regular capacity and 2 h of permitted overtime
on that day, and doing both packages in house would need 16 h. Keeping TB in house (6 h, inside regular
capacity, no overtime) and buying TA (10 h) for 500.00 costs 500.00. Keeping TA in house instead would need
2 h of overtime (400.00) *and* still leave TB to be bought for 250.00 — 650.00. The optimiser picks the
cheaper split: the 150.00 decision described at the top of the README.

Committed salary (20 000.00) and fixed statutory filing fees sit on their own lines and are never inside Z.
The fee line reads `UNCHECKED` here because neither task supplied a fee, and an unsupplied fee is never
totalled as zero.

## 5. Verify the resulting schedule independently

No COPT needed: the checker imports neither `coptpy` nor the solver.

```bash
python3 scripts/verify_result.py my-case.confirmed.json my-case.result.json ; echo "exit $?"
```

```text
VERIFICATION: PASS
  statutory deadlines : NOT CHECKED — 2 of 2 task(s) supply no statutory_deadline_date (TA, TB): their statutory deadlines were not checked
      - task TA: statutory deadline not checked — the specification supplies no statutory_deadline_date
      - task TB: statutory deadline not checked — the specification supplies no statutory_deadline_date
  verified            : company deadlines (verified)
  verified            : operational and financial constraints (A, C, D, E, F, G, ATOMICITY, TIGHTNESS, COST, STATUS)
  not verified        : statutory deadlines (H statutory leg)
  checker verdict  : PASS
  claims           : None
  checks run       : ATOMICITY, A, B, C, H, E, D, F, COST, G, TIGHTNESS, STATUS
  checks unchecked : (none)
  failures         : none
exit 0
```

Read it as three separate statements, because that is what it is:

* the dates, capacity, overtime, budget and cost arithmetic **were** recomputed from the specification and
  none of them was broken — that is what `PASS` covers;
* the two confirmed company deadlines **were** compared with the scheduled dates (`company deadlines
  (verified)`);
* the statutory filing deadlines **were not** checked, because neither task supplied one. The line names both
  tasks instead of letting `PASS` imply more than it earned.

`--json` prints the same verdict as one record, with `statutory_deadlines: {state, checked, unchecked,
breached, detail}` next to the verdict word.

## Where the files are, and what each one is

| file | what it is | safe to edit? |
|---|---|---|
| `my-case.template.txt` | your readable input | yes |
| `my-case.spec.json` | the compiled **draft**; confirmation has not happened yet | yes — but it is regenerated by the compiler |
| `my-case.confirmed.json` | the confirmed document the model consumes | no — editing it breaks `content_hash`, and the next gate reports the edit as an edit-after-confirmation |
| `my-case.result.json` | the schedule, its cost report and the solver's own claim | no |
| — | the checker prints to the terminal and writes no file | — |

## Troubleshooting: what an exit code means

| command | 0 | 1 | 2 | 3 | 4 | 9 |
|---|---|---|---|---|---|---|
| `python3 -m regufin.template` | compiled and schema-valid | — | refused; nothing written | — | — | — |
| `scripts/confirm_spec.py` | confirmation recorded | — | refused (not a draft, schema-invalid, or no identity tag) | — | — | — |
| `scripts/validate_input.py` | ACCEPTED | refused, with a rule id and a JSON Pointer | the file could not be read | — | — | — |
| `scripts/solve.py` | a schedule exists | — | refused before the model was built | `INFEASIBLE_PROVEN` | — | solver unavailable |
| `scripts/verify_result.py` | PASS | FAIL | the inputs could not be read | — | UNCHECKED: nothing refuted, but something could not run | — |

Two of these are easy to misread. `validate_input.py` refusing a **draft** is step 2's normal outcome, not a
failed build. And `verify_result.py` returning 4 is not a pass: it means nothing was refuted *and* at least
one check could not run, which is a different and weaker statement than `PASS`.

## A note on what this walkthrough does not do

It does not extract anything from a client's documents. The specification is written by hand here (through the
template), and the skill's job starts at a confirmed specification. Extraction, retrieval of statutory date
rules and the natural-language front end belong to the wider ReguFin-Agent project; this package is the
deterministic core, and it is deliberately narrow so that every number it prints can be re-derived.
