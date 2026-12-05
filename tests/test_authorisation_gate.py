"""The authorisation gate: a task reachable only by an unauthorised employee must be refused.

Before this file nothing under `tests/` mentioned `authorised`, so the rule was enforced but
unguarded: a change that started honouring an unauthorised employee would not have turned the suite
red. These tests use the public entry points only — `regufin.validate.validate_document` and
`regufin.model.adapter.adapt` — and assert what a caller can observe, not how the rule is built.

The measured rule code is `M-BLK-07` ("no employee is both eligible and authorised for task ...");
a secondary code accompanies it, and that alias is deliberately not asserted here — only the primary
code and the phrase a reader actually sees.

Every refusal test is paired with an acceptance test, so a build that simply refuses everything
cannot pass this file.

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

from regufin.model.adapter import AdapterRefusal, adapt  # noqa: E402
from regufin.validate import validate_document  # noqa: E402
from regufin.validate.checks import compute_content_hash  # noqa: E402

EXAMPLE = os.path.join(SKILL_ROOT, "examples", "case-01", "spec.json")


def load_example():
    with open(EXAMPLE, "r", encoding="utf-8") as handle:
        return json.load(handle)


def withhold_authorisation(document):
    """Leave no employee both eligible and authorised, and re-stamp the hash.

    Re-stamping matters: with a stale `content_hash` the document would also be refused for that,
    and a test that passed on the wrong rule would be worthless.
    """
    for employee in document["employees"]:
        employee["authorised"] = False
    document["content_hash"] = compute_content_hash(document)
    return document


def reason_text(result):
    return " ".join("%s %s" % (v.path, v.reason) for v in result.violations)


class ShippedExampleIsAccepted(unittest.TestCase):
    """Positive control: the unmutated example still passes, so the refusals below mean something."""

    def test_example_is_accepted(self):
        result = validate_document(load_example())
        self.assertTrue(result.accepted, [str(v) for v in result.violations])


class UnauthorisedEmployeeIsNotUsed(unittest.TestCase):
    def setUp(self):
        self.document = withhold_authorisation(copy.deepcopy(load_example()))
        self.result = validate_document(copy.deepcopy(self.document))

    def test_the_document_is_not_accepted(self):
        self.assertFalse(
            self.result.accepted,
            "a specification whose tasks can only be reached by unauthorised employees was accepted")

    def test_the_authorisation_rule_is_reported(self):
        rule_ids = [violation.rule_id for violation in self.result.violations]
        self.assertIn("M-BLK-07", rule_ids)

    def test_the_report_says_no_employee_is_both_eligible_and_authorised(self):
        self.assertIn("both eligible and authorised", reason_text(self.result))

    def test_no_usable_specification_is_built(self):
        with self.assertRaises(AdapterRefusal):
            adapt(copy.deepcopy(self.document))


class RestoringAuthorisationRestoresAcceptance(unittest.TestCase):
    """The other half of the pair: flip the flag back and the same document passes."""

    def test_restoring_authorisation_restores_acceptance(self):
        document = withhold_authorisation(copy.deepcopy(load_example()))
        self.assertFalse(validate_document(copy.deepcopy(document)).accepted)

        for employee in document["employees"]:
            employee["authorised"] = True
        document["content_hash"] = compute_content_hash(document)

        result = validate_document(document)
        self.assertTrue(result.accepted, [str(v) for v in result.violations])


if __name__ == "__main__":
    unittest.main()
