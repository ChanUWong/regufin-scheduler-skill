"""Regression tests for the statutory-deadline disclosure (community review, round 1).

The reviewer's observation was exact: both tasks in case A carry no `statutory_deadline_date`, and the
verifier still prints `PASS`. The verdict word was defensible -- nothing the schedule claimed had been
refuted -- but the *output* never said which mandatory date had gone unexamined, so a reader could only
conclude "statutory deadlines are fine".

What is pinned here:

* `PASS` may stay `PASS`, but the user-facing output must name every task whose statutory deadline could
  not be checked, and the machine-readable verdict must carry the same list (`statutory_deadlines`).
* A supplied statutory date turns the same leg into a real comparison: the state becomes `CHECKED`, and a
  partly supplied record becomes `PARTIALLY_CHECKED` naming only the missing tasks.
* Missing statutory information is *not* an input defect, and a deadline already past the statutory date is
  *not* an infeasibility claim: the first stays valid input with a disclosure, the second is refused as
  unusable input. Neither may be reported as a schedule violation or as `INFEASIBLE*`.

Nothing here touches the mathematical model, the objective or any check's accept/reject rule.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

SCRIPT = os.path.join(REPO, "scripts", "verify_result.py")
VALIDATE = os.path.join(REPO, "scripts", "validate_input.py")

from regufin.verify import check  # noqa: E402
from regufin.verify.inputs import content_hash  # noqa: E402

CASE_A = os.path.join(REPO, "examples", "case-A")
CASE_C = os.path.join(REPO, "benchmark-five-cases", "C")


def _load(*parts):
    with open(os.path.join(*parts), "r", encoding="utf-8") as handle:
        return json.load(handle)


def _rule_source(pointer, date):
    return {
        "kind": "rule",
        "ref_id": "NAR1-TEST-RULE",
        "locator": "test fixture: Companies Ordinance rule cited for %s" % date,
        "retrieved_at": "2026-11-22T17:50:00+08:00",
        "verification": "verified",
    }


def _instruction_source():
    return {
        "kind": "instruction",
        "ref_id": "MGMT-2026-11-22-A",
        "locator": "test fixture: management instruction, zero-day internal buffer",
        "retrieved_at": "2026-11-22T17:50:00+08:00",
        "verification": "verified",
    }


def case_a_variant(statutory):
    """Case A with a statutory date supplied for the tasks named in `statutory` (task_id -> ISO date).

    The document is re-sealed after editing: `content_hash` is recomputed over the document without the
    hash itself, and the candidate record is re-bound to it, so the adapter's gate sees a confirmed document
    that matches its schedule instead of a stale one.
    """
    spec = copy.deepcopy(_load(CASE_A, "spec.json"))
    result = copy.deepcopy(_load(CASE_A, "expected", "result.json"))
    spec.pop("content_hash", None)
    for position, task in enumerate(spec["tasks"]):
        statutory_date = statutory.get(task["task_id"])
        if statutory_date is None:
            continue
        task["statutory_deadline_date"] = statutory_date
        task["deadline_buffer_days"] = 0
        spec["_sources"]["/tasks/%d/statutory_deadline_date" % position] = _rule_source(
            "/tasks/%d/statutory_deadline_date" % position, statutory_date
        )
        spec["_sources"]["/tasks/%d/deadline_buffer_days" % position] = _instruction_source()
    spec["content_hash"] = content_hash(spec)
    result["content_hash"] = spec["content_hash"]
    return spec, result


def _write(directory, name, document):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=1)
    return path


def _run(*args):
    return subprocess.run(
        [sys.executable] + list(args), cwd=REPO, capture_output=True, text=True
    )


class ShippedCasesDiscloseUncheckedStatutoryDeadlines(unittest.TestCase):
    def test_case_a_passes_and_names_both_unchecked_statutory_deadlines(self):
        verdict = check(_load(CASE_A, "spec.json"), _load(CASE_A, "expected", "result.json"))
        self.assertEqual("PASS", verdict["verdict"])
        block = verdict["statutory_deadlines"]
        self.assertEqual("NOT_CHECKED", block["state"])
        self.assertEqual(["TA", "TB"], block["unchecked"])
        self.assertEqual([], block["checked"])
        self.assertEqual([], block["breached"])
        # The statutory leg is unchecked, but H itself did run: the confirmed deadline was compared with
        # the schedule's own assertion. Reporting H as entirely unchecked would be the opposite mistake.
        self.assertIn("H", verdict["checks_run"])
        self.assertEqual([], [item["check"] for item in verdict["checks_unchecked"]])

    def test_saved_case_c_schedule_reports_the_same_disclosure(self):
        verdict = check(_load(CASE_C, "spec.json"), _load(CASE_C, "copt.json"), require_contract=False)
        self.assertEqual("PASS", verdict["verdict"])
        self.assertEqual(["TA", "TB"], verdict["statutory_deadlines"]["unchecked"])


class CommandLineDisclosesTheStatutoryGap(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="statutory-")

    def test_printed_output_names_both_tasks_beside_pass(self):
        completed = _run(SCRIPT, os.path.join(CASE_A, "spec.json"),
                         os.path.join(CASE_A, "expected", "result.json"))
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        lines = completed.stdout.splitlines()
        self.assertIn("VERIFICATION: PASS", lines)
        self.assertIn(
            "  statutory deadlines : NOT CHECKED — 2 of 2 task(s) supply no statutory_deadline_date "
            "(TA, TB): their statutory deadlines were not checked",
            lines,
        )
        self.assertIn("      - task TA: statutory deadline not checked — the specification supplies no "
                      "statutory_deadline_date", lines)
        self.assertIn("      - task TB: statutory deadline not checked — the specification supplies no "
                      "statutory_deadline_date", lines)
        self.assertIn("  not verified        : statutory deadlines (H statutory leg)", lines)
        self.assertIn("  verified            : company deadlines (verified)", lines)

    def test_json_output_carries_the_same_block(self):
        completed = _run(SCRIPT, os.path.join(CASE_A, "spec.json"),
                         os.path.join(CASE_A, "expected", "result.json"), "--json")
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual("PASS", payload["status"])
        block = payload["checker_verdict"]["statutory_deadlines"]
        self.assertEqual("NOT_CHECKED", block["state"])
        self.assertEqual(["TA", "TB"], block["unchecked"])


class SuppliedStatutoryDatesAreActuallyCompared(unittest.TestCase):
    def test_all_statutory_dates_present_means_checked(self):
        spec, result = case_a_variant({"TA": "2026-12-01", "TB": "2026-12-01"})
        directory = tempfile.mkdtemp(prefix="statutory-checked-")
        spec_path = _write(directory, "spec.json", spec)
        result_path = _write(directory, "result.json", result)

        validated = _run(VALIDATE, spec_path)
        self.assertEqual(0, validated.returncode, validated.stdout + validated.stderr)

        verdict = check(spec, result)
        self.assertEqual("PASS", verdict["verdict"])
        block = verdict["statutory_deadlines"]
        self.assertEqual("CHECKED", block["state"])
        self.assertEqual(["TA", "TB"], block["checked"])
        self.assertEqual([], block["unchecked"])

        completed = _run(SCRIPT, spec_path, result_path)
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        lines = completed.stdout.splitlines()
        self.assertIn("  statutory deadlines : CHECKED — 2 of 2 task(s) carry a statutory_deadline_date and "
                      "none is breached", lines)
        self.assertFalse([line for line in lines if "statutory deadline not checked" in line])

    def test_partial_coverage_names_only_the_task_without_a_statutory_date(self):
        spec, result = case_a_variant({"TA": "2026-12-01"})
        directory = tempfile.mkdtemp(prefix="statutory-partial-")
        spec_path = _write(directory, "spec.json", spec)
        result_path = _write(directory, "result.json", result)

        self.assertEqual(0, _run(VALIDATE, spec_path).returncode)

        block = check(spec, result)["statutory_deadlines"]
        self.assertEqual("PARTIALLY_CHECKED", block["state"])
        self.assertEqual(["TA"], block["checked"])
        self.assertEqual(["TB"], block["unchecked"])

        completed = _run(SCRIPT, spec_path, result_path)
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertIn("      - task TB: statutory deadline not checked", completed.stdout)
        self.assertNotIn("      - task TA: statutory deadline not checked", completed.stdout)


class MissingAndRelaxedStatutoryDatesAreKeptApart(unittest.TestCase):
    def test_missing_statutory_date_is_valid_input_not_a_block(self):
        """D-024.1: an absent statutory date is a disclosure, never a refusal and never a fabricate."""
        completed = _run(VALIDATE, os.path.join(CASE_A, "spec.json"))
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        # One disclosure per task, both non-blocking: missing information stays missing, it never becomes a
        # refusal and it is never filled in with an invented date.
        self.assertEqual(2, completed.stdout.count("constraint H is therefore UNCHECKED"))

    def test_deadline_after_the_statutory_date_is_refused_as_input_not_judged_as_infeasible(self):
        spec, result = case_a_variant({"TA": "2026-11-30", "TB": "2026-12-01"})
        directory = tempfile.mkdtemp(prefix="statutory-relaxed-")
        spec_path = _write(directory, "spec.json", spec)
        result_path = _write(directory, "result.json", result)

        validated = _run(VALIDATE, spec_path)
        self.assertEqual(1, validated.returncode, validated.stdout + validated.stderr)
        self.assertIn("relaxed", validated.stdout)

        verdict = check(spec, result)
        self.assertEqual("INVALID_INPUT", verdict["verdict"])
        self.assertNotIn("INFEASIBLE", verdict["verdict"])
        self.assertEqual(["INPUT"], [finding["constraint"] for finding in verdict["failures"]])
        self.assertEqual("UNKNOWN", verdict["statutory_deadlines"]["state"])

        completed = _run(SCRIPT, spec_path, result_path)
        self.assertEqual(1, completed.returncode, completed.stdout + completed.stderr)
        self.assertIn("statutory deadlines : NOT EXAMINED", completed.stdout)


if __name__ == "__main__":
    unittest.main()
