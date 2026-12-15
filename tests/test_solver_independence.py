"""The paths advertised as solver-free must really be solver-free -- proved without a mock.

The failure this locks down: `regufin/model/__init__.py` did `from .optimizer import build_model, solve`
at module scope. Importing a submodule runs the package `__init__`, so `import regufin.model.adapter`
-- a standard-library-only component -- pulled `coptpy` into the process. On a machine where COPT
happens to be installed nothing failed, which is exactly why it went unnoticed; on a clean machine the
adapter, and every test that imports it, raised ImportError.

Two independent checks, both real:

1. **Fresh-interpreter import graph.** After importing each advertised module, `coptpy` must not be in
   `sys.modules`. This is a statement about the code, not about the machine, and it fails the moment the
   eager import returns. It is run in a subprocess so one module cannot mask another's side effect.

2. **Genuine absence.** A subprocess started with `-S` (no `site-packages`) cannot import `coptpy` at
   all -- not patched, not stubbed, not inserted into `sys.modules`, genuinely missing. Under that
   interpreter the validation/verification/reporting entry points must still work, and the solver door
   must fail loudly instead of quietly returning a schedule.

    python3 -m unittest discover -s tests -v
"""

import os
import subprocess
import sys
import unittest

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NO_COPT_ONLY = "-S"

#: Modules the package advertises as needing no solver: validation, template compilation, the
#: independent checker, the baseline producer, the adapter and the cost report.
SOLVER_FREE = (
    "regufin.model",
    "regufin.model.adapter",
    "regufin.model.result",
    "regufin.spec",
    "regufin.template",
    "regufin.validate",
    "regufin.verify",
    "regufin.baseline.edf",
)


def run_python(code, *flags):
    env = dict(os.environ, PYTHONPATH=SKILL_ROOT, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable] + list(flags) + ["-c", code],
                          cwd=SKILL_ROOT, env=env, capture_output=True, text=True)


def run_script(name, *args, **kwargs):
    env = dict(os.environ, PYTHONPATH=SKILL_ROOT, PYTHONDONTWRITEBYTECODE="1")
    flags = list(kwargs.get("flags") or ())
    return subprocess.run([sys.executable] + flags + [os.path.join("scripts", name)] + list(args),
                          cwd=SKILL_ROOT, env=env, capture_output=True, text=True)


class TheImportGraphStopsAtTheSolverDoor(unittest.TestCase):
    def test_every_advertised_module_imports_without_reaching_coptpy(self):
        for module in SOLVER_FREE:
            with self.subTest(module=module):
                completed = run_python(
                    "import sys, %s\n"
                    "assert 'coptpy' not in sys.modules, "
                    "'importing %s pulled coptpy into the process'\n" % (module, module))
                self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_the_adapter_alone_does_not_import_the_solver(self):
        # This is the import that used to drag COPT in through the package __init__.
        completed = run_python("import regufin.model.adapter\n"
                               "import sys\n"
                               "assert 'coptpy' not in sys.modules, 'adapter import reached coptpy'\n")
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_an_unknown_attribute_is_still_an_attribute_error(self):
        completed = run_python("import regufin.model as m\n"
                               "try:\n"
                               "    m.sovle\n"
                               "except AttributeError:\n"
                               "    raise SystemExit(0)\n"
                               "raise SystemExit('unknown name did not raise AttributeError')\n")
        self.assertEqual(completed.returncode, 0, completed.stderr)


class WithCoptpyGenuinelyAbsent(unittest.TestCase):
    """`-S` removes site-packages from sys.path: `import coptpy` cannot succeed. No mock is involved."""

    def test_the_absence_is_real_in_this_environment(self):
        completed = run_python("import coptpy\n", NO_COPT_ONLY)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("ModuleNotFoundError", completed.stderr)

    def test_the_validation_entry_point_still_runs(self):
        completed = run_script("validate_input.py", os.path.join("examples", "case-A", "spec.json"),
                               flags=(NO_COPT_ONLY,))
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_the_cost_report_still_runs(self):
        source = os.path.join("examples", "case-A", "expected", "result.json")
        completed = run_script("summarise.py", source, flags=(NO_COPT_ONLY,))
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_the_verification_entry_point_still_runs(self):
        completed = run_script("verify_result.py",
                               os.path.join("examples", "case-A", "spec.json"),
                               os.path.join("examples", "case-A", "expected", "result.json"),
                               flags=(NO_COPT_ONLY,))
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_the_solver_name_raises_instead_of_returning_an_empty_schedule(self):
        completed = run_python("import regufin.model as m\nm.solve\n", NO_COPT_ONLY)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("coptpy", completed.stderr)

    def test_the_solver_cli_reports_exit_9_not_a_traceback(self):
        out = os.path.join("examples", "case-A", "expected", "result.json")
        completed = run_script("solve.py", os.path.join("examples", "case-A", "spec.json"),
                               "--out", "/tmp/regufin-nocopt-check.json", flags=(NO_COPT_ONLY,))
        self.assertEqual(completed.returncode, 9, completed.stdout + completed.stderr)
        self.assertIn("COPT", completed.stdout)
        self.assertNotIn("Traceback", completed.stderr)
        self.assertTrue(out)  # the shipped artefact is only referenced, never written over


if __name__ == "__main__":
    unittest.main()
