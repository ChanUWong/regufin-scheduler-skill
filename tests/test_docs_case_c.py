"""The README's case C headline, checked against the artefacts it cites.

The community review asked for case C at the front of the README, with the outsourcing decision (650.00 to
500.00) and a no-COPT way to verify the saved schedule. Prose cannot pin numbers, so these tests read the two
saved runs and the README together: if either artefact moves, or the percentage stops matching the two
figures, the documentation is out of date and this fails before a reader is misled.

No model, no COPT: the checker is the only thing executed here.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASE_C = os.path.join(REPO, "benchmark-five-cases", "C")
README = os.path.join(REPO, "README.md")
TUTORIAL = os.path.join(REPO, "docs", "TUTORIAL.md")


def _read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


class CaseCHeadlineIsMeasured(unittest.TestCase):
    def test_baseline_and_optimum_are_the_figures_the_readme_quotes(self):
        with open(os.path.join(CASE_C, "edf.json"), "r", encoding="utf-8") as handle:
            baseline = json.load(handle)
        with open(os.path.join(CASE_C, "copt.json"), "r", encoding="utf-8") as handle:
            optimum = json.load(handle)

        self.assertEqual("FEASIBLE_NOT_PROVEN", baseline["status"])
        self.assertEqual(650.0, baseline["objective_value"])
        self.assertEqual("OPTIMAL_PROVEN", optimum["status"])
        self.assertEqual(500.0, optimum["objective_value"])

        # The schedule behind each figure: taking the long package in house costs 2 h of overtime plus a
        # 250.00 package; buying it and keeping the short one in house costs 500.00 and no overtime.
        by_task = {row["task_id"]: row for row in optimum["schedule"]}
        self.assertEqual("outsourced", by_task["TA"]["mode"])
        self.assertEqual(500.0, by_task["TA"]["cost_contribution_hkd"])
        self.assertEqual("in_house", by_task["TB"]["mode"])
        self.assertEqual(0.0, by_task["TB"]["overtime_hours_attributed"])
        self.assertEqual(0.0, by_task["TB"]["cost_contribution_hkd"])

        reduction = (650.0 - 500.0) / 650.0 * 100.0
        readme = _read(README)
        self.assertIn("650.00", readme)
        self.assertIn("500.00", readme)
        self.assertIn("%.2f %%" % reduction, readme)
        self.assertIn("%.4f %%" % reduction, readme)

    def test_readme_starts_with_case_c(self):
        readme = _read(README)
        head = readme.split("## Release")[0]
        self.assertIn("## Start here: case C", head)
        # Nothing but the title and the one-paragraph introduction may precede it.
        self.assertLess(len(head.split("## Start here: case C")[0].strip().splitlines()), 10)

    def test_the_no_copt_verification_command_in_the_readme_works(self):
        command = [
            sys.executable,
            os.path.join(REPO, "scripts", "verify_result.py"),
            os.path.join(CASE_C, "spec.json"),
            os.path.join(CASE_C, "copt.json"),
        ]
        completed = subprocess.run(command, cwd=REPO, capture_output=True, text=True)
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertIn("VERIFICATION: PASS", completed.stdout)
        self.assertIn("statutory deadlines : NOT CHECKED", completed.stdout)
        # The command the README tells the reader to type, spelled the same way.
        self.assertIn("python3 scripts/verify_result.py benchmark-five-cases/C/spec.json "
                      "benchmark-five-cases/C/copt.json", _read(README))

    def test_statutory_section_heading_and_anchor_agree(self):
        readme = _read(README)
        heading = "## Statutory Deadlines: What PASS Does and Does Not Mean"
        self.assertIn(heading, readme)
        # GitHub's slug for that heading, lowercase and hyphenated; every in-page link must use it.
        anchor = "#" + heading[3:].lower().replace(" ", "-").replace(":", "")
        self.assertIn(anchor, readme)


class TutorialReferencesExist(unittest.TestCase):
    def test_every_repository_path_named_by_the_tutorial_exists(self):
        tutorial = _read(TUTORIAL)
        for relative in (
            "templates/C.template.txt",
            "templates/KEYS.md",
            "docs/COPT_SETUP.md",
            "scripts/confirm_spec.py",
            "scripts/validate_input.py",
            "scripts/solve.py",
            "scripts/verify_result.py",
            "scripts/summarise.py",
        ):
            self.assertIn(relative, tutorial, "%s is named by the tutorial but missing from it" % relative)
            self.assertTrue(os.path.exists(os.path.join(REPO, relative)),
                            "%s is named by the tutorial but does not exist" % relative)
        # `python3 -m regufin.template` is a module, not a path: check the module instead.
        self.assertTrue(os.path.exists(os.path.join(REPO, "regufin", "template", "__main__.py")))

    def test_tutorial_states_the_confirmation_is_not_authentication(self):
        tutorial = _read(TUTORIAL)
        self.assertIn("does not authenticate anybody", tutorial)
        self.assertIn("test-only:", tutorial)
        self.assertIn("human:<name>", tutorial)
        # The three groups the reviewer asked to see kept apart are all named.
        self.assertIn("company deadlines", tutorial)
        self.assertIn("operational and financial constraints", tutorial)
        self.assertIn("statutory", tutorial)


class SkillInstructionsRequireTheDisclosure(unittest.TestCase):
    """SKILL.md has to *require* the disclosure of the final response, not merely allow it."""

    def test_skill_md_makes_the_statutory_disclosure_an_obligation(self):
        skill = _read(os.path.join(REPO, "SKILL.md"))
        self.assertIn("Required of every final user-facing response", skill)
        self.assertIn("statutory_deadlines.unchecked", skill)
        self.assertIn("Reporting `PASS` without that sentence is a defect", skill)

    def test_skill_md_and_readme_name_the_release_they_describe(self):
        self.assertIn("**Release v1.1.0.**", _read(os.path.join(REPO, "SKILL.md")))
        readme = _read(README)
        self.assertIn("releases/tag/v1.1.0", readme)
        self.assertIn("This release is the community-review revision", readme)
        # The clone command a first-time reader copies has to name the same release.
        self.assertIn("git clone --branch v1.1.0", readme)


if __name__ == "__main__":
    unittest.main()
