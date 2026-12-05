"""The vendored checker must pass the shipped result and refute tampered copies of it.

This does not need COPT: it reads `examples/case-01/expected/result.json`, which was produced once
by a COPT run and is shipped as the expected artefact. No solver object is created here.

    python3 -m unittest discover -s tests -v
"""

import copy
import json
import os
import sys
import unittest

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

from regufin.verify import check  # noqa: E402

EXAMPLE_SPEC = os.path.join(SKILL_ROOT, "examples", "case-01", "spec.json")
EXAMPLE_RESULT = os.path.join(SKILL_ROOT, "examples", "case-01", "expected", "result.json")


def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def failure_text(verdict):
    return " ".join(
        "%s %s %s" % (f.get("constraint") or f.get("check"), f.get("detail") or f.get("message"), f.get("key") or "")
        for f in verdict.get("failures") or []
    )


class ShippedResultVerifies(unittest.TestCase):
    def test_expected_result_passes_every_check(self):
        verdict = check(load(EXAMPLE_SPEC), load(EXAMPLE_RESULT))
        self.assertEqual(verdict["verdict"], "PASS", failure_text(verdict))
        self.assertEqual(verdict["failures"], [])
        self.assertEqual(verdict["checks_unchecked"], [])
        self.assertEqual(len(verdict["checks_run"]), 12)


class TamperingIsCaught(unittest.TestCase):
    def tampered(self, function):
        document = copy.deepcopy(load(EXAMPLE_RESULT))
        function(document)
        return check(load(EXAMPLE_SPEC), document)

    def test_inflated_incremental_cost_fails(self):
        def inflate(document):
            block = document["cost_report"]["incremental_scheduling_cost"]
            block["objective_total_hkd"] = float(block["objective_total_hkd"]) + 1.0
        verdict = self.tampered(inflate)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("COST", failure_text(verdict))

    def test_wrong_overtime_attribution_fails(self):
        def misattribute(document):
            for record in document["schedule"]:
                if record.get("task_id") == "TB":
                    record["overtime_hours_attributed"] = "1.0"
        verdict = self.tampered(misattribute)
        self.assertEqual(verdict["verdict"], "FAIL")

    def test_dropping_a_task_fails(self):
        def drop(document):
            document["schedule"] = [r for r in document["schedule"] if r.get("task_id") != "TB"]
        verdict = self.tampered(drop)
        self.assertEqual(verdict["verdict"], "FAIL")
        # the checker names the missing package rather than only counting a discrepancy
        self.assertIn("TB", failure_text(verdict))

    def test_a_result_with_no_schedule_is_not_called_pass(self):
        def strip(document):
            document["schedule"] = []
            document["status"] = "INFEASIBLE_PROVEN"
        verdict = self.tampered(strip)
        self.assertNotEqual(verdict["verdict"], "PASS")

    def test_a_result_for_another_specification_version_is_stale_not_verified(self):
        document = copy.deepcopy(load(EXAMPLE_RESULT))
        document["spec_version"] = "spec-9999"
        verdict = check(load(EXAMPLE_SPEC), document)
        self.assertEqual(verdict["verdict"], "INVALID_INPUT")
        self.assertIn("STALE_INPUT", failure_text(verdict))

    def test_a_rewritten_specification_is_refused_before_any_check_runs(self):
        specification = copy.deepcopy(load(EXAMPLE_SPEC))
        specification["spec_version"] = "spec-9999"
        verdict = check(specification, load(EXAMPLE_RESULT))
        self.assertEqual(verdict["verdict"], "INVALID_INPUT")
        self.assertIn("HASH_MISMATCH", failure_text(verdict))
        self.assertEqual(verdict["checks_run"], [])


if __name__ == "__main__":
    unittest.main()
