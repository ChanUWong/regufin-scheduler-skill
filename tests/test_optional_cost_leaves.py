"""The optional cost leaves: accepted when well formed and sourced, refused when not, never double counted.

The three leaves are `tasks[].internal_cost_per_hour_hkd`, `tasks[].outsourcing.price_override_hkd` and
`outsourcing.routes[].surcharge_hkd`. Absent means the term is switched off at exactly 0; present must be
a finite, non-negative, 2-dp number, and it must carry a `_sources` pointer like every other stated value.

Offline: validator and parameter reader only -- no COPT, no network.

    python3 -m unittest discover -s tests -v
"""

import copy
import json
import os
import sys
import types
import unittest
from decimal import Decimal

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

from regufin.validate import validate_document  # noqa: E402
from regufin.validate.checks import compute_content_hash  # noqa: E402
from regufin.verify.derive import Route, Task  # noqa: E402

CASE_A = os.path.join(SKILL_ROOT, "examples", "case-A", "spec.json")

SOURCE = {
    "kind": "instruction",
    "ref_id": "INS-1",
    "locator": "budget memo 2026-12-01 section 3",
    "retrieved_at": "2026-12-01T09:00:00Z",
    "verification": "verified",
}


def base_document():
    with open(CASE_A, "r", encoding="utf-8") as handle:
        document = json.load(handle)
    return copy.deepcopy(document)


def restamp(document):
    document["content_hash"] = compute_content_hash(document)
    return document


def violations(document):
    payload = validate_document(restamp(document)).to_dict()
    return [(entry["rule_id"], entry["path"]) for entry in payload.get("violations") or []]


class InternalRateLeaf(unittest.TestCase):
    def test_a_sourced_internal_rate_is_accepted(self):
        document = base_document()
        document["tasks"][0]["internal_cost_per_hour_hkd"] = 120.0
        document["_sources"]["/tasks/0/internal_cost_per_hour_hkd"] = dict(SOURCE)
        self.assertTrue(validate_document(restamp(document)).accepted)

    def test_an_unsourced_internal_rate_is_refused_at_the_leaf(self):
        document = base_document()
        document["tasks"][0]["internal_cost_per_hour_hkd"] = 120.0
        self.assertIn(
            ("M-BLK-12", "/tasks/0/internal_cost_per_hour_hkd"),
            violations(document),
        )

    def test_a_negative_internal_rate_is_refused(self):
        document = base_document()
        document["tasks"][0]["internal_cost_per_hour_hkd"] = -1.0
        document["_sources"]["/tasks/0/internal_cost_per_hour_hkd"] = dict(SOURCE)
        self.assertIn(
            ("M-BLK-17", "/tasks/0/internal_cost_per_hour_hkd"),
            violations(document),
        )

    def test_an_internal_rate_that_is_not_two_decimal_places_is_refused(self):
        document = base_document()
        document["tasks"][0]["internal_cost_per_hour_hkd"] = 120.001
        document["_sources"]["/tasks/0/internal_cost_per_hour_hkd"] = dict(SOURCE)
        self.assertIn(
            ("M-BLK-17", "/tasks/0/internal_cost_per_hour_hkd"),
            violations(document),
        )


class PriceOverrideLeaf(unittest.TestCase):
    def test_a_price_override_for_an_unapproved_option_is_refused(self):
        """A price for an unapproved option is refused (`M-BLK-17`), not modelled.

        The shipped example's first package has outsourcing approved, so the mutation states the
        unapproved case explicitly: `permitted: false` with an override on the same leaf. That pair is
        what the rule is about — the override alone would be legal here, and asserting the refusal
        without withdrawing approval would be asserting a behaviour the model does not have.
        """
        document = base_document()
        document["tasks"][0]["outsourcing"]["permitted"] = False
        document["tasks"][0]["outsourcing"]["price_override_hkd"] = 650.0
        document["_sources"]["/tasks/0/outsourcing/price_override_hkd"] = dict(SOURCE)
        self.assertIn(
            ("M-BLK-17", "/tasks/0/outsourcing/price_override_hkd"),
            violations(document),
        )


class ReplacesNeverAdds(unittest.TestCase):
    """The accessor, not the solver, is what makes "override replaces" true in one place."""

    def route(self, price):
        return Route(
            {
                "route_id": "R-1",
                "provider_id": "P-1",
                "package_price_hkd": price,
                "intake_date": "2026-12-01",
                "promised_completion_date": "2026-12-02",
                "permitted": True,
            },
            "test",
        )

    def test_a_stated_override_replaces_the_list_price(self):
        holder = types.SimpleNamespace(price_override=Decimal("600.00"))
        self.assertEqual(Task.effective_price(holder, self.route(500.0)), Decimal("600.00"))

    def test_an_absent_override_leaves_the_list_price_untouched(self):
        holder = types.SimpleNamespace(price_override=None)
        self.assertEqual(Task.effective_price(holder, self.route(500.0)), Decimal("500.00"))

    def test_an_absent_surcharge_is_exactly_zero(self):
        self.assertEqual(self.route(500.0).surcharge, Decimal(0))

    def test_a_stated_surcharge_is_carried_verbatim(self):
        record = {
            "route_id": "R-1",
            "provider_id": "P-1",
            "package_price_hkd": 500.0,
            "surcharge_hkd": 50.0,
            "intake_date": "2026-12-01",
            "promised_completion_date": "2026-12-02",
            "permitted": True,
        }
        self.assertEqual(Route(record, "test").surcharge, Decimal("50.0"))

    def test_internal_cost_is_rate_times_hours_and_zero_when_absent(self):
        stated = types.SimpleNamespace(internal_rate=Decimal("230.00"), hours=Decimal("1.00"))
        absent = types.SimpleNamespace(internal_rate=None, hours=Decimal("1.00"))
        self.assertEqual(Task.internal_cost(stated), Decimal("230.00"))
        self.assertEqual(Task.internal_cost(absent), Decimal("0"))


if __name__ == "__main__":
    unittest.main()
