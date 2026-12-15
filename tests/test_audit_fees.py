"""AUD-1: the two money lines that sit OUTSIDE Z must be recomputed, not trusted.

Both `cost_report.committed_salary` and `cost_report.fixed_statutory_filing_fees` are outside the
optimisation objective (MODEL_NOTE §6.2/§6.3: committed salary and fixed statutory fees are reported
separately and are never a saving). Being outside Z is exactly why they were the untested numbers: nothing
in `regufin/verify/` read `statutory_filing_fee_hkd` or `salary_hkd_per_period`, so a record could restate
either line — or the count beside it — and still come back `VERDICT: PASS` with `failures: none`.

Reproduced before the fix on b23a88e, case-A with a 105.00 fee on both tasks, each of these four edits
returning PASS:

    fixed_statutory_filing_fees.supplied_subtotal_hkd  210.00 -> 1.11
    fixed_statutory_filing_fees.amount_hkd             210.00 -> 1.12
    committed_salary.amount_hkd                     20000.00 -> 1.13
    committed_salary.employee_count_with_supplied_salary    1 -> 99

What this file pins:

1. Positive controls — a clean record, a cents fee (105.05), a record whose fees are all unsupplied, an
   honest partial set, and a valid outsourced record all still pass. A verification change that rejects a
   document the producer genuinely emits is a worse defect than the one being fixed.
2. Negative controls — each of the four tamperings above, plus a partial fee set claiming
   `complete_total_state: SUPPLIED` and a missing fee totalled as 0.00, must come back FAIL with a COST
   finding whose message names the field and both figures.

Money is compared at cent precision because the producer writes those two blocks as JSON floats
(`float(Decimal)` in `regufin/model/optimizer.py::_cost_report`); the counts and the state string are exact.

Offline: no COPT, no network, no provider call.

    python3 -m unittest tests.test_audit_fees -v
"""

import json
import os
import re
import sys
import unittest

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

from regufin.validate.checks import compute_content_hash  # noqa: E402
from regufin.verify import check  # noqa: E402

CASE_A_SPEC = os.path.join(SKILL_ROOT, "examples", "case-A", "spec.json")
CASE_A_RESULT = os.path.join(SKILL_ROOT, "examples", "case-A", "expected", "result.json")

# "leave this key as the fixture has it" — distinguishable from None, which means "remove the block".
ABSENT = object()

CASE_A_TASKS = ("TA", "TB")
CASE_A_SALARY = 20000.00
FEE = 105.00
FEE_SUBTOTAL = 210.00


def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def stamp(spec):
    """Re-seal a fixture the tests edited, exactly as the package stamps a confirmation.

    The digest is computed over the document WITHOUT its own `content_hash` key; leaving the stale key in
    place seals a different document and every later comparison reports STALE_INPUT instead of the finding
    the test is looking for.
    """
    spec.pop("content_hash", None)
    spec["content_hash"] = compute_content_hash(spec)
    return spec


# --------------------------------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------------------------------


def spec_with_fees(fees):
    """case-A's two tasks with `statutory_filing_fee_hkd` set to `fees`, in task order."""
    spec = load(CASE_A_SPEC)
    if len(fees) != len(spec["tasks"]):
        raise AssertionError("case-A has %d tasks" % len(spec["tasks"]))
    for task, fee in zip(spec["tasks"], fees):
        task.pop("statutory_filing_fee_hkd", None)
        if fee is not None:
            task["statutory_filing_fee_hkd"] = fee
    return stamp(spec)


def complete_fees(subtotal=FEE_SUBTOTAL, task_count=2, amount=ABSENT, state=ABSENT):
    """The block the producer writes when EVERY task supplies a fee."""
    block = {
        "supplied_subtotal_hkd": subtotal,
        "amount_hkd": subtotal if amount is ABSENT else amount,
        "complete_total_state": "SUPPLIED" if state is ABSENT else state,
        "tasks_with_supplied_fee": task_count,
        "tasks_with_unsupplied_fee": 0,
        "tasks_with_unsupplied_fee_ids": [],
        "coverage": {
            "tasks_total": task_count,
            "tasks_with_supplied_fee": task_count,
            "text": "%d of %d task(s) supplied" % (task_count, task_count),
        },
        "treatment": "fixed per filing, non-differential; not in Z, not a saving",
    }
    return block


def partial_fees(subtotal=FEE, unsupplied_ids=("TB",), tasks_total=2, amount=None,
                 state="UNCHECKED", supplied=1):
    """The block the producer writes when SOME tasks supply a fee and the rest are named."""
    return {
        "supplied_subtotal_hkd": subtotal,
        "amount_hkd": amount,
        "complete_total_state": state,
        "tasks_with_supplied_fee": supplied,
        "tasks_with_unsupplied_fee": len(unsupplied_ids),
        "tasks_with_unsupplied_fee_ids": list(unsupplied_ids),
        "coverage": {
            "tasks_total": tasks_total,
            "tasks_with_supplied_fee": supplied,
            "text": "%d of %d task(s) supplied" % (supplied, tasks_total),
        },
        "treatment": "fixed per filing, non-differential; not in Z, not a saving",
    }


def no_fees(nothing_supplied=2, amount=ABSENT, task_ids=None):
    """The block for a specification that supplies no fee at all: subtotal 0.00, no complete total."""
    unsupplied = tuple(CASE_A_TASKS[:nothing_supplied]) if task_ids is None else tuple(task_ids)
    return {
        "supplied_subtotal_hkd": 0.0,
        "amount_hkd": None if amount is ABSENT else amount,
        "complete_total_state": "UNCHECKED",
        "tasks_with_supplied_fee": 0,
        "tasks_with_unsupplied_fee": nothing_supplied,
        "tasks_with_unsupplied_fee_ids": list(unsupplied),
        "coverage": {
            "tasks_total": nothing_supplied,
            "tasks_with_supplied_fee": 0,
            "text": "0 of %d task(s) supplied" % nothing_supplied,
        },
        "treatment": "fixed per filing, non-differential; not in Z, not a saving",
    }


def case_a_record(fees=ABSENT, salary=ABSENT, incremental=True):
    """case-A's shipped result, with the two outside-Z blocks optionally replaced."""
    document = load(CASE_A_RESULT)
    report = document["cost_report"]
    if fees is not ABSENT:
        if fees is None:
            report.pop("fixed_statutory_filing_fees", None)
        else:
            report["fixed_statutory_filing_fees"] = fees
    if salary is not ABSENT:
        if salary is None:
            report.pop("committed_salary", None)
        else:
            report["committed_salary"] = salary
    if not incremental:
        report.pop("incremental_scheduling_cost", None)
    return document


def outsourced_spec():
    """One outsourced package on a permitted route: the money leaves Z as a package price, not as overtime."""
    spec = load(CASE_A_SPEC)
    spec["tasks"] = [
        {
            "task_id": "TO",
            "client_id": "C-OUT",
            "duration_hours": 6.0,
            "ready_date": "2026-12-01",
            "deadline_date": "2026-12-31",
            "outsourcing": {
                "permitted": True,
                "routes": [
                    {
                        "route_id": "R1",
                        "provider_id": "P1",
                        "package_price_hkd": 500.0,
                        "permitted": True,
                        "intake_date": "2026-12-02",
                        "promised_completion_date": "2026-12-10",
                    }
                ],
            },
        }
    ]
    spec["employees"][0]["eligible_task_ids"] = []
    return stamp(spec)


def outsourced_record(fees=ABSENT):
    """A record the checker accepts today; the fee block is added so the audit cannot reject it either."""
    schedule = [
        {
            "task_id": "TO",
            "mode": "outsourced",
            "route_id": "R1",
            "package_price_hkd": 500.0,
            "intake_date": "2026-12-02",
            "promised_completion_date": "2026-12-10",
        }
    ]
    report = {
        "incremental_scheduling_cost": {
            "objective_total_hkd": 500.0,
            "overtime_total_hkd": 0.0,
            "outsourcing_total_hkd": 500.0,
        },
        "budget_hkd": 1500.0,
        "residual_budget_hkd": 1000.0,
        "committed_salary": {
            "amount_hkd": CASE_A_SALARY,
            "employee_count_with_supplied_salary": 1,
        },
    }
    if fees is ABSENT:
        report["fixed_statutory_filing_fees"] = no_fees(nothing_supplied=1, task_ids=("TO",))
    elif fees is not None:
        report["fixed_statutory_filing_fees"] = fees
    return {"status": "FEASIBLE_NOT_PROVEN", "schedule": schedule, "cost_report": report}


# --------------------------------------------------------------------------------------------------
# reading a verdict
# --------------------------------------------------------------------------------------------------


def failure_text(verdict):
    return " ".join(str(finding.get("message") or "") for finding in verdict.get("failures") or [])


def cost_failures(verdict):
    return [f for f in verdict.get("failures") or [] if f.get("constraint") == "COST"]


def states(text, value):
    """True when `text` states `value` as a number, in any form a money renderer may produce.

    The boundaries matter: `1.11` must not satisfy a search for `1`, and `210` inside `2100` is a different
    figure. `%.2f` covers `money()`; `%g` covers a bare `Decimal` or an int count.
    """
    for form in sorted({str(value), "%.2f" % value, "%g" % value}):
        if re.search(r"(?<![\d.])%s(?![\d])" % re.escape(form), text):
            return True
    return False


class AuditCase(unittest.TestCase):
    def judge(self, spec, document):
        # The record must identify the version of the specification it claims to be a result for; the
        # fixtures edit the specification, so the binding is re-established here rather than in every test.
        document["content_hash"] = spec["content_hash"]
        document["spec_version"] = spec["spec_version"]
        return check(spec, document, require_contract=False)

    def assertClean(self, verdict, why):
        self.assertEqual(verdict["verdict"], "PASS", "%s: %s" % (why, failure_text(verdict)))
        self.assertEqual(cost_failures(verdict), [], why)

    def assertCostFailure(self, verdict, field, tampered, expected, block=None, figures=True):
        self.assertEqual(verdict["verdict"], "FAIL", "the tampering was accepted: %s" % field)
        failures = cost_failures(verdict)
        self.assertTrue(failures, "FAIL without a COST finding: %s" % failure_text(verdict))
        text = failure_text(verdict)
        self.assertIn(field, text, "the finding does not name the field it refuted")
        if block is not None:
            self.assertIn(block, text, "the finding does not name the block it refuted")
        if figures:
            self.assertTrue(states(text, tampered), "the finding does not state the reported figure %r: %s"
                            % (tampered, text))
            self.assertTrue(states(text, expected), "the finding does not state the recomputed figure %r: %s"
                            % (expected, text))


# --------------------------------------------------------------------------------------------------
# 1. positive controls — nothing valid may be newly rejected
# --------------------------------------------------------------------------------------------------


class ValidRecordsStillPass(AuditCase):
    def test_a_clean_record_with_a_complete_fee_set_passes(self):
        spec = spec_with_fees((FEE, FEE))
        verdict = self.judge(spec, case_a_record(fees=complete_fees()))
        self.assertClean(verdict, "a complete, correctly totalled fee set was rejected")
        # and COST really compared: it is not silently unchecked
        self.assertIn("COST", verdict["checks_run"])
        self.assertEqual([entry for entry in verdict["checks_unchecked"] if entry["check"] == "COST"], [])

    def test_a_fee_of_one_hundred_and_five_point_zero_five_is_not_rejected(self):
        # 105.05 is a whole number of cents but not a whole number of dollars: the figure the producer
        # writes for the subtotal is 210.1 (a float), which is 210.10 at cent precision.
        spec = spec_with_fees((105.05, 105.05))
        verdict = self.judge(spec, case_a_record(fees=complete_fees(subtotal=105.05 * 2)))
        self.assertClean(verdict, "a two-decimal fee of 105.05 per task was rejected")

    def test_a_float_noisy_subtotal_is_accepted_at_cent_precision(self):
        # float(0.1)+float(0.2) is 0.30000000000000004: representation noise, not a difference of money.
        # Cent precision removes the noise and nothing else; a real error is at least one cent.
        spec = spec_with_fees((105.05, 105.05))
        Block = complete_fees(subtotal=210.10000000000002)
        verdict = self.judge(spec, case_a_record(fees=Block))
        self.assertClean(verdict, "float representation noise in the subtotal was read as a misstatement")

    def test_a_specification_that_supplies_no_fee_neither_fails_nor_claims_a_total(self):
        spec = spec_with_fees((None, None))
        verdict = self.judge(spec, case_a_record(fees=no_fees()))
        self.assertClean(verdict, "a record that honestly declines to total an unsupplied fee was rejected")

    def test_an_honest_partial_fee_set_passes(self):
        spec = spec_with_fees((FEE, None))
        verdict = self.judge(spec, case_a_record(fees=partial_fees()))
        self.assertClean(verdict, "an honest partial fee set (1 of 2 supplied, total withheld) was rejected")

    def test_a_valid_outsourced_record_is_not_newly_rejected(self):
        spec = outsourced_spec()
        verdict = self.judge(spec, outsourced_record())
        self.assertNotEqual(verdict["verdict"], "FAIL",
                            "a valid outsourced record was rejected: %s" % failure_text(verdict))
        self.assertEqual(cost_failures(verdict), [])


# --------------------------------------------------------------------------------------------------
# 2. negative controls — the four tamperings from the reproduction, plus the two fee-total rules
# --------------------------------------------------------------------------------------------------


class MisstatedFeeLinesFail(AuditCase):
    def test_a_wrong_subtotal_fails(self):
        spec = spec_with_fees((FEE, FEE))
        block = complete_fees()
        block["supplied_subtotal_hkd"] = 1.11
        verdict = self.judge(spec, case_a_record(fees=block))
        self.assertCostFailure(verdict, "supplied_subtotal_hkd", 1.11, FEE_SUBTOTAL,
                               block="fixed_statutory_filing_fees")

    def test_a_wrong_complete_total_fails(self):
        spec = spec_with_fees((FEE, FEE))
        verdict = self.judge(spec, case_a_record(fees=complete_fees(amount=1.12)))
        self.assertCostFailure(verdict, "amount_hkd", 1.12, FEE_SUBTOTAL,
                               block="fixed_statutory_filing_fees")

    def test_a_partial_set_claiming_a_complete_total_fails(self):
        # One task supplies no fee, so 105.00 is a SUBTOTAL. Presenting it as the complete total is the
        # "never total a missing fee as 0" rule applied to the record, not only to the report.
        spec = spec_with_fees((FEE, None))
        verdict = self.judge(spec, case_a_record(
            fees=partial_fees(amount=FEE, state="SUPPLIED")))
        # The figures here are the honest ones; what is wrong is the CLAIM that they are complete, so the
        # finding must name the state, the task whose fee is missing, and the state the record should carry.
        self.assertCostFailure(verdict, "complete_total_state", 0, 0,
                               block="fixed_statutory_filing_fees", figures=False)
        text = failure_text(verdict)
        self.assertIn("TB", text, "the finding does not name the task whose fee is missing")
        self.assertIn("UNCHECKED", text, "the finding does not say what the complete total must be")

    def test_a_missing_fee_totalled_as_zero_fails(self):
        spec = spec_with_fees((None, None))
        verdict = self.judge(spec, case_a_record(fees=no_fees(amount=0.0)))
        self.assertEqual(verdict["verdict"], "FAIL",
                         "a record that totalled an unsupplied fee as 0.00 was accepted")
        self.assertTrue(cost_failures(verdict), failure_text(verdict))
        self.assertIn("amount_hkd", failure_text(verdict))

    def test_a_wrong_count_of_supplied_fees_fails(self):
        spec = spec_with_fees((FEE, None))
        block = partial_fees()
        block["tasks_with_supplied_fee"] = 2
        block["coverage"]["tasks_with_supplied_fee"] = 2
        verdict = self.judge(spec, case_a_record(fees=block))
        self.assertCostFailure(verdict, "tasks_with_supplied_fee", 2, 1,
                               block="fixed_statutory_filing_fees")


class MisstatedSalaryLineFails(AuditCase):
    def test_a_wrong_committed_salary_fails(self):
        spec = spec_with_fees((FEE, FEE))
        verdict = self.judge(spec, case_a_record(
            fees=complete_fees(),
            salary={"amount_hkd": 1.13, "employee_count_with_supplied_salary": 1}))
        self.assertCostFailure(verdict, "amount_hkd", 1.13, CASE_A_SALARY, block="committed_salary")

    def test_a_wrong_count_of_salaried_employees_fails(self):
        spec = spec_with_fees((FEE, FEE))
        verdict = self.judge(spec, case_a_record(
            fees=complete_fees(),
            salary={"amount_hkd": CASE_A_SALARY, "employee_count_with_supplied_salary": 99}))
        self.assertCostFailure(verdict, "employee_count_with_supplied_salary", 99, 1,
                               block="committed_salary")


if __name__ == "__main__":
    unittest.main()
