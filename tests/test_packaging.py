"""Packaging guarantees: no LLM imports, no personal paths, works from any working directory.

These are the properties that make the directory portable. They are asserted here rather than left
to a reviewer's grep, so a future edit that reintroduces an internal path fails a test.

The needles are assembled at import time instead of written literally, so this file does not itself
become the hit it is looking for when someone greps the package.

    python3 -m unittest discover -s tests -v
"""

import os
import subprocess
import sys
import tempfile
import unittest

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDORED = os.path.join(SKILL_ROOT, "regufin")

#: built from pieces on purpose -- see the module docstring
FORBIDDEN_SUBSTRINGS = (
    os.sep + "Users" + os.sep,
    "jiuwen" + "swarm",
    "TOKEN" + "DANCE",
    "agents" + "/",
    "evaluation" + "/",
)
FORBIDDEN_IMPORTS = (
    "regufin" + "." + "llm",
    "regufin" + "." + "runtime",
    "from .." + "llm",
    "from regufin import " + "llm",
)


def python_files(root):
    for directory, _, names in os.walk(root):
        for name in sorted(names):
            if name.endswith(".py"):
                yield os.path.join(directory, name)


def text_of(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


class NoLlmCode(unittest.TestCase):
    def test_llm_and_runtime_are_not_vendored(self):
        self.assertFalse(os.path.exists(os.path.join(VENDORED, "llm")),
                         "the LLM layer must not be part of this skill")
        self.assertFalse(os.path.exists(os.path.join(VENDORED, "runtime")),
                         "the runtime layer must not be part of this skill")

    def test_vendored_modules_do_not_import_the_llm_layer(self):
        offenders = []
        for path in python_files(VENDORED):
            body = text_of(path)
            for needle in FORBIDDEN_IMPORTS:
                if needle in body:
                    offenders.append("%s -> %s" % (os.path.relpath(path, SKILL_ROOT), needle))
        self.assertEqual(offenders, [])

    def test_importing_the_core_does_not_load_the_llm_layer(self):
        code = (
            "import sys; sys.path.insert(0, %r);"
            "import regufin.spec, regufin.validate, regufin.verify;"
            "bad = [m for m in sys.modules if m.startswith('regufin.llm') or m.startswith('regufin.runtime')];"
            "print(','.join(bad))" % SKILL_ROOT
        )
        completed = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "", "importing the core pulled in the LLM layer")


class NoInternalPaths(unittest.TestCase):
    def test_no_personal_or_internal_paths_anywhere_in_the_package(self):
        offenders = []
        for directory, _, names in os.walk(SKILL_ROOT):
            if "__pycache__" in directory:
                continue
            for name in sorted(names):
                if not name.endswith((".py", ".md", ".json", ".txt", ".sh", ".out")):
                    continue
                if name == os.path.basename(__file__):
                    continue  # this file necessarily contains the needles it looks for
                path = os.path.join(directory, name)
                body = text_of(path)
                for needle in FORBIDDEN_SUBSTRINGS:
                    if needle in body:
                        offenders.append("%s -> %s" % (os.path.relpath(path, SKILL_ROOT), needle))
        self.assertEqual(offenders, [])


class AnyWorkingDirectory(unittest.TestCase):
    def test_validation_works_from_an_unrelated_cwd(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            completed = subprocess.run(
                [sys.executable, os.path.join(SKILL_ROOT, "scripts", "validate_input.py"),
                 os.path.join(SKILL_ROOT, "examples", "case-01", "spec.json")],
                cwd=elsewhere, capture_output=True, text=True,
            )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("ACCEPTED", completed.stdout)

    def test_verification_works_from_an_unrelated_cwd(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            completed = subprocess.run(
                [sys.executable, os.path.join(SKILL_ROOT, "scripts", "verify_result.py"),
                 os.path.join(SKILL_ROOT, "examples", "case-01", "spec.json"),
                 os.path.join(SKILL_ROOT, "examples", "case-01", "expected", "result.json")],
                cwd=elsewhere, capture_output=True, text=True,
            )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("VERIFICATION: PASS", completed.stdout)


if __name__ == "__main__":
    unittest.main()
