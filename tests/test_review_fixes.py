"""FT-17 regression tests: the weekly overtime cap, the outsourced completion day, the money an
infeasibility proof is allowed to assume, and a partial statutory-fee total.

These are the checks the professor's review asked for (FT-17 items A, B and D). Each test names the
behaviour it pins down and fails on the defect it was written for:

* A1 — a week whose days are each inside the daily cap but whose overtime sum is over the WEEKLY cap is
  refused, and the refusal is computed from the hours the checker re-derived, not from anything the
  producer reported;
* A2 — an outsourced completion day that the selected route never promised is refused, including the case
  where the record states none at all;
* B — the infeasibility enumeration bills the same four terms the checker bills (override replaces list,
  surcharge only for the selected route, internal processing only in house), so the E case at 979.99 has no
  witness and the claim is corroborated by exhaustion instead of being asserted;
* D — supplied fees produce a subtotal, the tasks with no fee are named, coverage is stated, and the
  COMPLETE total stays UNCHECKED. A missing fee is never counted as 0.

Offline: no COPT, no network.
"""

import copy
import importlib.util
import subprocess
import json
import os
import sys
import unittest
from decimal import Decimal
from types import SimpleNamespace

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

from regufin.validate.checks import compute_content_hash  # noqa: E402
from regufin.verify import check  # noqa: E402
from regufin.verify.derive import ParameterSet  # noqa: E402
from regufin.verify.infeasible import _billed, enumerate_atomic_schedules  # noqa: E402

# `regufin.model.optimizer` imports coptpy when the module is imported, so `_cost_report` is imported inside the
# one test class that needs it and nowhere else. A module-level import here made the whole file uncollectable in
# an interpreter without COPT (measured: clean venv, `import coptpy` -> ModuleNotFoundError, suite rc=1). FT-20.

CASE_A_SPEC = os.path.join(SKILL_ROOT, "examples", "case-A", "spec.json")
CASE_A_RESULT = os.path.join(SKILL_ROOT, "examples", "case-A", "expected", "result.json")
CASE_E_SPEC = os.path.join(SKILL_ROOT, "benchmark-five-cases", "E", "spec.json")
SUMMARISE = os.path.join(SKILL_ROOT, "scripts", "summarise.py")


def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def stamp(spec):
    """Re-seal a fixture the tests edited, exactly as the package stamps a confirmation."""
    spec["content_hash"] = compute_content_hash(spec)
    return spec


def failure_text(verdict):
    return " ".join(str(f.get("detail") or f.get("message") or "") for f in verdict.get("failures") or [])


def load_summarise():
    spec = importlib.util.spec_from_file_location("regufin_scheduler_summarise_ft17", SUMMARISE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------------------------------
# A1 -- the weekly overtime cap
# --------------------------------------------------------------------------------------------------

def weekly_spec(cap_week, partitions=None):
    """Four 10 h packages on four days of one week: 2 h of overtime each, 8 h for the week."""
    days = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
    spec = load(CASE_A_SPEC)
    spec["planning_window"] = {"start_date": "2026-12-01", "end_date": "2026-12-04"}
    spec["calendar"] = {
        "working_weekdays": [1, 2, 3, 4, 5],
        "non_working_dates": [],
        "week_partition": (
            [{"date": day, "week_id": "W1"} for day in days] if partitions is None else partitions
        ),
    }
    employee = spec["employees"][0]
    employee["eligible_task_ids"] = ["T1", "T2", "T3", "T4"]
    employee["overtime_cap_hours"] = 2.0
    employee["overtime_rate_hkd_per_hour"] = 200.0
    employee["overtime_cap_hours_per_week"] = cap_week
    spec["tasks"] = [
        {
            "task_id": "T%d" % (index + 1),
            "client_id": "C%d" % (index + 1),
            "duration_hours": 10.0,
            "ready_date": "2026-12-01",
            "deadline_date": "2026-12-04",
        }
        for index in range(4)
    ]
    spec["budget"] = {"approved_amount_hkd": 100000.0}
    return stamp(spec)


def weekly_candidate(spec, overtime_reported="2.0", days=None):
    days = days or [entry["date"] for entry in spec["calendar"]["week_partition"]]
    schedule = [
        {
            "task_id": "T%d" % (index + 1),
            "mode": "in_house",
            "employee_id": "E1",
            "work_date": day,
            "hours": 10.0,
            "overtime_hours_attributed": 2.0,
        }
        for index, day in enumerate(days)
    ]
    utilisation = [
        {
            "employee_id": "E1",
            "work_date": day,
            "workload_hours": 10.0,
            "overtime_hours": overtime_reported,
            "overtime_cost_hkd": 400.0,
        }
        for day in days
    ]
    return {
        "status": "FEASIBLE_NOT_PROVEN",
        "schedule": schedule,
        "utilisation": utilisation,
        "cost_report": {
            "incremental_scheduling_cost": {
                "objective_total_hkd": 1600.0,
                "overtime_total_hkd": 1600.0,
                "outsourcing_total_hkd": 0.0,
            },
            "budget_hkd": 100000.0,
            "residual_budget_hkd": 98400.0,
        },
    }


class WeeklyOvertimeCap(unittest.TestCase):
    def test_week_over_cap_fails_even_though_every_day_is_inside_its_own_cap(self):
        spec = weekly_spec(3.0)
        verdict = check(spec, weekly_candidate(spec), require_contract=False)
        text = failure_text(verdict)
        self.assertEqual(verdict["verdict"], "FAIL", "a 8 h week against a 3 h weekly cap was accepted")
        self.assertIn("overtime_cap_hours_per_week", text)
        self.assertIn("W1", text)

    def test_the_same_week_is_accepted_when_the_weekly_cap_allows_it(self):
        spec = weekly_spec(8.0)
        verdict = check(spec, weekly_candidate(spec), require_contract=False)
        self.assertNotIn("overtime_cap_hours_per_week", failure_text(verdict))

    def test_a_weekly_cap_without_a_usable_week_boundary_is_not_treated_as_satisfied(self):
        spec = weekly_spec(3.0, partitions=[])
        days = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
        verdict = check(spec, weekly_candidate(spec, days=days), require_contract=False)
        text = failure_text(verdict)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("week_partition", text)

    def test_the_week_total_ignores_the_attribution_the_producer_reported(self):
        # The record claims 0 h overtime on every day while the schedule books 10 h against an 8 h day.
        # The weekly finding must still fire, because the hours are re-derived from the schedule.
        spec = weekly_spec(3.0)
        verdict = check(spec, weekly_candidate(spec, overtime_reported="0.0"), require_contract=False)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("overtime_cap_hours_per_week", failure_text(verdict))


# --------------------------------------------------------------------------------------------------
# A2 -- the outsourced completion day comes from the selected approved route
# --------------------------------------------------------------------------------------------------

def outsourced_spec():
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


def outsourced_candidate(completion, intake="2026-12-02"):
    entry = {
        "task_id": "TO",
        "mode": "outsourced",
        "route_id": "R1",
        "package_price_hkd": 500.0,
        "intake_date": intake,
        "promised_completion_date": completion,
    }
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


class OutsourcedCompletionDay(unittest.TestCase):
    def test_completion_earlier_than_the_quotation_promised_is_refused(self):
        spec = outsourced_spec()
        verdict = check(spec, outsourced_candidate("2026-12-05"), require_contract=False)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("2026-12-10", failure_text(verdict))

    def test_completion_later_than_the_quotation_promised_is_refused(self):
        spec = outsourced_spec()
        verdict = check(spec, outsourced_candidate("2026-12-20"), require_contract=False)
        self.assertEqual(verdict["verdict"], "FAIL")

    def test_a_record_that_states_no_completion_day_is_refused(self):
        spec = outsourced_spec()
        candidate = outsourced_candidate("2026-12-10")
        del candidate["schedule"][0]["promised_completion_date"]
        verdict = check(spec, candidate, require_contract=False)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("promised_completion_date", failure_text(verdict))

    def test_the_route_promise_itself_is_accepted(self):
        spec = outsourced_spec()
        verdict = check(spec, outsourced_candidate("2026-12-10"), require_contract=False)
        self.assertNotIn("promised_completion_date", failure_text(verdict))


# --------------------------------------------------------------------------------------------------
# B -- the infeasibility enumeration prices the same four terms the checker bills
# --------------------------------------------------------------------------------------------------

def case_e_with_budget(amount):
    spec = load(CASE_E_SPEC)
    spec["budget"]["approved_amount_hkd"] = float(Decimal(amount))
    return stamp(spec)


class InfeasibilityMoney(unittest.TestCase):
    def test_the_selected_route_is_billed_at_the_override_plus_its_surcharge(self):
        parameters = ParameterSet(case_e_with_budget("980.00"))
        task = parameters.task("TC")
        route = task.route("R-C1")
        self.assertEqual(_billed(task, route), Decimal("650.00"))  # 600 override + 50 surcharge, not 500
        self.assertEqual(_billed(task, task.route("R-C2")), Decimal("720.00"))  # 600 override + 120 surcharge

    def test_a_budget_a_cent_short_of_the_optimum_has_no_witness(self):
        parameters = ParameterSet(case_e_with_budget("979.99"))
        enumeration = enumerate_atomic_schedules(parameters)
        self.assertIsNone(enumeration["feasible_example"])
        self.assertTrue(enumeration["exhaustive"])
        self.assertIsNone(enumeration["unverifiable"])

    def test_the_optimum_itself_is_a_witness(self):
        parameters = ParameterSet(case_e_with_budget("980.00"))
        enumeration = enumerate_atomic_schedules(parameters)
        self.assertIsNotNone(enumeration["feasible_example"])

    def test_a_budget_a_cent_above_the_optimum_is_a_witness_too(self):
        parameters = ParameterSet(case_e_with_budget("980.01"))
        self.assertIsNotNone(enumerate_atomic_schedules(parameters)["feasible_example"])

    def test_a_declared_weekly_cap_without_a_week_boundary_blocks_the_proof(self):
        spec = case_e_with_budget("979.99")
        spec["employees"][0]["overtime_cap_hours_per_week"] = 2.0
        stamp(spec)
        enumeration = enumerate_atomic_schedules(ParameterSet(spec))
        self.assertFalse(enumeration["exhaustive"])
        self.assertIsNotNone(enumeration["unverifiable"])


# --------------------------------------------------------------------------------------------------
# D -- a partial statutory-fee total
# --------------------------------------------------------------------------------------------------

def fake_task(task_id, fee):
    """Every attribute `_cost_report` reads, so the fee block is tested without a solver run."""
    return SimpleNamespace(
        task_id=task_id,
        statutory_filing_fee_hkd=fee,
        routes=(),
        internal_cost_per_hour_hkd=None,
        price_override_hkd=None,
    )


def _coptpy_available():
    """True when this interpreter has COPT's Python binding. A plain import attempt, not a mock."""
    try:
        import coptpy  # noqa: F401
    except ImportError:
        return False
    return True


@unittest.skipUnless(_coptpy_available(),
                     "the statutory-fee block lives in regufin.model.optimizer, which imports coptpy; "
                     "the rest of this file runs without it (FT-20)")
class PartialStatutoryFees(unittest.TestCase):
    def report(self, fees):
        from regufin.model.optimizer import _cost_report  # local: pulls in coptpy, see the import note above
        tasks = [fake_task("T%d" % (index + 1), fee) for index, fee in enumerate(fees)]
        spec = SimpleNamespace(tasks=tasks, employees=[], budget_hkd=1000.0)
        return _cost_report(spec, None, None)["fixed_statutory_filing_fees"]

    def test_partial_fees_report_the_subtotal_and_leave_the_total_unchecked(self):
        block = self.report([500.0, 300.0, None])
        self.assertEqual(block["supplied_subtotal_hkd"], 800.0)
        self.assertIsNone(block["amount_hkd"])  # never the subtotal presented as the complete total
        self.assertEqual(block["complete_total_state"], "UNCHECKED")
        self.assertEqual(block["tasks_with_unsupplied_fee_ids"], ["T3"])
        self.assertEqual(block["coverage"]["text"], "2 of 3 task(s) supplied")

    def test_a_missing_fee_is_not_counted_as_zero(self):
        block = self.report([500.0, 300.0, None])
        self.assertNotEqual(block["supplied_subtotal_hkd"], 500.0 + 300.0 + 0.0 + 1.0)
        self.assertEqual(block["tasks_with_unsupplied_fee"], 1)
        # and the subtotal is the sum of what exists, not of everything
        self.assertEqual(block["supplied_subtotal_hkd"], 800.0)

    def test_a_complete_set_of_fees_is_still_a_total(self):
        block = self.report([500.0, 300.0, 200.0])
        self.assertEqual(block["amount_hkd"], 1000.0)
        self.assertEqual(block["complete_total_state"], "SUPPLIED")

    def test_no_fee_at_all_stays_unchecked(self):
        block = self.report([None, None])
        self.assertIsNone(block["amount_hkd"])
        self.assertEqual(block["supplied_subtotal_hkd"], 0.0)
        self.assertEqual(block["tasks_with_unsupplied_fee_ids"], ["T1", "T2"])

    def test_the_summary_line_names_the_missing_task_and_the_subtotal(self):
        module = load_summarise()
        payload = {
            "status": "OPTIMAL_PROVEN",
            "cost_report": {
                "committed_salary": {"amount_hkd": 20000.0, "employee_count_with_supplied_salary": 1},
                "fixed_statutory_filing_fees": {
                    "amount_hkd": None,
                    "complete_total_state": "UNCHECKED",
                    "supplied_subtotal_hkd": 800.0,
                    "tasks_with_supplied_fee": 2,
                    "tasks_with_unsupplied_fee": 1,
                    "tasks_with_unsupplied_fee_ids": ["T3"],
                    "coverage": {"tasks_total": 3, "tasks_with_supplied_fee": 2,
                                 "text": "2 of 3 task(s) supplied"},
                },
                "incremental_scheduling_cost": {
                    "objective_total_hkd": 400.0,
                    "overtime_total_hkd": 400.0,
                    "outsourcing_total_hkd": 0.0,
                },
                "budget_hkd": 1500.0,
                "residual_budget_hkd": 1100.0,
            },
        }
        rows = module.collect(payload)
        self.assertEqual(rows["fees_subtotal"], "800.00")
        self.assertEqual(rows["statutory_fees"], None)
        text = module.as_text(rows)
        fees_line = [line for line in text.splitlines() if "statutory filing fees" in line][0]
        self.assertIn("UNCHECKED", fees_line)
        self.assertIn("800.00", fees_line)
        self.assertIn("T3", fees_line)
        self.assertIn("2 of 3", fees_line)
        # the incremental objective is untouched by any of it
        self.assertEqual(rows["objective_total"], "400.00")


if __name__ == "__main__":
    unittest.main()


# --------------------------------------------------------------------------------------------------
# FT-20 -- the weekly cap must be reachable through the PRODUCT gates, not only through check()
# --------------------------------------------------------------------------------------------------

GATEWAY_DAYS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]


def gateway_draft():
    """A draft document that declares a week boundary AND a weekly overtime cap.

    Four 10 h packages on four days, one employee with `regular 8 / cap_ot 2 / rate 200` and a weekly cap of
    3 h: every day is exactly at the daily limit, the week is 8 h against 3 h. Written as a *draft* because
    that is what the compiler gate sees first; it is confirmed below by the same two steps the product uses.
    """
    return {
        "spec_version": "spec-0001",
        "schema_version": "0.1.0",
        "status": "draft",
        "currency": "HKD",
        "hours_unit": "decimal_hours",
        "planning_window": {"start_date": GATEWAY_DAYS[0], "end_date": GATEWAY_DAYS[-1]},
        "calendar": {
            "working_weekdays": [1, 2, 3, 4, 5],
            "non_working_dates": [],
            "week_partition": [{"date": day, "week_id": "W1"} for day in GATEWAY_DAYS],
        },
        "budget": {"approved_amount_hkd": 100000.0},
        "employees": [{
            "employee_id": "E1",
            "regular_hours_per_day": 8.0,
            "overtime_cap_hours": 2.0,
            "overtime_cap_hours_per_week": 3.0,
            "overtime_rate_hkd_per_hour": 200.0,
            "eligible_task_ids": ["T1", "T2", "T3", "T4"],
            "authorised": True,
            "unavailable_dates": [],
            "salary_hkd_per_period": 20000.0,
        }],
        "tasks": [{
            "task_id": "T%d" % (index + 1),
            "client_id": "C%d" % (index + 1),
            "duration_hours": 10.0,
            "ready_date": GATEWAY_DAYS[0],
            "deadline_date": GATEWAY_DAYS[-1],
            "outsourcing": {"permitted": False, "routes": []},
        } for index in range(4)],
        "_sources": {},
    }


def gateway_confirmed(draft):
    document = json.loads(json.dumps(draft))
    document["status"] = "confirmed"
    document["confirmed_by"] = "test-only:ft20 weekly-cap gateway fixture"
    document["confirmed_at"] = "2026-12-15T19:00:00+08:00"
    document["content_hash"] = compute_content_hash(document)
    return document


def gateway_result(document):
    """The producer's answer to that document: 10 h in house every day, 2 h of it overtime."""
    return {
        "status": "OPTIMAL_PROVEN",
        "permitted_claim": "cost-optimal to the declared gap tolerance",
        "has_incumbent": True,
        "objective_value": 1600.0,
        "best_bound": 1600.0,
        "gap_absolute": 0.0,
        "gap_relative": 0.0,
        "spec_version": document["spec_version"],
        "content_hash": document["content_hash"],
        "outsourcing_decisions": [],
        "schedule_present": True,
        "refused": False,
        "schedule": [{
            "task_id": "T%d" % (index + 1),
            "client_id": "C%d" % (index + 1),
            "deadline_basis": "supplied",
            "deadline_date": GATEWAY_DAYS[-1],
            "deadline_snapped": False,
            "deadline_snap_days": None,
            "mode": "in_house",
            "employee_id": "E1",
            "day_index": index + 1,
            "work_date": day,
            "hours": 10.0,
            "overtime_hours_attributed": 2.0,
            "overtime_cost_hkd": 400.0,
            "internal_cost_per_hour_hkd": None,
            "internal_cost_hkd": 0.0,
            "internal_cost_activated": False,
            "surcharge_hkd": 0.0,
            "surcharge_activated": False,
            "cost_contribution_hkd": 400.0,
        } for index, day in enumerate(GATEWAY_DAYS)],
        "employee_day_overtime": [{
            "employee_id": "E1",
            "day_index": index + 1,
            "work_date": day,
            "overtime_hours": 2.0,
        } for index, day in enumerate(GATEWAY_DAYS)],
        "utilisation": [{
            "employee_id": "E1",
            "day_index": index + 1,
            "work_date": day,
            "available": True,
            "workload_hours": 10.0,
            "regular_hours_used": 8.0,
            "overtime_hours": 2.0,
            "cap_reg": 8.0,
            "cap_ot": 2.0,
            "rate_ot": 200.0,
            "overtime_cost_hkd": 400.0,
        } for index, day in enumerate(GATEWAY_DAYS)],
        "cost_report": {
            "committed_salary": {
                "amount_hkd": 20000.0,
                "employee_count_with_supplied_salary": 1,
                "treatment": "committed cost, reported unchanged; not in Z, not a saving created by scheduling",
            },
            "fixed_statutory_filing_fees": {
                "amount_hkd": None,
                "tasks_with_supplied_fee": 0,
                "tasks_with_unsupplied_fee": 4,
                "treatment": "fixed per filing, non-differential; not in Z; UNVERIFIED, never totalled as zero",
            },
            "incremental_scheduling_cost": {
                "objective_total_hkd": 1600.0,
                "overtime_total_hkd": 1600.0,
                "outsourcing_total_hkd": 0.0,
                "surcharge_total_hkd": 0.0,
                "internal_processing_total_hkd": 0.0,
                "components_activated": {
                    "overtime": True,
                    "outsourcing": True,
                    "outsourcing_surcharge": False,
                    "internal_processing": False,
                },
                "declared_leaves": {
                    "routes_with_surcharge": 0,
                    "tasks_with_internal_cost_rate": 0,
                    "tasks_with_price_override": 0,
                },
            },
            "budget_hkd": 100000.0,
            "residual_budget_hkd": 98400.0,
        },
    }


def run_product(argv, cwd=SKILL_ROOT):
    """Run a product entry point in a child interpreter and return (rc, stdout+stderr)."""
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run([sys.executable] + argv, cwd=cwd, env=environment,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return completed.returncode, completed.stdout.decode("utf-8", "replace")


class WeeklyCapThroughTheGates(unittest.TestCase):
    """FT-20: the weekly cap has to be reachable where a user actually enters the system.

    Before this, `regufin/spec/validator.py` registered neither `calendar.week_partition` nor
    `employees[].overtime_cap_hours_per_week`, so the compiler gate refused any document that declared a
    weekly cap (`SPEC_UNKNOWN_FIELD`). The checker's weekly logic existed but no template or draft could
    ever carry a cap to it: FT-17's unit tests passed only because they called `verify.check` directly.
    """

    def test_the_compiler_gate_accepts_a_document_declaring_a_week_boundary_and_a_weekly_cap(self):
        from regufin.spec import validate as compiler_gate
        verdict = compiler_gate(gateway_draft())
        self.assertTrue(verdict.accepted, "compiler gate refused a document with a weekly cap: %s"
                        % verdict.describe())
        self.assertIsNotNone(verdict.digest)

    def test_the_contract_gate_accepts_the_same_document_confirmed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "spec.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(gateway_confirmed(gateway_draft()), handle, indent=2, sort_keys=True)
            code, output = run_product(["scripts/validate_input.py", path])
        self.assertEqual(code, 0, "contract gate refused it:\n%s" % output)
        self.assertIn("ACCEPT", output.upper())

    def test_the_product_entry_refuses_a_week_over_its_cap_and_names_the_week(self):
        import tempfile
        document = gateway_confirmed(gateway_draft())
        with tempfile.TemporaryDirectory() as directory:
            spec_path = os.path.join(directory, "spec.json")
            result_path = os.path.join(directory, "result.json")
            with open(spec_path, "w", encoding="utf-8") as handle:
                json.dump(document, handle, indent=2, sort_keys=True)
            with open(result_path, "w", encoding="utf-8") as handle:
                json.dump(gateway_result(document), handle, indent=2, sort_keys=True)
            code, output = run_product(["scripts/verify_result.py", spec_path, result_path])
        self.assertEqual(code, 1, "verify_result.py did not refuse an over-cap week:\n%s" % output)
        self.assertIn("VERIFICATION: FAIL", output)
        lowered = output.lower()
        self.assertIn("week", lowered)
        self.assertIn("overtime_cap_hours_per_week", output)
        self.assertIn("W1", output)

    def test_the_registry_change_did_not_open_the_vocabulary(self):
        from regufin.spec import validate as compiler_gate
        draft = gateway_draft()
        draft["calendar"]["week_parttion"] = []  # the typo the registry exists to catch
        self.assertFalse(compiler_gate(draft).accepted)
        draft = gateway_draft()
        draft["employees"][0]["overtime_cap_hours_per_week_misspelt"] = 3.0
        self.assertFalse(compiler_gate(draft).accepted)
