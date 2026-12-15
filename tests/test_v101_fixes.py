"""Regression tests for the two defects the instructor's v1.0.0 review named (V101-1).

Defect 1 — the outsourced readiness leg. `check_dates` compared only the intake date the *candidate* chose to
state, so a record that declared `outsourced`, named an approved route whose `intake_date` precedes the task's
`ready_date`, and omitted `intake_date` itself came back PASS with `C` listed in `checks_run`: executed, and
compared nothing. The authoritative date is the one the specification approved for the selected route.

Defect 2 — the infeasibility certificates. Their budget knapsack (and their forced-cost lower bound) priced a
route at `route.price`, while the atomic search bills `effective_price + surcharge`. On the professor's
instance — list 1000.00, override 600.00, surcharge 50.00, billed 650.00, budget 980.00, 232 h against a 184 h
ceiling — the certificate proved emptiness for a question nobody asked; and because `corroborate` accepted a
non-empty certificate list as corroboration, a *truncated* search certified that false claim. Two directions
are pinned down here: the certificate must bill what the search bills, and an incomplete search may only lean
on a certificate that still re-derives from the inputs.

Offline: no COPT, no network.
"""

import os
import sys
import unittest
from decimal import Decimal

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

import regufin.verify.infeasible as infeasible  # noqa: E402
from regufin.validate.checks import compute_content_hash  # noqa: E402
from regufin.verify import check, infeasibility_certificates  # noqa: E402
from regufin.verify.derive import ParameterSet  # noqa: E402


def stamp(spec):
    spec["content_hash"] = compute_content_hash(spec)
    return spec


def failures_of(verdict):
    return [(finding.get("constraint"), finding.get("message") or "") for finding in verdict["failures"]]


def unreproducible_certificate():
    """The certificate the pre-fix code emitted: the budget knapsack filled at the list price."""
    return [
        {
            "kind": "capacity_budget_joint",
            "constraint": "D+G",
            "task": None,
            "arithmetic": "the approved budget 980.00 lifts at most 0.00 h off the in-house side "
            "(outsourcing candidates: H 200.00 h at 1000.00)",
        }
    ]


# --------------------------------------------------------------------------------------------------
# Defect 1 -- the outsourced readiness date comes from the approved route
# --------------------------------------------------------------------------------------------------

def intake_spec(route_intake, ready="2026-12-02", deadline="2026-12-31", completion="2026-12-10"):
    """One 6 h package, outsourced through a single approved route whose intake the test chooses."""
    return stamp(
        {
            "spec_version": "v101-intake",
            "schema_version": "0.1.0",
            "status": "confirmed",
            "confirmed_at": "2026-12-15T00:00:00+08:00",
            "confirmed_by": "test-only:v101-intake",
            "currency": "HKD",
            "hours_unit": "decimal_hours",
            "planning_window": {"start_date": "2026-12-01", "end_date": "2026-12-31"},
            "calendar": {"working_weekdays": [1, 2, 3, 4, 5], "non_working_dates": []},
            "budget": {"approved_amount_hkd": 100000.0},
            "employees": [
                {
                    "employee_id": "E1",
                    "regular_hours_per_day": 8.0,
                    "overtime_cap_hours": 0.0,
                    "eligible_task_ids": ["T1"],
                    "authorised": True,
                    "unavailable_dates": [],
                    "salary_hkd_per_period": 20000.0,
                }
            ],
            "tasks": [
                {
                    "task_id": "T1",
                    "client_id": "C1",
                    "duration_hours": 6.0,
                    "ready_date": ready,
                    "deadline_date": deadline,
                    "outsourcing": {
                        "permitted": True,
                        "routes": [
                            {
                                "route_id": "R1",
                                "provider_id": "P1",
                                "package_price_hkd": 500.0,
                                "permitted": True,
                                "intake_date": route_intake,
                                "promised_completion_date": completion,
                            }
                        ],
                    },
                }
            ],
        }
    )


def outsourced_candidate(intake="2026-12-01", route_id="R1", completion="2026-12-10"):
    entry = {
        "task_id": "T1",
        "mode": "outsourced",
        "route_id": route_id,
        "package_price_hkd": 500.0,
        "promised_completion_date": completion,
    }
    if intake is not None:
        entry["intake_date"] = intake
    return {
        "status": "FEASIBLE_NOT_PROVEN",
        "schedule": [entry],
        "cost_report": {
            "incremental_scheduling_cost": {
                "objective_total_hkd": 500.0,
                "overtime_total_hkd": 0.0,
                "outsourcing_total_hkd": 500.0,
            },
            "budget_hkd": 100000.0,
            "residual_budget_hkd": 99500.0,
        },
    }


class OutsourcingIntakeReadiness(unittest.TestCase):
    def test_the_defect_a_record_that_omits_the_date_is_still_judged_against_the_route(self):
        # route intake 2026-12-01, ready 2026-12-02, the record states no intake_date at all.
        verdict = check(intake_spec("2026-12-01"), outsourced_candidate(intake=None), require_contract=False)
        self.assertEqual(verdict["verdict"], "FAIL")
        letters = [letter for letter, _ in failures_of(verdict)]
        self.assertIn("C", letters)
        text = " ".join(message for _, message in failures_of(verdict))
        self.assertIn("2026-12-01", text)
        self.assertIn("2026-12-02", text)

    def test_stating_the_route_intake_does_not_rescue_the_same_instance(self):
        verdict = check(intake_spec("2026-12-01"), outsourced_candidate(intake="2026-12-01"), require_contract=False)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("C", [letter for letter, _ in failures_of(verdict)])

    def test_positive_control_omitting_the_date_is_fine_when_the_route_is_ready_in_time(self):
        # Same omission, but the approved route's intake_date is exactly the ready_date: nothing is wrong, and
        # the omission alone must not be turned into a failure.
        verdict = check(intake_spec("2026-12-02"), outsourced_candidate(intake=None), require_contract=False)
        self.assertNotEqual(verdict["verdict"], "FAIL")
        self.assertEqual(failures_of(verdict), [])

    def test_a_stated_intake_that_contradicts_the_route_is_still_refused(self):
        verdict = check(intake_spec("2026-12-02"), outsourced_candidate(intake="2026-12-05"), require_contract=False)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("E", [letter for letter, _ in failures_of(verdict)])

    def test_a_route_handing_over_after_the_deadline_is_refused_with_the_date_omitted(self):
        # G1: the approved route hands over on 12-06 while the deadline is 12-05, so no schedule can be
        # prepared through it. The record states no intake_date, which is exactly how this used to pass:
        # C saw a hand-over that was "ready" and B saw a completion that was "on time".
        spec = intake_spec("2026-12-06", ready="2026-12-01", deadline="2026-12-05", completion="2026-12-05")
        verdict = check(spec, outsourced_candidate(intake=None, completion="2026-12-05"), require_contract=False)
        self.assertEqual(verdict["verdict"], "FAIL")
        letters = [letter for letter, _ in failures_of(verdict)]
        self.assertIn("E", letters)
        text = " ".join(message for _, message in failures_of(verdict))
        self.assertIn("2026-12-06", text)
        self.assertIn("2026-12-05", text)

    def test_positive_control_a_route_handing_over_on_the_deadline_is_accepted(self):
        spec = intake_spec("2026-12-05", ready="2026-12-01", deadline="2026-12-05", completion="2026-12-05")
        verdict = check(spec, outsourced_candidate(intake=None, completion="2026-12-05"), require_contract=False)
        self.assertNotEqual(verdict["verdict"], "FAIL")
        self.assertEqual(failures_of(verdict), [])

    def test_c_is_unchecked_rather_than_executed_when_no_hand_over_date_exists(self):
        # An unknown route and no stated intake_date: there is no hand-over date to compare, so C must be
        # reported unchecked with a reason — not listed as executed having compared nothing.
        verdict = check(intake_spec("2026-12-02"), outsourced_candidate(intake=None, route_id="RX"), require_contract=False)
        unchecked = {entry["check"]: entry["reason"] for entry in verdict["checks_unchecked"]}
        self.assertIn("C", unchecked)
        self.assertNotIn("C", verdict["checks_run"])
        self.assertIn("intake_date", unchecked["C"])


# --------------------------------------------------------------------------------------------------
# Defect 2 -- certificates bill what the search bills, and a truncated search needs a reproduced proof
# --------------------------------------------------------------------------------------------------

SMALL = ["S1", "S2", "S3", "S4"]


def professor_spec(budget="980.00", list_price=1000.0, override=600.0, surcharge=50.0, hours=200.0):
    """The instructor's instance: a 200 h package no day ceiling can hold, plus 32 h of small work.

    232 h against a 184 h ceiling, so with outsourcing priced out of reach the window is short. Priced at the
    list figure the budget cannot lift the package (1000.00 > 980.00); priced at what selecting the route
    actually bills — 600.00 override + 50.00 surcharge = 650.00 — it can, and the instance is feasible.
    """
    tasks = [
        {
            "task_id": "H",
            "client_id": "CH",
            "duration_hours": hours,
            "ready_date": "2026-12-01",
            "deadline_date": "2026-12-31",
            "outsourcing": {
                "permitted": True,
                "price_override_hkd": override,
                "routes": [
                    {
                        "route_id": "RH",
                        "provider_id": "P1",
                        "package_price_hkd": list_price,
                        "surcharge_hkd": surcharge,
                        "intake_date": "2026-12-01",
                        "promised_completion_date": "2026-12-31",
                        "permitted": True,
                    }
                ],
            },
        }
    ]
    for task_id in SMALL:
        tasks.append(
            {
                "task_id": task_id,
                "client_id": "C" + task_id,
                "duration_hours": 8.0,
                "ready_date": "2026-12-01",
                "deadline_date": "2026-12-31",
            }
        )
    return stamp(
        {
            "spec_version": "v101-certificate",
            "schema_version": "0.1.0",
            "status": "confirmed",
            "confirmed_at": "2026-12-15T00:00:00+08:00",
            "confirmed_by": "test-only:v101-certificate",
            "currency": "HKD",
            "hours_unit": "decimal_hours",
            "planning_window": {"start_date": "2026-12-01", "end_date": "2026-12-31"},
            "calendar": {"working_weekdays": [1, 2, 3, 4, 5], "non_working_dates": []},
            "budget": {"approved_amount_hkd": float(Decimal(budget))},
            "employees": [
                {
                    "employee_id": "E1",
                    "regular_hours_per_day": 8.0,
                    "overtime_cap_hours": 0.0,
                    "eligible_task_ids": ["H"] + SMALL,
                    "authorised": True,
                    "unavailable_dates": [],
                    "salary_hkd_per_period": 20000.0,
                }
            ],
            "tasks": tasks,
        }
    )


class _TruncatedSearch(object):
    """Force the search-limit fallback by capping the module's own search at `node_cap` nodes.

    Nothing else is replaced: the certificates, the money rule and `corroborate` are the shipped ones, so what
    is exercised is the real fallback branch rather than a stand-in for it.
    """

    def __init__(self, node_cap):
        self.node_cap = node_cap
        self.original = None

    def __enter__(self):
        self.original = infeasible.enumerate_atomic_schedules
        original = self.original
        node_cap = self.node_cap

        def truncated(parameters, node_cap_override=None):
            return original(parameters, node_cap=node_cap)

        infeasible.enumerate_atomic_schedules = truncated
        return self

    def __exit__(self, *_exc):
        infeasible.enumerate_atomic_schedules = self.original
        return False


class CertificateMoneyAndTruncation(unittest.TestCase):
    def test_the_budget_knapsack_bills_the_effective_override_plus_surcharge(self):
        parameters = ParameterSet(professor_spec())
        task = parameters.task("H")
        route = task.route("RH")
        self.assertEqual(task.billed_outsourcing_cost(route), Decimal("650.00"))
        # 650.00 <= 980.00, so the budget can lift the package and no certificate may claim it cannot.
        self.assertEqual(infeasibility_certificates(parameters), [])

    def test_a_truncated_search_cannot_lean_on_a_certificate_that_does_not_re_derive(self):
        parameters = ParameterSet(professor_spec())
        with _TruncatedSearch(node_cap=0):
            result = infeasible.corroborate(parameters, unreproducible_certificate(), "INFEASIBLE_PROVEN")
        self.assertEqual(result["verdict"], "INFEASIBILITY_ASSERTED_UNPROVEN")
        self.assertEqual(result["corroboration"]["certificates_reproduced"], [])
        self.assertFalse(result["corroboration"]["enumeration"]["exhaustive"])

    def test_a_truncated_search_still_corroborates_on_a_certificate_that_does_re_derive(self):
        # Mirror direction: the override is ABOVE the list price, so the package really is out of the budget's
        # reach and the certificate is sound. The fallback must still work here — the fix must not simply
        # refuse every certificate.
        parameters = ParameterSet(professor_spec(budget="1100.00", override=1200.0))
        certificates = infeasibility_certificates(parameters)
        self.assertTrue(certificates)
        text = " ".join(certificate["arithmetic"] for certificate in certificates)
        self.assertIn("1250.00", text)  # 1200 override + 50 surcharge, never the 1000.00 list figure
        with _TruncatedSearch(node_cap=0):
            result = infeasible.corroborate(parameters, certificates, "INFEASIBLE_PROVEN")
        self.assertEqual(result["verdict"], "INFEASIBILITY_CORROBORATED")
        self.assertTrue(result["corroboration"]["certificates_reproduced"])

    def test_a_witness_in_the_search_refutes_the_claim_the_certificate_made(self):
        # The instance the false certificate called empty is feasible: H outsourced at 650.00 and the four
        # small packages in house on 32 h of the 184 h ceiling.
        parameters = ParameterSet(professor_spec())
        enumeration = infeasible.enumerate_atomic_schedules(parameters)
        self.assertIsNotNone(enumeration["feasible_example"])
        result = infeasible.corroborate(parameters, unreproducible_certificate(), "INFEASIBLE_PROVEN")
        self.assertEqual(result["verdict"], "FAIL")
        self.assertEqual(result["reason_class"], "claim_refuted")


if __name__ == "__main__":
    unittest.main()
