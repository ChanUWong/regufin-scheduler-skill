# Example case-03 — the four cost terms on one hand-checkable day

**This is a synthetic example.** No client, no real filing, no real person, no human approval
(`confirmed_by` is tagged `test-only:`). It exists to show the two optional cost leaves being priced,
and to be checkable with a pencil.

## The data

| item | value |
|---|---|
| planning window | 2026-12-01 to 2026-12-01 (one working day) |
| employee `E1` | 8 h regular, 2 h overtime cap, **100 HKD/h** overtime, salary 20 000 HKD/period, eligible for all three packages |
| package `TA` | 5.0 h in house, `internal_cost_per_hour_hkd = 30.00` |
| package `TB` | 4.0 h in house, `internal_cost_per_hour_hkd = 20.00` |
| package `TC` | 6.0 h, outsourcing permitted, `price_override_hkd = 600.00`; routes `R-C1` (list 500.00, surcharge 50.00) and `R-C2` (list 480.00, surcharge 120.00) |
| approved budget | **980.00 HKD** — exactly the optimum, so the budget row is tight |

## Hand check

Internal capacity is 8 h; `TA + TB = 9 h` in house ⇒ **1 h of overtime**, within the 2 h cap:
`1 h × 100 = 100.00`.

`TC` cannot be done in house at all (9 h already used), so it is outsourced. The task states an override:

* `R-C1`: the override **replaces** the 500.00 list price ⇒ 600.00, **plus** its own surcharge 50.00;
* `R-C2`: the same override ⇒ 600.00, **plus** its surcharge 120.00 — dearer, so it loses.

If the override were *added* to the list price, `R-C1` would cost 500 + 600 + 50 = 1150.00 and Z would
be 100 + 1150 + 230 = **1480.00**, above the 980.00 budget. The model does not do that: one accessor
(`Task.effective_price()`) decides, and the checker re-derives the same price independently.

    Z = overtime 100.00 + outsourcing 600.00 + surcharge 50.00 + internal (5×30 + 4×20 = 230.00) = 980.00

Committed salary 20 000.00 and the statutory filing fee are **not** in Z; with no fee supplied the fee
line reads UNCHECKED — never 0.

## Expected artefacts

| file | produced by |
|---|---|
| `expected/result.json` | `scripts/solve.py examples/case-03/spec.json --out …` |
| `expected/run.out` | the four scripts run in order, captured |
| `expected/summary.md` | `scripts/summarise.py examples/case-03/expected/result.json` |

Reproduce (offline, local COPT licence, nothing paid):

    python3 scripts/validate_input.py examples/case-03/spec.json
    python3 scripts/solve.py         examples/case-03/spec.json --out /tmp/case-03.json
    python3 scripts/verify_result.py examples/case-03/spec.json /tmp/case-03.json
    python3 scripts/summarise.py     /tmp/case-03.json

The captured run on 2026-12-10 (Python 3.9.6, COPT 8.0.7) reported `ACCEPTED`, `OPTIMAL_PROVEN`
Z = 980.00, `VERIFICATION: PASS` with 12/12 checks and no unchecked surface.
