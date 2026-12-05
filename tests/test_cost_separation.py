"""The three cost lines must stay three lines, and an unsupplied fee must never become 0.

Offline: it feeds `scripts/summarise.py` hand-built result documents, so no COPT run is involved.

    python3 -m unittest discover -s tests -v
"""

import importlib.util
import os
import sys
import unittest
from decimal import Decimal

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUMMARISE = os.path.join(SKILL_ROOT, "scripts", "summarise.py")


def load_summarise():
    spec = importlib.util.spec_from_file_location("regufin_scheduler_summarise", SUMMARISE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def payload(fees=None, unsupplied=2, objective="400.10", overtime="400.10", outsourcing="0.00",
            salary="20000.00", budget="1500.00", residual="1099.90"):
    report = {
        "committed_salary": {"amount_hkd": salary, "employee_count_with_supplied_salary": 1},
        "fixed_statutory_filing_fees": {
            "amount_hkd": fees,
            "tasks_with_supplied_fee": 0 if fees is None else 2,
            "tasks_with_unsupplied_fee": unsupplied,
        },
        "incremental_scheduling_cost": {
            "objective_total_hkd": objective,
            "overtime_total_hkd": overtime,
            "outsourcing_total_hkd": outsourcing,
        },
        "budget_hkd": budget,
        "residual_budget_hkd": residual,
    }
    return {"status": "OPTIMAL_PROVEN", "cost_report": report}


class ThreeLines(unittest.TestCase):
    def setUp(self):
        self.module = load_summarise()

    def test_z_holds_only_overtime_and_outsourcing(self):
        rows = self.module.collect(payload())
        self.assertEqual(rows["objective_total"], "400.10")
        self.assertEqual(rows["overtime_total"], "400.10")
        self.assertEqual(rows["outsourcing_total"], "0.00")
        # the salary and the fee are carried, but in their own keys
        self.assertEqual(rows["committed_salary"], "20000.00")
        self.assertNotIn("20000", rows["objective_total"])

    def test_unsupplied_fee_is_unchecked_not_zero(self):
        text = self.module.as_text(self.module.collect(payload(fees=None)))
        fee_line = [line for line in text.splitlines() if "statutory filing fees" in line][0]
        self.assertIn("UNCHECKED", fee_line)
        self.assertNotIn(" 0.00", fee_line)

    def test_supplied_fee_is_reported_separately_from_z(self):
        rows = self.module.collect(payload(fees="105.00", unsupplied=0))
        text = self.module.as_text(rows)
        self.assertIn("105.00", text)
        self.assertEqual(rows["objective_total"], "400.10")

    def test_money_is_decimal_not_binary_float(self):
        # 0.1 + 0.2 in binary floating point is 0.30000000000000004; Decimal keeps 0.30
        rows = self.module.collect(payload(objective="0.30", overtime="0.30", outsourcing="0.00"))
        self.assertEqual(rows["objective_total"], "0.30")
        self.assertEqual(Decimal(rows["objective_total"]), Decimal("0.30"))

    def test_no_cost_report_is_refused_rather_than_reported_as_zero(self):
        text = self.module.as_text(self.module.collect({"status": "INFEASIBLE_PROVEN"}))
        self.assertIn("UNCHECKED", text)


if __name__ == "__main__":
    unittest.main()
