"""The vendored validator must accept the shipped example and refuse the mutations it claims to refuse.

Offline: no COPT, no network, stdlib `unittest` only.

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

from regufin.spec import validate as code_validate  # noqa: E402
from regufin.validate import validate_document  # noqa: E402
from regufin.validate.checks import compute_content_hash  # noqa: E402

EXAMPLE = os.path.join(SKILL_ROOT, "examples", "case-A", "spec.json")


def load_example():
    with open(EXAMPLE, "r", encoding="utf-8") as handle:
        return json.load(handle)


class ExampleAccepted(unittest.TestCase):
    def test_example_is_accepted(self):
        result = validate_document(load_example())
        self.assertTrue(result.accepted, [str(v) for v in result.violations])

    def test_example_derives_one_day_horizon(self):
        result = validate_document(load_example())
        self.assertEqual(result.derived.get("N"), 1)


class MutationsRefused(unittest.TestCase):
    def mutate(self, function):
        document = copy.deepcopy(load_example())
        function(document)
        return validate_document(document)

    def assert_refused_mentioning(self, result, needle):
        self.assertFalse(result.accepted, "the validator accepted a document it should refuse")
        text = " ".join("%s %s %s" % (v.rule_id, v.path, v.reason) for v in result.violations)
        self.assertIn(needle, text)

    def test_missing_budget_amount_is_refused_with_its_path(self):
        def drop(document):
            document["budget"] = {}
        self.assert_refused_mentioning(self.mutate(drop), "/budget")

    def test_zero_duration_task_is_refused(self):
        def zero(document):
            document["tasks"][0]["duration_hours"] = 0.0
        result = self.mutate(zero)
        self.assert_refused_mentioning(result, "/tasks/0/duration_hours")

    def test_deadline_before_ready_date_is_refused(self):
        def invert(document):
            document["tasks"][0]["ready_date"] = "2026-12-02"
            document["tasks"][0]["deadline_date"] = "2026-12-01"
            document["planning_window"]["end_date"] = "2026-12-02"
        result = self.mutate(invert)
        self.assertFalse(result.accepted)
        text = " ".join("%s %s %s" % (v.rule_id, v.path, v.reason) for v in result.violations)
        self.assertIn("ready", text.lower())

    def test_unsupported_currency_is_refused(self):
        def change(document):
            document["currency"] = "USD"
        self.assert_refused_mentioning(self.mutate(change), "/currency")

    def test_unknown_field_is_refused_rather_than_ignored(self):
        def add(document):
            document["tasks"][0]["urgency"] = "high"
        result = self.mutate(add)
        self.assertFalse(result.accepted)
        text = " ".join("%s %s %s" % (v.rule_id, v.path, v.reason) for v in result.violations)
        self.assertIn("urgency", text)

    def test_outsourcing_permitted_without_a_recorded_basis_is_disclosed_and_excluded(self):
        """An approved route with no recorded basis is not silently honoured.

        Two layers answer this differently and both are measured here: the code-level validator
        refuses it (`SPEC_RELAXES_CONSTRAINT`), while the adapter-layer validator treats it as
        inadmissible and *excludes* the route with an `M-BLK-14` warning. Either way the route may
        not be used, and neither layer lets it pass unmentioned.

        The shipped example now carries a recorded basis for each of its approved routes, so the
        mutation has to *withdraw* that basis as well as install a new route; otherwise the document
        would still be sourced at `/tasks/0/outsourcing/routes/0/...` and there would be nothing
        unsourced to test. Withdrawing it is the point of the test, not a convenience: the property
        under guard is "approved without a recorded basis", not "approved".
        """
        def permit(document):
            document["tasks"][0]["outsourcing"] = {
                "permitted": True,
                "routes": [{
                    "route_id": "R1", "provider_id": "P1", "package_price_hkd": 500.0,
                    "intake_date": "2026-12-01", "promised_completion_date": "2026-12-01",
                    "permitted": True,
                }],
            }
            for pointer in list(document["_sources"]):
                if pointer.startswith("/tasks/0/outsourcing"):
                    del document["_sources"][pointer]
            document["content_hash"] = compute_content_hash(document)

        document = copy.deepcopy(load_example())
        permit(document)

        code_result = code_validate(document)
        self.assertFalse(code_result.accepted)
        self.assertIn("SPEC_RELAXES_CONSTRAINT", [v.code for v in code_result.violations])

        adapter_result = validate_document(document)
        warning_ids = [w.get("rule_id") for w in adapter_result.warnings]
        self.assertIn("M-BLK-14", warning_ids)
        route_warnings = [w for w in adapter_result.warnings if w.get("rule_id") == "M-BLK-14"]
        self.assertTrue(any("outsourcing" in str(w.get("path")) for w in route_warnings))

    def test_draft_status_is_refused(self):
        def draft(document):
            document["status"] = "draft"
        self.assert_refused_mentioning(self.mutate(draft), "/status")


if __name__ == "__main__":
    unittest.main()
