"""AUD-3: the six hard constraints at their exact limit, one step under and one step over.

The existing suite proved these constraints *fire*; this file pins where the boundary actually sits, because
a checker that is off by one day, one hour or one cent still passes every test that only tries an obvious
violation. Each case is the shipped case-A schedule with one limit moved, and every figure that follows from
the hours is recomputed, so a rejection can only come from the limit under test -- the assertion is on the
whole set of findings, not on the presence of one.
"""

from __future__ import annotations

import copy
import json
import os
import unittest
from datetime import date, timedelta

from regufin.validate.checks import compute_content_hash
from regufin.verify import check

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SPEC = json.load(open(os.path.join(ROOT, "examples", "case-A", "spec.json")))
RESULT = json.load(open(os.path.join(ROOT, "examples", "case-A", "expected", "result.json")))


def spec(window=("2026-12-01", "2026-12-03"), ready="2026-12-01", deadline="2026-12-01", budget=1500.0,
         week_cap=None, rate=200.0, duration=(6.0, 4.0), intake=("2026-12-01", "2026-12-01")):
    """Case-A, with the planning window widened and the limits named by the caller."""
    s = copy.deepcopy(SPEC)
    s["planning_window"] = {"start_date": window[0], "end_date": window[1]}
    days, day = [], date.fromisoformat(window[0])
    while day <= date.fromisoformat(window[1]):
        days.append(day.isoformat())
        day += timedelta(days=1)
    s["calendar"]["week_partition"] = [{"date": d, "week_id": "W1"} for d in days]
    emp = s["employees"][0]
    emp["overtime_rate_hkd_per_hour"] = rate
    if week_cap is not None:
        emp["overtime_cap_hours_per_week"] = week_cap
    s["budget"] = {"approved_amount_hkd": budget}
    for i, task in enumerate(s["tasks"]):
        task["ready_date"], task["deadline_date"] = ready, deadline
        task["duration_hours"] = duration[i]
        task["outsourcing"]["routes"][0]["intake_date"] = intake[i]
    s.pop("content_hash", None)
    s["content_hash"] = compute_content_hash(s)
    return s


def result(s, hours=(6.0, 4.0), days=("2026-12-01", "2026-12-01"), budget=None):
    """A record whose every figure is what the hours imply, so nothing but the moved limit can fail."""
    r = copy.deepcopy(RESULT)
    r["content_hash"], r["spec_version"] = s["content_hash"], s["spec_version"]
    emp = s["employees"][0]
    reg, cap_ot, rate = emp["regular_hours_per_day"], emp["overtime_cap_hours"], emp["overtime_rate_hkd_per_hour"]
    load = {}
    for hours_i, day in zip(hours, days):
        load[day] = load.get(day, 0.0) + hours_i
    # Every hour beyond the regular day is charged at the overtime rate: the cap_ot ceiling is a separate
    # limit (D), not a discount, so the cost figures stay honest even when the ceiling is exceeded.
    overtime = {day: round(max(0.0, w - reg), 6) for day, w in load.items()}
    cost = {day: round(overtime[day] * rate, 2) for day in load}
    for i, entry in enumerate(r["schedule"]):
        day = days[i]
        last = [j for j in range(len(days)) if days[j] == day][-1] == i
        entry.update({
            "hours": hours[i], "work_date": day,
            "deadline_date": s["tasks"][i]["deadline_date"],
            "overtime_hours_attributed": overtime[day] if last else 0.0,
            "overtime_cost_hkd": cost[day] if last else 0.0,
            "cost_contribution_hkd": cost[day] if last else 0.0,
        })
    r["utilisation"] = [{
        "employee_id": emp["employee_id"], "day_index": i + 1, "work_date": day, "available": True,
        "workload_hours": load[day], "regular_hours_used": min(load[day], reg),
        "overtime_hours": overtime[day], "cap_reg": reg, "cap_ot": cap_ot, "rate_ot": rate,
        "overtime_cost_hkd": cost[day],
    } for i, day in enumerate(sorted(load))]
    z = round(sum(cost.values()), 2)
    r["objective_value"] = z
    # the self-reported bound must certify the incumbent, or STATUS refuses the record for a reason that has
    # nothing to do with the limit under test
    r["best_bound"] = z
    r["gap_absolute"] = 0.0
    # with a zero bound the relative gap divides by zero and is undefined (D-030 ruling 1)
    r["gap_kind_used"] = "absolute" if z == 0 else r.get("gap_kind_used", "absolute")
    r["gap_relative"] = None if z == 0 else 0.0
    inc = r["cost_report"]["incremental_scheduling_cost"]
    inc["objective_total_hkd"] = inc["overtime_total_hkd"] = z
    approved = budget if budget is not None else s["budget"]["approved_amount_hkd"]
    r["cost_report"]["budget_hkd"] = approved
    r["cost_report"]["residual_budget_hkd"] = round(approved - z, 2)
    return r


def constraints(verdict):
    return sorted({finding["constraint"] for finding in verdict["failures"]})


class Boundary(unittest.TestCase):
    def judge(self, s, r):
        return check(s, r, require_contract=False)

    def assertAccepted(self, s, r, why):
        verdict = self.judge(s, r)
        self.assertEqual(verdict["verdict"], "PASS",
                         "%s: %s" % (why, [f["message"] for f in verdict["failures"]]))
        self.assertEqual(verdict["checks_unchecked"], [], why)

    def assertRefusedBy(self, s, r, letters, why):
        """`letters` is the whole family the moved limit belongs to: D is the day ceiling and F the overtime
        caps, and exceeding the ceiling exceeds the daily overtime cap by the same amount."""
        verdict = self.judge(s, r)
        expected = sorted(letters if isinstance(letters, (list, tuple, set)) else [letters])
        self.assertEqual(verdict["verdict"], "FAIL", "%s was accepted" % why)
        self.assertEqual(constraints(verdict), expected,
                         "%s was refused by %s, not by %s" % (why, constraints(verdict), expected))
        self.assertEqual(verdict["checks_unchecked"], [], why)


class DailyCapacity(Boundary):
    """cap_reg + cap_ot = 8.00 + 2.00 = 10.00 h on one employee-day."""

    def test_exactly_ten_hours_is_inside_the_ceiling(self):
        self.assertAccepted(spec(), result(spec()), "10.00 h against a 10.00 h ceiling")

    def test_one_hundredth_over_the_ceiling_is_refused_by_d(self):
        s = spec(duration=(6.01, 4.0))
        self.assertRefusedBy(s, result(s, hours=(6.01, 4.0)), ["D", "F"],
                             "10.01 h against a 10.00 h ceiling")

    def test_one_hundredth_under_the_ceiling_is_accepted(self):
        s = spec(duration=(5.99, 4.0))
        self.assertAccepted(s, result(s, hours=(5.99, 4.0)), "9.99 h against a 10.00 h ceiling")

    def test_exactly_the_regular_day_needs_no_overtime(self):
        s = spec(duration=(4.0, 4.0))
        self.assertAccepted(s, result(s, hours=(4.0, 4.0)), "8.00 h, exactly the regular day")


class WeeklyOvertime(Boundary):
    """The whole week's overtime (2.00 h) against overtime_cap_hours_per_week."""

    def test_a_cap_equal_to_the_week_total_is_accepted(self):
        s = spec(week_cap=2.0)
        self.assertAccepted(s, result(s), "a 2.00 h week against a 2.00 h cap")

    def test_a_cap_one_hundredth_below_the_week_total_is_refused(self):
        s = spec(week_cap=1.99)
        self.assertRefusedBy(s, result(s), "F", "a 2.00 h week against a 1.99 h cap")

    def test_a_cap_one_hundredth_above_the_week_total_is_accepted(self):
        s = spec(week_cap=2.01)
        self.assertAccepted(s, result(s), "a 2.00 h week against a 2.01 h cap")


class Budget(Boundary):
    """Z = 400.00 against approved_amount_hkd."""

    def test_a_budget_equal_to_z_is_accepted(self):
        s = spec(budget=400.0)
        self.assertAccepted(s, result(s, budget=400.0), "Z = 400.00 against a 400.00 budget")

    def test_a_budget_one_cent_short_of_z_is_refused(self):
        s = spec(budget=399.99)
        self.assertRefusedBy(s, result(s, budget=399.99), "G", "Z = 400.00 against a 399.99 budget")

    def test_a_budget_one_cent_above_z_is_accepted(self):
        s = spec(budget=400.01)
        self.assertAccepted(s, result(s, budget=400.01), "Z = 400.00 against a 400.01 budget")


class ReadinessDates(Boundary):
    """Work on 2026-12-01 against ready_date."""

    def test_work_on_the_ready_date_is_accepted(self):
        self.assertAccepted(spec(), result(spec()), "work on the day the documents are ready")

    def test_work_one_day_before_the_documents_are_ready_is_refused(self):
        s = spec(ready="2026-12-02", deadline="2026-12-03")
        self.assertRefusedBy(s, result(s), "C", "work one day before ready_date")

    def test_work_one_day_after_the_documents_are_ready_is_accepted(self):
        s = spec(ready="2026-11-30", deadline="2026-12-03", window=("2026-11-30", "2026-12-03"))
        self.assertAccepted(s, result(s), "work one day after ready_date")


class Deadlines(Boundary):
    """Work on 2026-12-01 against deadline_date."""

    def test_work_on_the_deadline_is_accepted(self):
        self.assertAccepted(spec(), result(spec()), "work on the deadline itself")

    def test_work_one_day_past_the_deadline_is_refused(self):
        s = spec(ready="2026-11-30", deadline="2026-11-30", window=("2026-11-30", "2026-12-03"))
        self.assertRefusedBy(s, result(s), "B", "work one day past the deadline")


class OutsourcingDates(unittest.TestCase):
    """The route-intake boundary is already pinned by tests/test_v101_fixes.py:177 (on the deadline) and
    :164 (one day past it); this records the fact rather than duplicating the fixtures."""

    def test_the_intake_boundary_is_covered_elsewhere(self):
        with open(os.path.join(HERE, "test_v101_fixes.py")) as handle:
            existing = handle.read()
        self.assertIn("test_positive_control_a_route_handing_over_on_the_deadline_is_accepted", existing)
        self.assertIn("test_a_route_handing_over_after_the_deadline_is_refused_with_the_date_omitted", existing)


class FractionalHoursRoundTrip(unittest.TestCase):
    """The boundary that is not a limit: 5.99 h + 4.00 h is 9.99 h, not 9.989999999999998.

    A day carrying a fractional number of hours used to leave binary noise in the record
    (`overtime_hours = 1.9900000000000002`, `objective_value = 398.00000000000006`) and the checker, which
    recomputes 1.99 h and 398.00 exactly and allows no tolerance (D-019), refused the producer's own valid
    schedule with four findings whose printed numbers were identical. This is the end-to-end guard: solve,
    then verify, and accept only the producer's own pass on a fractional-hour instance.
    """

    def solver(self):
        try:
            import coptpy  # noqa: F401
        except ImportError:
            self.skipTest("coptpy is not installed; this guard needs the real solver")
        return True

    def test_a_fractional_hour_instance_verifies(self):
        import subprocess
        import tempfile
        self.solver()
        s = spec(duration=(5.99, 4.0))
        work = tempfile.mkdtemp()
        spec_path = os.path.join(work, "spec.json")
        out_path = os.path.join(work, "out.json")
        with open(spec_path, "w") as handle:
            json.dump(s, handle)
        build = subprocess.run([os.sys.executable, os.path.join(ROOT, "scripts", "solve.py"), spec_path,
                                "--threads", "1", "--time-limit", "60", "--out", out_path],
                               cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
        verify = subprocess.run([os.sys.executable, os.path.join(ROOT, "scripts", "verify_result.py"),
                                 spec_path, out_path], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(verify.returncode, 0,
                         "a valid 9.99 h day was refused: %s" % (verify.stdout + verify.stderr)[-800:])


if __name__ == "__main__":
    unittest.main()
