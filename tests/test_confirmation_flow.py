"""The confirmation step: recorded, never authenticated, and never silently re-doable.

The community review asked for a walkthrough that "clearly distinguishes external confirmation from any
test-only confirmation mechanism" and does not imply the skill authenticates human approval. These tests pin
the part of that claim that is code rather than prose:

* a draft is turned into a confirmed document by an explicit recorder, with a tagged identity;
* an untagged identity is refused (a value that names nobody is not a confirmation);
* a `test-only:` identity is accepted but the validator reports it as synthetic, so a fixture can never be
  read as an approval;
* an already-confirmed document is not re-confirmed;
* an edit after confirmation is refused by the next gate instead of being scheduled.

None of this touches the model, the objective or any scheduling rule.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIRM = os.path.join(REPO, "scripts", "confirm_spec.py")
VALIDATE = os.path.join(REPO, "scripts", "validate_input.py")
TEMPLATE = os.path.join(REPO, "templates", "C.template.txt")


def _run(*args):
    return subprocess.run([sys.executable] + list(args), cwd=REPO, capture_output=True, text=True)


class ConfirmationFlow(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="confirm-")
        self.template = os.path.join(self.directory, "case.template.txt")
        shutil.copyfile(TEMPLATE, self.template)
        self.draft = os.path.join(self.directory, "case.spec.json")
        compiled = _run("-m", "regufin.template", self.template, "--out", self.draft)
        self.assertEqual(0, compiled.returncode, compiled.stdout + compiled.stderr)

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def _confirm(self, *extra):
        confirmed = os.path.join(self.directory, "case.confirmed.json")
        completed = _run(CONFIRM, self.draft, "--out", confirmed, *extra)
        return completed, confirmed

    def test_confirmed_document_is_accepted_and_states_it_is_not_authenticated(self):
        completed, confirmed = self._confirm("--by", "human:Test Operator", "--at", "2026-12-01T09:00:00+08:00")
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertIn("not authenticated", completed.stdout)
        self.assertIn("does not verify who confirmed the document", completed.stdout)
        self.assertTrue(os.path.exists(confirmed))

        with open(confirmed, encoding="utf-8") as handle:
            document = json.load(handle)
        self.assertEqual("confirmed", document["status"])
        self.assertEqual("human:Test Operator", document["confirmed_by"])

        validated = _run(VALIDATE, confirmed)
        self.assertEqual(0, validated.returncode, validated.stdout + validated.stderr)
        self.assertIn("ACCEPTED", validated.stdout)

    def test_untagged_identity_is_refused(self):
        completed, confirmed = self._confirm("--by", "Test Operator")
        self.assertEqual(2, completed.returncode, completed.stdout + completed.stderr)
        self.assertIn("carries no usable identity tag", completed.stdout)
        self.assertIn("human:<name>", completed.stdout)
        self.assertFalse(os.path.exists(confirmed))

    def test_test_only_identity_is_accepted_but_reported_as_synthetic(self):
        completed, confirmed = self._confirm("--by", "test-only:fixture", "--at", "2026-12-01T09:00:00+08:00")
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        validated = _run(VALIDATE, confirmed)
        self.assertEqual(0, validated.returncode, validated.stdout + validated.stderr)
        self.assertIn("synthetic confirmation, not a human approval", validated.stdout)

    def test_already_confirmed_document_is_not_reconfirmed(self):
        completed, confirmed = self._confirm("--by", "human:Test Operator")
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        again = _run(CONFIRM, confirmed, "--by", "human:Someone Else")
        self.assertEqual(2, again.returncode, again.stdout + again.stderr)
        self.assertIn("already confirmed", again.stdout)

    def test_edit_after_confirmation_is_refused_rather_than_scheduled(self):
        completed, confirmed = self._confirm("--by", "human:Test Operator")
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)

        with open(confirmed, encoding="utf-8") as handle:
            document = json.load(handle)
        document["budget"]["approved_amount_hkd"] = 999999.0
        with open(confirmed, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=2)

        validated = _run(VALIDATE, confirmed)
        self.assertEqual(1, validated.returncode, validated.stdout + validated.stderr)
        self.assertIn("edited", validated.stdout)
        self.assertIn("M-BLK-09", validated.stdout)


if __name__ == "__main__":
    unittest.main()
