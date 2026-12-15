"""The template input path: deterministic compilation, refusals, and what a template never emits.

These tests cover the second way into this package. The JSON path (`examples/`, `benchmark-five-cases/`)
is unchanged and is exercised by the other test modules; here the input is `templates/<CASE>.template.txt`
and the questions are:

    * does the same template compile to the same bytes twice (no clock, no randomness, no network)?
    * is a refusal a *result* -- exit 2, a JSON Pointer, a `file:line`, and no file written?
    * do all five shipped templates produce a document the validator accepts once it is confirmed, and is
      an unconfirmed draft refused for the confirmation rules alone?
    * does the template layer stay free of the LLM layer and of any HTTP client?
    * can a template smuggle in a confirmation (`status`, `confirmed_by`, `content_hash`)?

    python3 -m unittest discover -s tests -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

from regufin.spec import validate as spec_validate                      # noqa: E402
from regufin.template import TemplateRefusal, compile_file, compile_text  # noqa: E402
from regufin.validate import validate_document                          # noqa: E402
from regufin.validate.checks import compute_content_hash                # noqa: E402

TEMPLATES = os.path.join(SKILL_ROOT, "templates")
CASES = "ABCDE"
CONFIRMED_BY = "test-only:template-input-interface"
CONFIRMED_AT = "2026-12-15T16:00:00+08:00"

#: A draft is unconfirmed input, so the adapter's validator refuses it -- for these rules and no others.
DRAFT_RULES = {"BLK-01", "M-BLK-09"}


def template_path(case):
    return os.path.join(TEMPLATES, case + ".template.txt")


def confirm(document):
    """Stamp a document the way the runner does: status, confirmed_by, confirmed_at, hash last."""
    stamped = json.loads(json.dumps(document))
    stamped["status"] = "confirmed"
    stamped["confirmed_by"] = CONFIRMED_BY
    stamped["confirmed_at"] = CONFIRMED_AT
    stamped["content_hash"] = compute_content_hash(stamped)
    return stamped


def run_cli(template, out):
    env = dict(os.environ, PYTHONPATH=SKILL_ROOT, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-m", "regufin.template", template, "--out", out],
                          cwd=SKILL_ROOT, env=env, capture_output=True, text=True)


def minimal_template(**overrides):
    """A complete, valid template with one key changed or removed, for the refusal cases."""
    lines = [
        "[batch]", "spec_version = spec-0001", "schema_version = 0.1.0",
        "currency = HKD", "hours_unit = decimal_hours",
        "[planning_window]", "start_date = 2026-12-01", "end_date = 2026-12-01",
        "[calendar]", "working_weekdays = 1,2,3,4,5", "non_working_dates =",
        "[budget]", "approved_amount_hkd = 1500.00",
        "[employee]", "employee_id = E1", "regular_hours_per_day = 8.0",
        "overtime_cap_hours = 2.0", "overtime_rate_hkd_per_hour = 200.00",
        "salary_hkd_per_period = 20000.00", "authorised = true",
        "eligible_task_ids = TA", "unavailable_dates =",
        "[task]", "task_id = TA", "client_id = C1", "duration_hours = 6.0",
        "ready_date = 2026-12-01", "deadline_date = 2026-12-01",
        "outsourcing.permitted = false",
    ]
    body = "\n".join(lines) + "\n"
    for needle, replacement in overrides.items():
        body = body.replace(needle, replacement)
    return body


class TwoCompilesAreIdentical(unittest.TestCase):
    def test_every_shipped_template_compiles_to_the_same_bytes_twice(self):
        for case in CASES:
            first = json.dumps(compile_file(template_path(case)), indent=2)
            second = json.dumps(compile_file(template_path(case)), indent=2)
            self.assertEqual(first, second, "%s is not reproducible" % case)

    def test_two_compiles_of_the_same_text_agree(self):
        with open(template_path("A"), "r", encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(json.dumps(compile_text(text), indent=2),
                         json.dumps(compile_text(text), indent=2))


class RefusalsAreResults(unittest.TestCase):
    def test_missing_required_leaf_exits_2_names_the_pointer_and_writes_nothing(self):
        broken = minimal_template(**{"duration_hours = 6.0\n": ""})
        with tempfile.TemporaryDirectory() as folder:
            template = os.path.join(folder, "missing.template.txt")
            out = os.path.join(folder, "spec.json")
            with open(template, "w", encoding="utf-8") as handle:
                handle.write(broken)
            completed = run_cli(template, out)
            self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
            self.assertIn("REFUSED", completed.stdout)
            # The pointer the absent value would have occupied, not a default.
            self.assertIn("/tasks/0/duration_hours", completed.stdout)
            self.assertFalse(os.path.exists(out), "a refused template must not write a document")

    def test_duplicate_key_exits_2_with_file_and_line(self):
        broken = minimal_template(**{"duration_hours = 6.0\n": "duration_hours = 6.0\nduration_hours = 7.0\n"})
        with tempfile.TemporaryDirectory() as folder:
            template = os.path.join(folder, "duplicate.template.txt")
            out = os.path.join(folder, "spec.json")
            with open(template, "w", encoding="utf-8") as handle:
                handle.write(broken)
            completed = run_cli(template, out)
            self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
            self.assertIn("duplicate-key", completed.stdout)
            self.assertIn("duplicate.template.txt:", completed.stdout)
            self.assertFalse(os.path.exists(out))

    def test_unknown_key_exits_2_with_file_and_line(self):
        broken = minimal_template(**{"duration_hours": "duration_hour"})
        with tempfile.TemporaryDirectory() as folder:
            template = os.path.join(folder, "typo.template.txt")
            out = os.path.join(folder, "spec.json")
            with open(template, "w", encoding="utf-8") as handle:
                handle.write(broken)
            completed = run_cli(template, out)
            self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
            self.assertIn("unknown-key", completed.stdout)
            self.assertIn("typo.template.txt:", completed.stdout)
            self.assertFalse(os.path.exists(out))

    def test_a_refusal_reports_itself_as_a_value(self):
        with self.assertRaises(TemplateRefusal) as caught:
            compile_text(minimal_template(**{"duration_hours = 6.0\n": ""}))
        payload = caught.exception.to_dict()
        self.assertTrue(payload["refused"])
        self.assertFalse(payload["generated_spec_written"])
        self.assertEqual(payload["items"][0]["pointer"], "/tasks/0/duration_hours")
        self.assertIsInstance(payload["items"][0]["line"], int)


class FiveTemplatesValidate(unittest.TestCase):
    def test_all_five_are_accepted_once_confirmed(self):
        for case in CASES:
            document = compile_file(template_path(case))
            # The compiler's own gate: the specification validator accepts the compiled body.
            self.assertTrue(spec_validate(document).accepted, case)
            result = validate_document(confirm(document))
            self.assertTrue(result.accepted, "%s: %s" % (case, result.rule_ids))
            self.assertEqual(sorted(result.rule_ids), [], case)

    def test_a_draft_is_refused_for_the_confirmation_rules_alone(self):
        for case in CASES:
            document = compile_file(template_path(case))
            result = validate_document(document)
            self.assertFalse(result.accepted, case)
            self.assertEqual(set(result.rule_ids), DRAFT_RULES,
                             "%s was refused for more than the missing confirmation: %s"
                             % (case, result.rule_ids))

    def test_a_compiled_document_carries_an_empty_sources_object(self):
        # `_sources` is a required schema object, not an optional one: absent is not the same as empty.
        for case in CASES:
            document = compile_file(template_path(case))
            self.assertIn("_sources", document, case)
            self.assertIsInstance(document["_sources"], dict, case)


class TemplatesNeverConfirm(unittest.TestCase):
    FORBIDDEN = ("confirmed_by", "confirmed_at", "content_hash")

    def test_no_confirmation_field_is_generated(self):
        for case in CASES:
            document = compile_file(template_path(case))
            for key in self.FORBIDDEN:
                self.assertNotIn(key, document, "%s emits %s" % (case, key))
            self.assertEqual(document["status"], "draft", case)

    def test_a_template_that_states_a_confirmation_field_is_refused(self):
        # There is no key for it, so the attempt is an unknown key rather than a silent override.
        with self.assertRaises(TemplateRefusal) as caught:
            compile_text(minimal_template(**{"outsourcing.permitted": "content_hash = deadbeef"}))
        self.assertIn("unknown-key", str(caught.exception.to_dict()))


class TemplateLayerIsDeterministicOnly(unittest.TestCase):
    def test_importing_the_template_package_pulls_in_no_llm_and_no_http_client(self):
        # Built from pieces, as `tests/test_packaging.py` does, so this file does not become the hit it
        # looks for when someone greps the package.
        prefixes = ("regufin" + ".llm", "regufin" + ".runtime")
        clients = ("requests", "httpx", "urllib3", "aiohttp", "botocore")
        code = (
            "import sys; sys.path.insert(0, %r);"
            "import regufin.template, regufin.template.__main__;"
            "bad = [m for m in sys.modules if m.startswith(%r) or m.startswith(%r)"
            " or m.split('.')[0] in %r];"
            "print(','.join(bad))" % (SKILL_ROOT, prefixes[0], prefixes[1], clients)
        )
        completed = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                   env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "", "the template layer pulled in an LLM or HTTP module")

    def test_the_compiled_bytes_do_not_depend_on_the_work_directory(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            code = ("import json, sys; sys.path.insert(0, %r);"
                    "from regufin.template import compile_file;"
                    "print(json.dumps(compile_file(%r), indent=2))"
                    % (SKILL_ROOT, template_path("E")))
            completed = subprocess.run([sys.executable, "-c", code], cwd=elsewhere,
                                       capture_output=True, text=True,
                                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(),
                         json.dumps(compile_file(template_path("E")), indent=2))


if __name__ == "__main__":
    unittest.main()
