"""An employee with zero overtime capacity: representable, valid, and still able to work regular hours.

The defect this locks down: `overtime_rate_hkd_per_hour` used to be a *required* template key, while
`docs/INPUT_SCHEMA.md` BLK-06 *forbids* that field whenever `overtime_cap_hours = 0`. So an employee
who may not work overtime could not be written in a template at all -- omitting the rate was a
`missing-leaf` refusal, and stating it produced a document the validator refused. Both doors were shut.

What is asserted here, on the template path only (no COPT is imported by this module):

    * `overtime_cap_hours = 0` compiles to the number 0.0, present in the document -- zero is not
      missing, and it is not dropped;
    * the rate key is then absent from the document -- absent is not 0;
    * the confirmed document is ACCEPTED by the validator, and the adapter reads cap_ot = 0.0 with
      rate_ot = None, i.e. the employee can still be given work inside regular hours;
    * nothing was loosened: a positive cap with no rate is still a template refusal, an absent cap is
      still a refusal, a negative cap is still refused, and a rate stated alongside a zero cap is
      still refused by the validator (BLK-06).

    python3 -m unittest discover -s tests -v
"""

import json
import os
import sys
import unittest

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

from regufin.model.adapter import adapt                                    # noqa: E402
from regufin.template import TemplateRefusal, compile_text                 # noqa: E402
from regufin.validate import validate_document                             # noqa: E402
from regufin.validate.checks import compute_content_hash                   # noqa: E402

CONFIRMED_BY = "test-only:zero-overtime-capacity"
CONFIRMED_AT = "2026-12-15T18:00:00+08:00"

#: One employee who may not work overtime, one 6 h package inside an 8 h regular day.
#: Nothing else is different from `templates/A.template.txt`, so a failure here is about the cap.
ZERO_CAP_LINES = [
    "[batch]", "spec_version = spec-0001", "schema_version = 0.1.0",
    "currency = HKD", "hours_unit = decimal_hours",
    "[planning_window]", "start_date = 2026-12-01", "end_date = 2026-12-01",
    "[calendar]", "working_weekdays = 1,2,3,4,5", "non_working_dates =",
    "[budget]", "approved_amount_hkd = 1500.00",
    "[employee]", "employee_id = E1", "regular_hours_per_day = 8.0",
    "overtime_cap_hours = 0", "salary_hkd_per_period = 20000.00",
    "authorised = true", "eligible_task_ids = TA", "unavailable_dates =",
    "[task]", "task_id = TA", "client_id = C1", "duration_hours = 6.0",
    "ready_date = 2026-12-01", "deadline_date = 2026-12-01",
    "outsourcing.permitted = false",
]


def zero_cap_template(replace=None, drop=()):
    """The fixture, with whole lines replaced or removed. Removal is exact-line, so it cannot miss."""
    lines = list(ZERO_CAP_LINES)
    for needle, replacement in (replace or {}).items():
        lines = [line.replace(needle, replacement) for line in lines]
    lines = [line for line in lines if line not in set(drop)]
    return "\n".join(lines) + "\n"


def confirm(document):
    """Stamp the document the way the runner does: status, confirmed_by, confirmed_at, hash last."""
    stamped = json.loads(json.dumps(document))
    stamped["status"] = "confirmed"
    stamped["confirmed_by"] = CONFIRMED_BY
    stamped["confirmed_at"] = CONFIRMED_AT
    stamped["content_hash"] = compute_content_hash(stamped)
    return stamped


class ZeroCapCompiles(unittest.TestCase):
    def test_cap_zero_is_emitted_as_zero_and_the_rate_is_simply_absent(self):
        document = compile_text(zero_cap_template())
        employee = document["employees"][0]
        self.assertIn("overtime_cap_hours", employee,
                      "a stated cap of 0 must reach the document; zero is not 'missing'")
        self.assertEqual(employee["overtime_cap_hours"], 0.0)
        self.assertNotIn("overtime_rate_hkd_per_hour", employee,
                         "an absent rate must stay absent; it is not a defaulted 0")

    def test_a_positive_cap_still_requires_the_rate(self):
        with self.assertRaises(TemplateRefusal) as caught:
            compile_text(zero_cap_template(replace={"overtime_cap_hours = 0": "overtime_cap_hours = 2.0"}))
        payload = caught.exception.to_dict()
        self.assertEqual(payload["items"][0]["kind"], "missing-leaf")
        self.assertEqual(payload["items"][0]["pointer"], "/employees/0/overtime_rate_hkd_per_hour")

    def test_an_absent_cap_is_still_a_refusal_and_not_read_as_zero(self):
        with self.assertRaises(TemplateRefusal) as caught:
            compile_text(zero_cap_template(drop=("overtime_cap_hours = 0",)))
        payload = caught.exception.to_dict()
        self.assertEqual(payload["items"][0]["kind"], "missing-leaf")
        self.assertEqual(payload["items"][0]["pointer"], "/employees/0/overtime_cap_hours")

    def test_a_negative_cap_is_still_refused(self):
        with self.assertRaises(TemplateRefusal) as caught:
            compile_text(zero_cap_template(replace={"overtime_cap_hours = 0": "overtime_cap_hours = -1"}))
        payload = caught.exception.to_dict()
        self.assertEqual(payload["reason"], "out-of-range")
        self.assertEqual(payload["items"][0]["pointer"], "/employees/0/overtime_cap_hours")

    def test_a_rate_stated_with_a_zero_cap_is_still_refused_by_the_validator(self):
        document = compile_text(zero_cap_template(replace={
            "overtime_cap_hours = 0": "overtime_cap_hours = 0\novertime_rate_hkd_per_hour = 200.00"}))
        self.assertEqual(document["employees"][0]["overtime_rate_hkd_per_hour"], 200.0)
        result = validate_document(confirm(document))
        self.assertFalse(result.accepted,
                         "BLK-06 forbids a rate where overtime cannot be worked")
        self.assertIn("BLK-06", set(result.rule_ids))


class ZeroCapIsSchedulableInRegularHours(unittest.TestCase):
    def test_the_confirmed_document_is_accepted(self):
        result = validate_document(confirm(compile_text(zero_cap_template())))
        self.assertTrue(result.accepted, result.to_dict().get("violations"))

    def test_the_adapter_reads_no_overtime_and_full_regular_capacity(self):
        spec = adapt(confirm(compile_text(zero_cap_template())))
        employee = spec.employees[0]
        self.assertEqual(employee.cap_ot, 0.0, "cap_ot must be 0, not None and not unlimited")
        self.assertIsNone(employee.rate_ot, "no rate is invented for an employee who cannot earn one")
        self.assertEqual(employee.cap_reg, 8.0)
        self.assertGreaterEqual(employee.cap_reg, spec.tasks[0].hours,
                                "a 6 h package fits the 8 h regular day without any overtime")


if __name__ == "__main__":
    unittest.main()
