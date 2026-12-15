# COPT setup

COPT (Cardinal Optimizer) is **proprietary commercial software**. It is **not** distributed with this
skill: no wheel, no binary, no licence file, no key. `scripts/solve.py` is the only entry point that
needs it; validating, verifying, summarising and 104 of the 109 tests run without it. The other 5
(`tests/test_review_fixes.py::PartialStatutoryFees`) import `regufin.model.optimizer`, which imports
`coptpy` at module import, so in an interpreter without it they are reported **skipped** — `OK
(skipped=5)`, rc 0 — never silently counted as passing.

## 1. What you need

* The `coptpy` Python package and licence files from Cardinal Operations.
* `coptpy` **is published on public PyPI** — <https://pypi.org/project/coptpy/> — so
  `python3 -m pip install "coptpy==8.0.7"` works on a clean machine. What is not free is the COPT
  licence: installing the package does not install a licence, and no wheel, binary, licence file or
  key is distributed with this skill.
* A licence: normally `license.dat` and `license.key`, kept in `~/copt/`, mode `600`, owned by you.

## 2. Install

```bash
# 1. install coptpy from PyPI into the interpreter you will use.
#    Pin the version this skill was verified against -- 8.0.7 -- instead of taking whatever is newest:
python3 -m pip install "coptpy==8.0.7"

# 1b. offline, or behind a mirror? the same release also installs from its downloaded wheel:
#     python3 -m pip install /path/to/coptpy-8.0.7-<platform>.whl

# 2. put the licence where COPT looks for it
mkdir -p ~/copt          # then place license.dat and license.key here
chmod 600 ~/copt/license.*

# 3. point COPT at the licence directory if you did not use ~/copt
export COPT_LICENSE_DIR="$HOME/copt"
```

Two boundaries worth knowing before troubleshooting:

* **Binary wheels only, no sdist.** Release 8.0.7 publishes 32 wheels and no source distribution, so
  there is nothing for `pip` to compile. The published tags are `cp38`…`cp314` on macOS, manylinux
  (x86_64 / aarch64) and Windows. On an interpreter or platform without a matching wheel, `pip
  install "coptpy==8.0.7"` fails with "No matching distribution found" — that is a missing wheel, not
  a missing licence, and it is not fixed by `--no-binary`. Compare `python3 -VV` with the published
  tags first.
* **Installability is not permission.** The pip line installs the interface; solving still needs the
  licence files below. 9.0.1 is the current release on PyPI; this skill is verified against — and
  pinned to — **8.0.7**, which is not upgraded as part of a documentation correction.

## 3. Verify the installation

```bash
python3 -c "import coptpy; print(coptpy.GetLibVersion(0))"
```

Note: `coptpy.__version__` **does not exist** in the versions verified for this package. Use
`coptpy.GetLibVersion(i)` for the native library version. A smoke test that probes `__version__` will
fail on an otherwise healthy install.

Then check the package end to end:

```bash
python3 scripts/solve.py examples/case-A/spec.json --threads 1 --time-limit 60 --out /tmp/result.json
python3 scripts/verify_result.py examples/case-A/spec.json /tmp/result.json
```

Expected: `exit=0`, `OUTCOME : OPTIMAL_PROVEN`, `objective Z : 400.00`, then `VERIFICATION: PASS`.
The other three shipped cases give `case-B` 400.00 and `case-C` 500.00 the same way, and `case-D` exits **3**
with `OUTCOME : INFEASIBLE_PROVEN` and `VERIFICATION: UNCHECKED` — that last one is a correct result, not a
broken install.
If COPT is missing, `scripts/solve.py` exits **9** with a pointer to this document instead of a
traceback.

## 4. Exit codes worth knowing

`scripts/solve.py` maps the outcome to a status code, so a caller does not have to parse prose:
`0` schedule exists, `2` adapter refusal, `3` infeasible, `4` time limit with no solution, `5` no
incumbent for another named reason, `9` COPT unavailable. Codes `4` and `5` are **unresolved**, not
infeasible — the skill keeps those facts apart on purpose.

## 5. Environment notes

* Verified against **COPT library 8.0.7 / coptpy 8.0.7 on Python 3.9.6**; the shipped expected
  artefacts were produced there with `--threads 1`.
* The solver prints its own banner and log to stdout. That noise is normal and is left intact in
  `examples/case-A/expected/run.out` rather than filtered, so the captured output is the real one.
* A different COPT version may report a different `solver_version` string in the result document; the
  objective for the example should still be exactly 400.00, because the model is tiny and the optimum
  is integral.
* Licence expiry cannot be checked without reading the licence file. Re-run the smoke test rather than
  assuming.

## 6. Never commit

`license.dat`, `license.key`, any COPT binary or wheel, `.env` files, or anything under `~/copt/`.
