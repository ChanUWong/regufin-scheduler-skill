#!/usr/bin/env python3
"""Record the confirmation of a draft specification — the step that happens *outside* this skill.

The skill never asks a model to approve its own reading of a client's records, and it never treats its own
test fixtures as approvals. Someone at the firm reads the draft, decides it is right, and confirms it. This
script records that decision on the document so the adapter will accept it; it does **not** authenticate
anybody. It cannot tell a director from a typist, it takes no signature, it checks no identity, and the
string given to `--by` is free text. Every artefact this skill prints says the same thing, because a
confirmation that looks machine-verified is worse than no confirmation at all.

What it does do, in order:

1. Refuses a document that is not a draft (an already-confirmed document is not re-confirmed here).
2. Runs `regufin.spec.validate` — the schema, allowed-value and unknown-field registry — and refuses a
   document that fails it, so a confirmation never binds to a document the pipeline cannot read.
3. Sets `status = "confirmed"`, `confirmed_by`, `confirmed_at`.
4. Recomputes `content_hash` over the canonical document *without* the hash, which is the exact rule both
   the adapter's validator and the independent checker apply. Editing the document afterwards therefore
   breaks the hash and is reported as an edit-after-confirmation, not silently accepted.

Usage:
    python3 scripts/confirm_spec.py draft.json --by "K. W. Chan, company secretary" --out confirmed.json
    python3 scripts/confirm_spec.py draft.json --by "..." --out confirmed.json --at 2026-12-01T09:00:00+08:00

Exit codes:
    0  the confirmed document was written
    2  refused: the draft is not confirmable, or the arguments are unusable
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SKILL_ROOT not in sys.path:
    sys.path.insert(0, SKILL_ROOT)

from regufin.spec import validate as spec_validate  # noqa: E402

IDENTITY = re.compile(r"^(human|test-only):\S.*$")

TREATMENT = (
    "Confirmation recorded, not authenticated: this skill does not verify who confirmed the document, and "
    "no signature, identity check or approval workflow is performed by it. `confirmed_by` is supplied by the "
    "operator and must be tagged `human:` or `test-only:` so no run can present a fixture as an approval."
)


def _canonical(document):
    body = {key: value for key, value in document.items() if key != "content_hash"}
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _refuse(message, details=()):
    print("REFUSED - the draft was not confirmed")
    print("  rc       : 2")
    print("  reason   : %s" % message)
    for detail in details:
        print("  - %s" % detail)
    return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description="Record a confirmation obtained outside this skill.")
    parser.add_argument("draft", help="the draft specification produced by python3 -m regufin.template")
    parser.add_argument("--by", required=True, help="who confirmed it, as free text (not authenticated)")
    parser.add_argument("--at", default=None,
                        help="confirmation timestamp, ISO-8601; defaults to now (UTC)")
    parser.add_argument("--out", default=None,
                        help="where to write the confirmed document; defaults to overwriting the draft")
    args = parser.parse_args(argv)

    if not args.by.strip():
        return _refuse("--by is empty: an unnamed confirmation is not a confirmation")
    # The validator refuses an untagged identity, and it is right to: `confirmed_by` has to say whether a
    # person's decision or a synthetic fixture is behind the document, because a run that presents the
    # second as the first is a fabricated approval. The tag is checked here as well so the operator learns
    # the requirement at the moment of confirming rather than one command later.
    if not IDENTITY.match(args.by):
        return _refuse(
            "--by %r carries no usable identity tag" % (args.by,),
            ["use 'human:<name>' for a person who actually confirmed the document",
             "use 'test-only:<label>' only for a synthetic fixture; a run then reports it as a synthetic "
             "confirmation and never as a human approval"])
    try:
        with open(args.draft, "r", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError) as exc:
        return _refuse("cannot read %s: %s: %s" % (args.draft, type(exc).__name__, exc))
    if not isinstance(document, dict):
        return _refuse("%s does not contain a JSON object" % args.draft)
    if document.get("status") == "confirmed":
        return _refuse("the document is already confirmed; this script records a confirmation, it does not "
                       "re-confirm or amend one")

    checked = spec_validate(document)
    if not checked.accepted:
        return _refuse("the draft does not pass regufin.spec.validate, so there is nothing to confirm",
                       ["[%s] %s: %s" % (item.code, item.location, item.message)
                        for item in checked.violations])

    if args.at is None:
        confirmed_at = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    else:
        try:
            datetime.datetime.fromisoformat(args.at)
        except ValueError:
            return _refuse("--at %r is not an ISO-8601 timestamp" % (args.at,))
        confirmed_at = args.at

    document["status"] = "confirmed"
    document["confirmed_by"] = args.by
    document["confirmed_at"] = confirmed_at
    document["content_hash"] = _canonical(document)

    destination = args.out or args.draft
    with open(destination, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    print("CONFIRMED - the document is now confirmed and can be scheduled")
    print("  wrote        : %s" % destination)
    print("  confirmed_by : %s" % args.by)
    print("  confirmed_at : %s" % confirmed_at)
    print("  content_hash : %s" % document["content_hash"])
    print("  treatment    : %s" % TREATMENT)
    print("  next         : python3 scripts/solve.py %s --threads 1 --time-limit 60 --out result.json"
          % destination)
    return 0


if __name__ == "__main__":
    sys.exit(main())
