"""The four cost terms are checked, not trusted: a tampered leaf is refused by the cost rule itself.

`benchmark-five-cases/E/` is the only shipped case whose optimum makes all four cost terms non-zero
(`Z = 980.00 = 100.00 overtime + 600.00 outsourcing + 50.00 surcharge + 230.00 internal processing`),
so it is the only place where dropping a leaf is observable. The recorded result
`benchmark-five-cases/E/copt.json` is used as the base document; every assertion below starts from a
fresh in-memory copy of it.

Each tamper must fail *because the recomputation disagrees with the reported cost* -- a `COST`
violation carrying the field name and both figures -- and not because the document became unreadable.
That distinction is asserted, not assumed: the test also requires `malformed == []` and a non-empty
`checks_run`, so a parse error or an early abort cannot masquerade as a cost failure.

Offline: the checker only -- no COPT, no solver, no network.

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

CASE_E = os.path.join(SKILL_ROOT, "benchmark-five-cases", "E")
SPEC = os.path.join(CASE_E, "spec.json")
RECORDED = os.path.join(CASE_E, "copt.json")


def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def base_result():
    return copy.deepcopy(load(RECORDED))


def tamper(result, value, *path):
    """Set one leaf of the recorded result, leaving every other byte as recorded."""
    node = result
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return result


def cost_failures(verdict):
    return [f for f in verdict.get("failures") or [] if f.get("constraint") == "COST"]


class CostLeavesAreRecomputed(unittest.TestCase):
    def setUp(self):
        self.spec = load(SPEC)

    def assertRefusedOnCost(self, verdict, field):
        """The verdict must be a cost disagreement, not an unreadable document."""
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertEqual(verdict["reason_class"], "schedule_violation")
        self.assertEqual(verdict.get("malformed"), [],
                         "the document must stay readable: %r" % (verdict.get("malformed"),))
        self.assertTrue(verdict.get("checks_run"),
                        "the checker aborted before running any check")
        failures = cost_failures(verdict)
        self.assertTrue(failures, "no COST failure in %r" % (verdict.get("failures"),))
        self.assertTrue(any(field in f.get("message", "") for f in failures),
                        "no COST failure names %s: %r" % (field, failures))
        return failures[0]

    def test_the_recorded_result_is_accepted(self):
        verdict = check(copy.deepcopy(self.spec), base_result())
        self.assertEqual(verdict["verdict"], "PASS")
        self.assertEqual(verdict["reason_class"], "accepted_optimal")
        self.assertEqual(verdict.get("failures"), [])
        self.assertEqual(len(verdict["checks_run"]), 12)

    def test_a_zeroed_surcharge_is_refused(self):
        result = tamper(base_result(), 0.0, "cost_report", "incremental_scheduling_cost",
                        "surcharge_total_hkd")
        failure = self.assertRefusedOnCost(check(copy.deepcopy(self.spec), result),
                                           "surcharge_total_hkd")
        self.assertEqual(failure["measured"], "0.00")
        self.assertEqual(failure["limit"], "50.00")

    def test_a_zeroed_internal_processing_cost_is_refused(self):
        result = tamper(base_result(), 0.0, "cost_report", "incremental_scheduling_cost",
                        "internal_processing_total_hkd")
        failure = self.assertRefusedOnCost(check(copy.deepcopy(self.spec), result),
                                           "internal_processing_total_hkd")
        self.assertEqual(failure["measured"], "0.00")
        self.assertEqual(failure["limit"], "230.00")

    def test_an_objective_that_disagrees_with_its_own_terms_is_refused(self):
        """980.00 reported where the four components still add up to 900.00 is not accepted."""
        result = tamper(base_result(), 900.0, "cost_report", "incremental_scheduling_cost",
                        "objective_total_hkd")
        failure = self.assertRefusedOnCost(check(copy.deepcopy(self.spec), result),
                                           "objective_total_hkd")
        self.assertEqual(failure["measured"], "900.00")
        self.assertEqual(failure["limit"], "980.00")


if __name__ == "__main__":
    unittest.main()
